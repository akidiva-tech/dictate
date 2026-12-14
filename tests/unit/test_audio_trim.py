"""VAD trimming logic, tested with a fake VAD instead of a microphone."""

from __future__ import annotations

from dictate.platform_adapters.audio import FRAME_BYTES, FRAME_MS, trim_to_speech

SILENCE = b"\x00" * FRAME_BYTES
SPEECH = b"\x01" * FRAME_BYTES


def fake_vad(frame: bytes) -> bool:
    return frame[:1] == b"\x01"


def clip(*, lead: int, speech: int, trail: int) -> bytes:
    return SILENCE * lead + SPEECH * speech + SILENCE * trail


def test_all_silence_returns_nothing() -> None:
    assert trim_to_speech(SILENCE * 50, fake_vad, min_speech_ms=120, padding_ms=150) == b""


def test_too_little_speech_counts_as_silence() -> None:
    pcm = clip(lead=10, speech=2, trail=10)  # 60 ms of speech
    assert trim_to_speech(pcm, fake_vad, min_speech_ms=120, padding_ms=0) == b""


def test_silence_is_trimmed_with_padding() -> None:
    pcm = clip(lead=20, speech=10, trail=20)
    trimmed = trim_to_speech(pcm, fake_vad, min_speech_ms=120, padding_ms=5 * FRAME_MS)
    assert len(trimmed) == (5 + 10 + 5) * FRAME_BYTES
    assert trimmed.startswith(SILENCE * 5 + SPEECH)  # first word keeps lead-in
    assert trimmed.endswith(SPEECH + SILENCE * 5)  # last word keeps tail


def test_padding_never_goes_past_the_clip_edges() -> None:
    pcm = clip(lead=1, speech=10, trail=1)
    assert trim_to_speech(pcm, fake_vad, min_speech_ms=0, padding_ms=1000) == pcm


def test_pause_in_the_middle_is_kept() -> None:
    pcm = SILENCE * 5 + SPEECH * 5 + SILENCE * 10 + SPEECH * 5 + SILENCE * 5
    trimmed = trim_to_speech(pcm, fake_vad, min_speech_ms=0, padding_ms=0)
    assert trimmed == SPEECH * 5 + SILENCE * 10 + SPEECH * 5
