"""Microphone capture (sounddevice) with WebRTC VAD trimming.

Split in two on purpose:
* ``trim_to_speech`` is a pure function and is unit-tested without any hardware.
* ``SoundDeviceAudioSource`` is a thin wrapper around the PortAudio stream.

Privacy: by default the microphone stream is opened on key press and closed on
release, so the mic is only live while the hotkey is held (spec section 4). Pre-roll
audio from before the press only exists if the user opts in with ``keep_mic_open``.
"""

from __future__ import annotations

import asyncio
import logging
import threading
from collections import deque
from collections.abc import Callable
from typing import Any

from dictate.core.config import AudioConfig
from dictate.core.constants import BYTES_PER_SECOND, CHANNELS, SAMPLE_RATE_HZ, SAMPLE_WIDTH_BYTES
from dictate.core.errors import BadAudio, ProviderUnavailable
from dictate.core.interfaces import Capabilities
from dictate.core.session import SessionId

logger = logging.getLogger(__name__)

FRAME_MS = 30  # WebRTC VAD accepts only 10, 20 or 30 ms frames
FRAME_BYTES = BYTES_PER_SECOND * FRAME_MS // 1000
IsSpeech = Callable[[bytes], bool]


def trim_to_speech(pcm: bytes, is_speech: IsSpeech, min_speech_ms: int, padding_ms: int) -> bytes:
    """Cut leading and trailing silence. Returns b"" if there is not enough speech.

    Padding keeps a little silence around the speech so first and last words are not clipped.
    """
    frames = len(pcm) // FRAME_BYTES
    flags = [is_speech(pcm[i * FRAME_BYTES : (i + 1) * FRAME_BYTES]) for i in range(frames)]
    speech_frames = [i for i, flag in enumerate(flags) if flag]
    if len(speech_frames) * FRAME_MS < min_speech_ms:
        return b""
    pad = padding_ms // FRAME_MS
    start = max(0, speech_frames[0] - pad)
    end = min(frames, speech_frames[-1] + 1 + pad)
    return pcm[start * FRAME_BYTES : end * FRAME_BYTES]


class SoundDeviceAudioSource:
    def __init__(self, config: AudioConfig) -> None:
        self._config = config
        self._lock = threading.Lock()  # guards the buffers shared with the PortAudio thread
        self._stream: Any | None = None
        self._recording = False
        self._frames: list[bytes] = []
        pre_roll_frames = config.pre_roll_ms // FRAME_MS if config.keep_mic_open else 0
        self._pre_roll: deque[bytes] = deque(maxlen=max(pre_roll_frames, 1))
        self._max_frames = config.max_duration_s * 1000 // FRAME_MS
        self._vad: IsSpeech | None = None

    # -- Protocol -----------------------------------------------------------------

    async def start(self, session: SessionId) -> None:
        loop = asyncio.get_running_loop()
        await loop.run_in_executor(None, self._open_stream)
        with self._lock:
            self._frames = list(self._pre_roll)
            self._recording = True
        logger.info("recording_started session=%s", session)

    async def stop(self, session: SessionId) -> bytes:
        with self._lock:
            self._recording = False
            pcm = b"".join(self._frames)
            self._frames = []
        if not self._config.keep_mic_open:
            await self._close_stream()
        if not pcm:
            raise BadAudio("microphone produced no audio")
        loop = asyncio.get_running_loop()
        trimmed = await loop.run_in_executor(None, self._trim, pcm)
        logger.info(
            "recording_stopped session=%s raw_ms=%d speech_ms=%d",
            session,
            len(pcm) * 1000 // BYTES_PER_SECOND,
            len(trimmed) * 1000 // BYTES_PER_SECOND,
        )
        return trimmed

    async def abort(self) -> None:
        with self._lock:
            self._recording = False
            self._frames = []
        if not self._config.keep_mic_open:
            await self._close_stream()

    async def close(self) -> None:
        with self._lock:
            self._recording = False
            self._frames = []
        await self._close_stream()

    def capabilities(self) -> Capabilities:
        flags = {"capture", "vad", "silence_abort", "16khz_mono", "max_duration"}
        if self._config.keep_mic_open:
            flags.add("pre_roll")
        return Capabilities("sounddevice-source", frozenset(flags))

    # -- internals ----------------------------------------------------------------

    def _trim(self, pcm: bytes) -> bytes:
        if self._vad is None:
            try:
                import webrtcvad
            except ImportError as exc:
                raise ProviderUnavailable(
                    "webrtcvad", "not installed (pip install 'dictate[audio]')"
                ) from exc
            vad = webrtcvad.Vad(self._config.vad_aggressiveness)
            self._vad = lambda frame: bool(vad.is_speech(frame, SAMPLE_RATE_HZ))
        return trim_to_speech(
            pcm, self._vad, self._config.min_speech_ms, self._config.speech_padding_ms
        )

    def _open_stream(self) -> None:
        if self._stream is not None:
            return
        try:
            import sounddevice
        except (ImportError, OSError) as exc:  # OSError: PortAudio library missing
            raise ProviderUnavailable(
                "sounddevice", "not available (pip install 'dictate[audio]', and install PortAudio)"
            ) from exc
        try:
            stream = sounddevice.RawInputStream(
                samplerate=SAMPLE_RATE_HZ,
                channels=CHANNELS,
                dtype="int16",
                blocksize=FRAME_BYTES // SAMPLE_WIDTH_BYTES,
                callback=self._on_audio,
            )
            stream.start()
        except sounddevice.PortAudioError as exc:
            raise BadAudio(f"cannot open microphone: {exc}") from exc
        self._stream = stream

    def _on_audio(self, indata: Any, frames: int, time_info: Any, status: Any) -> None:
        """PortAudio thread. Keep it tiny: copy the block and return."""
        block = bytes(indata)
        with self._lock:
            if self._recording:
                if len(self._frames) < self._max_frames + self._pre_roll.maxlen:  # type: ignore[operator]
                    self._frames.append(block)
            else:
                self._pre_roll.append(block)

    async def _close_stream(self) -> None:
        stream, self._stream = self._stream, None
        if stream is None:
            return

        def close() -> None:
            try:
                stream.stop()
            finally:
                stream.close()

        await asyncio.get_running_loop().run_in_executor(None, close)
