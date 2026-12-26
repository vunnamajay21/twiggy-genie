"""Genie's agent loop: ask the model, run the tools it wants, show it the results, repeat.

Tools come from our own MCP server over the MCP protocol, exactly as any other assistant uses them.
"""

import json
import logging
from collections.abc import Callable
from contextlib import asynccontextmanager
from dataclasses import dataclass
from time import perf_counter

import httpx2
from mcp import Client
from mcp.client.streamable_http import streamable_http_client

from app.genie.gate import PendingOrder, allergens_to_avoid, place_order_problem, spending_limit
from app.genie.llm import ModelUnavailable, Reply, Waiting, stream_reply
from app.genie.prompt import system_prompt
from app.genie.trace import describe_call, describe_problem, describe_result
from app.mcp_server import mcp_app
from app.models import User

MAX_STEPS = 10
TURNS_REMEMBERED = 8
CART_TOOLS = {"add_to_cart", "update_cart_item"}
TAKES_ALLERGENS = {"search_restaurants", "add_to_cart", "preview_order"}
# Filled in by code, so the model is never offered these inputs.
HIDDEN_INPUTS = {"place_order", "preview_order"}

log = logging.getLogger(__name__)
logging.getLogger("httpx2").setLevel(logging.WARNING)  # one line per request is too much
# Sends one named event to the browser.
Emit = Callable[[str, dict], None]


@dataclass
class Conversation:
    messages: list[dict]
    avoid: list[str]
    max_total: int | None = None
    pending: PendingOrder | None = None


@asynccontextmanager
async def twiggy_tools(token: str):
    """Connect to our MCP server as this user. In-process, so it needs no network."""
    transport = httpx2.ASGITransport(app=mcp_app)
    headers = {"Authorization": f"Bearer {token}"}
    async with (
        httpx2.AsyncClient(transport=transport, headers=headers, timeout=30) as http,
        Client(streamable_http_client("http://localhost:8000/mcp", http_client=http)) as client,
    ):
        yield client


def simplify(schema, definitions: dict | None = None):
    """Rewrite a JSON schema in the plainest form, which small models follow more reliably.

    References are replaced by what they point to, "X or null" becomes X, and titles are dropped.
    """
    if isinstance(schema, list):
        return [simplify(item, definitions) for item in schema]
    if not isinstance(schema, dict):
        return schema
    definitions = definitions or schema.get("$defs", {})
    schema = {key: value for key, value in schema.items() if key != "$defs"}
    if reference := schema.pop("$ref", None):
        schema = definitions[reference.rsplit("/", 1)[-1]] | schema
    options = schema.get("anyOf", [])
    if {"type": "null"} in options and len(options) == 2:
        schema.pop("anyOf")
        schema.pop("default", None)
        schema = next(option for option in options if option != {"type": "null"}) | schema
        return simplify(schema, definitions)
    if isinstance(schema.get("title"), str):
        schema.pop("title")
    return {key: simplify(value, definitions) for key, value in schema.items()}


def for_model(tool) -> dict:
    schema = {"type": "object", "properties": {}} if tool.name in HIDDEN_INPUTS else None
    return {
        "type": "function",
        "function": {
            "name": tool.name,
            "description": tool.description,
            "parameters": schema or simplify(tool.input_schema),
        },
    }


def recent(messages: list[dict]) -> list[dict]:
    """The last few turns, always starting at a user message so tool calls keep their results."""
    starts = [number for number, message in enumerate(messages) if message["role"] == "user"]
    return messages[starts[-TURNS_REMEMBERED] :] if len(starts) > TURNS_REMEMBERED else messages


