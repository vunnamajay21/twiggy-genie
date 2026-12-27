"""Check a voice recording before a model hears it."""

import io
import sys
import wave
from array import array

# 30 seconds of 16-bit sound at 16,000 samples a second, plus room for the file's header.
LARGEST_BYTES = 30 * 16_000 * 2 + 10_000
# Out of 32,768. Speech into a laptop microphone peaks in the thousands.
QUIETEST_SPEECH = 300


def loudest(recording: bytes) -> int:
    """The highest peak in a 16-bit WAV file. Raises ValueError if it isn't one."""
    try:
        with wave.open(io.BytesIO(recording)) as sound:
            if sound.getsampwidth() != 2:
                raise ValueError("not 16-bit")
            samples = array("h", sound.readframes(sound.getnframes()))
    except (wave.Error, EOFError) as error:
        raise ValueError("not a WAV file") from error
    if sys.byteorder == "big":
        samples.byteswap()
    return max(map(abs, samples), default=0)


def has_speech(recording: bytes) -> bool:
    """False for silence. Given silence, a model may invent an order."""
    return loudest(recording) >= QUIETEST_SPEECH
