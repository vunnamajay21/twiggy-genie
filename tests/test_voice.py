"""Voice messages, with a stand-in for the model that writes them down."""

import io
import wave
from array import array

import pytest

from app.genie.llm import ModelUnavailable
from app.genie.voice import LARGEST_BYTES
from app.routes import chat


def recording(peak: int, seconds: float = 1) -> bytes:
    file = io.BytesIO()
    with wave.open(file, "wb") as sound:
        sound.setnchannels(1)
        sound.setsampwidth(2)
        sound.setframerate(16_000)
        sound.writeframes(array("h", [peak, -peak] * int(seconds * 8_000)).tobytes())
    return file.getvalue()


@pytest.fixture
def model(monkeypatch):
    """Records what the model was sent."""
    sent = []

    async def fake_transcribe(audio):
        sent.append(audio)
        return "two dosas please"

    monkeypatch.setattr(chat, "transcribe", fake_transcribe)
    return sent


def test_speech_becomes_text_and_is_not_sent_to_genie(client, log_in_as, model):
    user = log_in_as()
    answer = client.post("/api/voice", content=recording(8_000), headers=user)
    assert answer.json() == {"text": "two dosas please"}
    assert client.get("/api/chat", headers=user).json()["lines"] == []


def test_silence_never_reaches_the_model(client, log_in_as, model):
    answer = client.post("/api/voice", content=recording(20), headers=log_in_as())
    assert answer.json() == {"text": ""}
    assert model == []


@pytest.mark.parametrize(
    ("content", "status"),
    [(b"", 415), (b"not a recording", 415), (b"x" * (LARGEST_BYTES + 1), 413)],
)
def test_bad_recordings_are_refused(client, log_in_as, model, content, status):
    assert client.post("/api/voice", content=content, headers=log_in_as()).status_code == status
    assert model == []


def test_a_30_second_recording_fits(client, log_in_as, model):
    answer = client.post("/api/voice", content=recording(8_000, 30), headers=log_in_as())
    assert answer.status_code == 200


def test_needs_a_token(client, model):
    assert client.post("/api/voice", content=recording(8_000)).status_code == 401


def test_a_busy_model_is_explained(client, log_in_as, monkeypatch):
    async def busy(audio):
        raise ModelUnavailable("test")

    monkeypatch.setattr(chat, "transcribe", busy)
    answer = client.post("/api/voice", content=recording(8_000), headers=log_in_as())
    assert answer.status_code == 503 and "try again" in answer.json()["detail"]
