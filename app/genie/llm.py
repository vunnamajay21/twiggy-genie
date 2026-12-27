"""Talk to a language model. Gemini and Groq both accept the OpenAI request format."""

import asyncio
import re
from base64 import b64encode
from collections.abc import AsyncIterator
from dataclasses import dataclass, field
from functools import lru_cache

from openai import APIConnectionError, APIStatusError, AsyncOpenAI

from app.config import get_settings

BASE_URLS = {
    "gemini": "https://generativelanguage.googleapis.com/v1beta/openai/",
    "groq": "https://api.groq.com/openai/v1",
}
# The longest silence allowed. Answers normally start within 2 seconds, so 10 means it is stuck.
TIMEOUT_SECONDS = 10
# Free plans allow a few requests a minute. Waiting this long beats giving up.
LONGEST_WAIT_SECONDS = 60
WRITE_DOWN = """Write down exactly what is said in this recording of someone ordering food.
Use Latin letters for English and Devanagari for Hindi. Reply with those words only.
If nobody speaks, reply with NOTHING."""


class ModelUnavailable(Exception):
    """No model could answer."""


@dataclass
class Waiting:
    """Every model is at its limit; trying again after this many seconds."""

    seconds: float


@dataclass
class Reply:
    """One finished answer: text, tool calls, or both."""

    model: str
    text: str = ""
    tool_calls: list[dict] = field(default_factory=list)
    input_tokens: int = 0
    output_tokens: int = 0

    def as_message(self) -> dict:
        message = {"role": "assistant", "content": self.text or None}
        if self.tool_calls:
            message["tool_calls"] = self.tool_calls
        return message


@lru_cache
def models() -> list[tuple[str, AsyncOpenAI, str]]:
    """(provider, client, model name) for every configured model that has a key."""
    settings = get_settings()
    keys = {"gemini": settings.gemini_api_key, "groq": settings.groq_api_key}
    clients = {
        # No automatic retries: moving on to the next model is quicker.
        provider: AsyncOpenAI(
            api_key=key.get_secret_value(),
            base_url=BASE_URLS[provider],
            max_retries=0,
            timeout=TIMEOUT_SECONDS,
        )
        for provider, key in keys.items()
        if key and key.get_secret_value()
    }
    wanted = [name.strip().split("/", 1) for name in settings.genie_models.split(",")]
    return [(provider, clients[provider], name) for provider, name in wanted if provider in clients]


def fit_provider(messages: list[dict], provider: str) -> list[dict]:
    """Gemini needs its extra_content sent back unchanged; other providers reject it."""
    if provider == "gemini":
        return messages
    return [
        message
        | {
            "tool_calls": [
                {key: value for key, value in call.items() if key != "extra_content"}
                for call in message["tool_calls"]
            ]
        }
        if message.get("tool_calls")
        else message
        for message in messages
    ]


def add_tool_call(calls: list[dict], piece: dict) -> None:
    """Some providers stream a tool call in pieces that share an index; Gemini sends it whole."""
    index = piece.pop("index", None)
    if index is None or index >= len(calls):
        calls.append({"type": "function", **piece})
    else:
        calls[index]["function"]["arguments"] += piece["function"].get("arguments") or ""


def seconds_to_wait(error: APIStatusError) -> float | None:
    """How long a rate-limited provider asks us to wait, or None for other errors."""
    if error.status_code != 429:
        return None
    if header := error.response.headers.get("retry-after"):
        try:
            return float(header)
        except ValueError:
            return None
    # Gemini only says it in the message, such as "Please retry in 10.2s."
    written = re.search(r"retry in ([\d.]+)s", str(error.body))
    return float(written[1]) if written else None


async def stream_reply(
    messages: list[dict], tools: list[dict]
) -> AsyncIterator[str | Waiting | Reply]:
    """Yield text as it is written, then the finished Reply.

    If a model is busy or fails before it has written anything, the next one is tried. If all are
    at their limit, wait as long as the quickest asks for and try once more.
    """
    errors: list[str] = []
    for last_try in (False, True):
        waits: list[float] = []
        for provider, client, name in models():
            reply = Reply(model=name)
            try:
                async for text in read_stream(provider, client, messages, tools, reply):
                    yield text
            except (APIConnectionError, APIStatusError) as error:
                errors.append(f"{name}: {type(error).__name__} {getattr(error, 'status_code', '')}")
                if reply.text:
                    raise ModelUnavailable(errors[-1]) from error  # half an answer is on screen
                if isinstance(error, APIStatusError) and (wait := seconds_to_wait(error)):
                    waits.append(wait)
                continue
            if reply.text or reply.tool_calls:
                yield reply
                return
            errors.append(f"{name}: empty answer")
        if last_try or not waits or min(waits) > LONGEST_WAIT_SECONDS:
            break
        yield Waiting(min(waits))
        await asyncio.sleep(min(waits) + 0.5)
    raise ModelUnavailable("; ".join(errors) or "No model has an API key")


async def read_stream(
    provider: str, client: AsyncOpenAI, messages: list[dict], tools: list[dict], reply: Reply
) -> AsyncIterator[str]:
    """Ask one model. Fills in `reply` and yields its text as it arrives."""
    stream = await client.chat.completions.create(
        model=reply.model,
        messages=fit_provider(messages, provider),
        tools=tools,
        stream=True,
        stream_options={"include_usage": True},
    )
    async for chunk in stream:
        if chunk.usage:  # running totals, so the last one counts
            reply.input_tokens = chunk.usage.prompt_tokens
            # Thinking is billed as output but may be missing from completion_tokens.
            reply.output_tokens = chunk.usage.total_tokens - chunk.usage.prompt_tokens
        if not chunk.choices:
            continue
        delta = chunk.choices[0].delta
        for piece in delta.tool_calls or []:
            add_tool_call(reply.tool_calls, piece.model_dump(exclude_none=True))
        if delta.content:
            reply.text += delta.content
            yield delta.content


async def transcribe(recording: bytes) -> str:
    """The words spoken in a WAV recording, or "" if there are none. Only Gemini accepts audio."""
    audio = {"data": b64encode(recording).decode(), "format": "wav"}
    content = [{"type": "text", "text": WRITE_DOWN}, {"type": "input_audio", "input_audio": audio}]
    errors: list[str] = []
    for provider, client, name in models():
        if provider != "gemini":
            continue
        try:
            answer = await client.chat.completions.create(
                model=name, messages=[{"role": "user", "content": content}]
            )
        except (APIConnectionError, APIStatusError) as error:
            errors.append(f"{name}: {type(error).__name__} {getattr(error, 'status_code', '')}")
            continue
        words = (answer.choices[0].message.content or "").strip()
        return "" if words.strip(".") == "NOTHING" else words
    raise ModelUnavailable("; ".join(errors) or "No Gemini API key")
