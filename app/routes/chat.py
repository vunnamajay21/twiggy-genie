"""Chat with Genie, and live order updates. Both stream events to the browser as they happen."""

import asyncio
import logging
from collections.abc import AsyncIterator
from typing import Annotated
from uuid import UUID

from anyio import to_thread
from fastapi import APIRouter, Depends, HTTPException, Request, status
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from fastapi.sse import EventSourceResponse, ServerSentEvent
from pydantic import BaseModel, StringConstraints
from sqlmodel import Session

from app.db import DbSession, engine
from app.errors import TwiggyError
from app.genie.agent import Conversation, run_turn
from app.genie.gate import PendingOrder
from app.genie.llm import ModelUnavailable, transcribe
from app.genie.memory import past_favourites
from app.genie.voice import LARGEST_BYTES, has_speech
from app.models import Chat, User
from app.orders import LIFECYCLE, OrderStatus, track_order
from app.security import CurrentUser

TURN_SECONDS = 180
TRACK_EVERY_SECONDS = 1

log = logging.getLogger(__name__)
router = APIRouter(prefix="/api", tags=["genie"])
Credentials = Annotated[HTTPAuthorizationCredentials, Depends(HTTPBearer())]

# Users whose message is being answered. The app runs as one process, so memory is enough.
busy: set[UUID] = set()
# asyncio only keeps weak references to tasks, so running ones are held here.
running: set[asyncio.Task] = set()


class ChatMessage(BaseModel):
    message: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=1000)]


class Line(BaseModel):
    role: str
    text: str


class ChatHistory(BaseModel):
    lines: list[Line]
    pending: dict | None


def load_chat(session: Session, user_id: UUID) -> Conversation:
    saved = session.get(Chat, user_id)
    if saved is None:
        return Conversation(messages=[], avoid=[])
    pending = PendingOrder.model_validate(saved.pending) if saved.pending else None
    return Conversation(
        messages=saved.messages, avoid=saved.avoid, max_total=saved.max_total, pending=pending
    )


def save_chat(user_id: UUID, chat: Conversation) -> None:
    with Session(engine) as session:
        session.merge(
            Chat(
                user_id=user_id,
                messages=chat.messages,
                avoid=chat.avoid,
                max_total=chat.max_total,
                pending=chat.pending.model_dump() if chat.pending else None,
            )
        )
        session.commit()


async def answer(
    token: str,
    user: User,
    chat: Conversation,
    message: str,
    favourites: str | None,
    events: asyncio.Queue,
) -> None:
    """Runs as its own task, so an answer is finished and saved even if the browser goes away."""

    def emit(name: str, data: dict) -> None:
        events.put_nowait(ServerSentEvent(event=name, data=data))

    try:
        async with asyncio.timeout(TURN_SECONDS):
            await run_turn(token, user, chat, message, emit, favourites)
    except Exception:
        log.exception("Genie failed")
        emit("error", {"message": "Something went wrong. Please try again."})
    finally:
        try:
            await to_thread.run_sync(save_chat, user.id, chat)
        finally:
            busy.discard(user.id)
            events.put_nowait(None)


@router.post("/chat", response_class=EventSourceResponse)
async def send_message(
    body: ChatMessage, user: CurrentUser, credentials: Credentials, session: DbSession
) -> AsyncIterator[ServerSentEvent]:
    """Send Genie a message. Events: text, tool, tool_result, cart, preview, order, done, error."""
    if user.id in busy:
        yield ServerSentEvent(
            event="error", data={"message": "Genie is still answering your last message."}
        )
        return
    busy.add(user.id)
    try:
        chat = await to_thread.run_sync(load_chat, session, user.id)
        favourites = await to_thread.run_sync(past_favourites, session, user)
        session.expunge(user)
        session.close()  # don't hold a database connection while the model thinks
        events: asyncio.Queue[ServerSentEvent | None] = asyncio.Queue()
        task = asyncio.create_task(
            answer(credentials.credentials, user, chat, body.message, favourites, events)
        )
    except BaseException:
        busy.discard(user.id)
        raise
    running.add(task)
    task.add_done_callback(running.discard)
    while (event := await events.get()) is not None:
        yield event


@router.get("/chat")
def read_chat(user: CurrentUser, session: DbSession) -> ChatHistory:
    """The conversation so far, for when the page is reopened."""
    chat = load_chat(session, user.id)
    return ChatHistory(
        lines=[
            Line(role=message["role"], text=message["content"])
            for message in chat.messages
            if message["role"] in {"user", "assistant"} and message.get("content")
        ],
        pending=chat.pending.preview if chat.pending else None,
    )


@router.delete("/chat", status_code=status.HTTP_204_NO_CONTENT)
def forget_chat(user: CurrentUser, session: DbSession) -> None:
    """Start a new conversation. The cart and past orders stay."""
    if user.id in busy:
        raise HTTPException(status.HTTP_409_CONFLICT, "Genie is still answering")
    if saved := session.get(Chat, user.id):
        session.delete(saved)
        session.commit()


class Heard(BaseModel):
    text: str


@router.post("/voice")
async def write_down(request: Request, user: CurrentUser) -> Heard:
    """Turn a spoken message (a WAV file, up to 30 seconds) into text. Nothing is sent to Genie."""
    recording = bytearray()
    async for piece in request.stream():
        recording += piece
        if len(recording) > LARGEST_BYTES:
            raise HTTPException(
                status.HTTP_413_CONTENT_TOO_LARGE, "Please keep it under 30 seconds."
            )
    try:
        if not has_speech(bytes(recording)):
            return Heard(text="")
    except ValueError:
        raise HTTPException(
            status.HTTP_415_UNSUPPORTED_MEDIA_TYPE, "Send a 16-bit WAV recording."
        ) from None
    try:
        return Heard(text=await transcribe(bytes(recording)))
    except ModelUnavailable as error:
        log.warning("Could not transcribe: %s", error)
        raise HTTPException(
            status.HTTP_503_SERVICE_UNAVAILABLE,
            "The free AI model is busy. Please try again in a minute, or type your order.",
        ) from None


@router.get("/orders/{order_id}/events", response_class=EventSourceResponse)
async def follow_order(order_id: str, user: CurrentUser, session: DbSession):
    """Send the order each time its status changes, until it is delivered or cancelled."""
    session.expunge(user)
    session.close()

    def look():
        with Session(engine) as short_session:
            return track_order(short_session, user, order_id)

    last = None
    while last not in {LIFECYCLE[-1], OrderStatus.CANCELLED}:
        try:
            order = await to_thread.run_sync(look)
        except TwiggyError as error:
            yield ServerSentEvent(event="error", data={"message": error.message})
            return
        if order.status != last:
            last = order.status
            yield ServerSentEvent(event="order", data=order)
        await asyncio.sleep(TRACK_EVERY_SECONDS)