class Turn:
    """One user message, from arrival to Genie's final words."""

    def __init__(self, tools: Client, chat: Conversation, emit: Emit) -> None:
        self.tools = tools
        self.chat = chat
        self.emit = emit

    async def run(self, user: User, message: str, favourites: str | None) -> None:
        chat = self.chat
        started = perf_counter()
        tool_calls = 0
        usage: dict[str, list[int]] = {}
        chat.avoid = sorted({*chat.avoid, *allergens_to_avoid(message)})
        chat.max_total = spending_limit(message, chat.max_total)
        if chat.pending:
            chat.pending.hear(message)
        chat.messages.append({"role": "user", "content": message})

        offered = [for_model(tool) for tool in (await self.tools.list_tools()).tools]
        cart = (await self.tools.call_tool("view_cart", {})).structured_content
        edited = bool(chat.pending and cart["items"] != chat.pending.preview["cart"]["items"])
        if edited:
            chat.pending = None  # they used the cart buttons, so the preview is out of date
        prompt = system_prompt(
            user, message, cart, chat.avoid, chat.max_total, chat.pending, favourites, edited
        )

        for _ in range(MAX_STEPS):
            reply = await self.ask_model(prompt, offered)
            tokens = usage.setdefault(reply.model, [0, 0])
            tokens[0] += reply.input_tokens
            tokens[1] += reply.output_tokens
            step = [reply.as_message()]
            for call in reply.tool_calls:
                tool_calls += 1
                step.append(
                    {
                        "role": "tool",
                        "tool_call_id": call["id"],
                        "content": await self.run_tool(call["id"], call["function"]),
                    }
                )
            # Saved together: a tool call without its result would break the next request.
            chat.messages += step
            if not reply.tool_calls:
                break
        else:
            self.emit("text", {"text": "That took too many steps. Could you say it more simply?"})
        self.emit(
            "done",
            {
                "seconds": round(perf_counter() - started, 1),
                "tool_calls": tool_calls,
                "tokens": usage,
            },
        )

    async def ask_model(self, prompt: str, offered: list[dict]) -> Reply:
        messages = [{"role": "system", "content": prompt}, *recent(self.chat.messages)]
        async for piece in stream_reply(messages, offered):
            if isinstance(piece, Reply):
                return piece
            if isinstance(piece, Waiting):
                self.emit("waiting", {"seconds": round(piece.seconds)})
            else:
                self.emit("text", {"text": piece})
        raise ModelUnavailable("The answer ended early")

    async def run_tool(self, call_id: str, function: dict) -> str:
        """Run one tool and return what the model should read."""
        name = function["name"]
        try:
            args = json.loads(function.get("arguments") or "{}")
            if not isinstance(args, dict):
                raise ValueError
        except ValueError:
            return "Error: the arguments were not a JSON object"
        args = self.guard(name, args)
        self.emit("tool", {"id": call_id, "name": name, "label": describe_call(name, args)})

        problem = place_order_problem(self.chat.pending) if name == "place_order" else None
        if problem is None:
            result = await self.tools.call_tool(name, args)
            if result.is_error:
                problem = result.content[0].text.removeprefix(f"Error executing tool {name}: ")
        if problem:
            self.emit(
                "tool_result", {"id": call_id, "ok": False, "summary": describe_problem(problem)}
            )
            return f"Error: {problem}"

        data = result.structured_content
        self.emit(
            "tool_result", {"id": call_id, "ok": True, "summary": describe_result(name, data)}
        )
        self.after(name, data)
        return json.dumps(data, ensure_ascii=False, separators=(",", ":"))

    def guard(self, name: str, args: dict) -> dict:
        """Fill in the inputs that must not depend on the model getting them right."""
        if name in TAKES_ALLERGENS:
            said = args.get("exclude_allergens") or []
            if isinstance(said, list):
                self.chat.avoid = sorted({*self.chat.avoid, *map(str, said)})
            args["exclude_allergens"] = self.chat.avoid
        if name == "search_restaurants" and (limit := self.chat.max_total):
            asked = args.get("max_price")
            args["max_price"] = min(asked, limit) if isinstance(asked, int) else limit
        if name == "preview_order":
            args["max_total"] = self.chat.max_total
        if name == "place_order":
            pending = self.chat.pending
            return {
                "confirmation_id": pending.confirmation_id if pending else "",
                "confirm_high_value": bool(pending and pending.yes_count >= 2),
            }
        return args

    def after(self, name: str, data: dict) -> None:
        """Keep the pending order and the browser in step with what just happened."""
        if name in CART_TOOLS:
            self.chat.pending = None  # the preview no longer matches the cart
            self.emit("cart", data)
        elif name == "view_cart":
            self.emit("cart", data)
        elif name == "preview_order":
            # The model never sees the id. Only code holds it.
            confirmation_id = data.pop("confirmation_id")
            self.chat.pending = PendingOrder(
                confirmation_id=confirmation_id,
                preview=data,
                high_value=data["needs_high_value_confirmation"],
            )
            self.emit("cart", data["cart"])
            self.emit("preview", data)
        elif name == "place_order":
            self.chat.pending = None
            self.chat.max_total = None  # the limit was for this order
            self.emit("cart", {"restaurant": None, "items": [], "total": 0, "eta_minutes": None})
            self.emit("order", data)
        elif name in {"track_order", "cancel_order"}:
            self.emit("order", data)


async def run_turn(
    token: str,
    user: User,
    chat: Conversation,
    message: str,
    emit: Emit,
    favourites: str | None = None,
) -> None:
    """Answer one message. Changes `chat` in place and reports progress through `emit`."""
    async with twiggy_tools(token) as tools:
        try:
            await Turn(tools, chat, emit).run(user, message, favourites)
        except ModelUnavailable as error:
            log.warning("No model could answer: %s", error)
            emit("error", {"message": "Genie is very busy right now. Please try again shortly."})
