"""Shared constants. WHY: one place for values several modules must agree on."""

from __future__ import annotations

SAMPLE_RATE_HZ = 16_000  # Whisper and WebRTC VAD both want 16 kHz
SAMPLE_WIDTH_BYTES = 2  # 16-bit PCM
CHANNELS = 1
BYTES_PER_SECOND = SAMPLE_RATE_HZ * SAMPLE_WIDTH_BYTES * CHANNELS


def pcm_duration_ms(pcm: bytes) -> int:
    """Duration of 16 kHz mono 16-bit PCM in milliseconds."""
    return len(pcm) * 1000 // BYTES_PER_SECOND
