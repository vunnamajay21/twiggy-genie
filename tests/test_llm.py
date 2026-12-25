"""Moving between models, without calling any."""

import asyncio

import httpx2
import pytest
from openai import RateLimitError

from app.genie import llm


def rate_limited(message="Please retry in 0.01s.", headers=None):
    request = httpx2.Request("POST", "http://model")
    response = httpx2.Response(429, request=request, headers=headers)
    return RateLimitError("busy", response=response, body={"message": message})


def collect(monkeypatch, outcomes):
    """Give each attempt an outcome, in order: some text, or an error to raise."""
    attempts = []

    async def fake_read(provider, client, messages, tools, reply):
        attempts.append(reply.model)
        outcome = outcomes.pop(0)
        if isinstance(outcome, Exception):
            raise outcome
        reply.text = outcome
        yield outcome

    monkeypatch.setattr(llm, "read_stream", fake_read)
    monkeypatch.setattr(llm, "models", lambda: [("gemini", None, "a"), ("groq", None, "b")])

    async def run():
        return [piece async for piece in llm.stream_reply([], [])]

    return attempts, run


def test_next_model_is_used_when_the_first_is_busy(monkeypatch):
    attempts, run = collect(monkeypatch, [rate_limited(), "hello"])
    pieces = asyncio.run(run())
    assert pieces[0] == "hello" and pieces[1].model == "b"
    assert attempts == ["a", "b"]


def test_waits_as_asked_when_every_model_is_busy(monkeypatch):
    attempts, run = collect(monkeypatch, [rate_limited(), rate_limited(), "hello"])
    assert isinstance(asyncio.run(run())[0], llm.Waiting)
    assert attempts == ["a", "b", "a"]


def test_gives_up_when_the_wait_is_too_long(monkeypatch):
    _, run = collect(monkeypatch, [rate_limited("Please retry in 9000s.")] * 2)
    with pytest.raises(llm.ModelUnavailable):
        asyncio.run(run())


def test_tool_calls_arrive_whole_or_in_pieces():
    calls = []
    llm.add_tool_call(calls, {"id": "1", "function": {"name": "a", "arguments": "{}"}})
    llm.add_tool_call(calls, {"id": "2", "function": {"name": "b", "arguments": "{}"}})
    assert [call["id"] for call in calls] == ["1", "2"]

    calls = []
    llm.add_tool_call(
        calls, {"index": 0, "id": "1", "function": {"name": "a", "arguments": '{"x"'}}
    )
    llm.add_tool_call(calls, {"index": 0, "function": {"arguments": ":1}"}})
    assert calls[0]["function"] == {"name": "a", "arguments": '{"x":1}'}


def test_gemini_extras_are_only_sent_to_gemini():
    call = {"id": "1", "function": {}, "extra_content": {"google": {"thought_signature": "x"}}}
    messages = [{"role": "assistant", "content": None, "tool_calls": [call]}]
    assert "extra_content" in str(llm.fit_provider(messages, "gemini"))
    assert "extra_content" not in str(llm.fit_provider(messages, "groq"))
