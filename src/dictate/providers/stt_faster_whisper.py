"""faster-whisper STT provider (local, CPU-friendly).

Verified against faster-whisper 1.2.1: ``WhisperModel.transcribe`` accepts
``initial_prompt`` and ``hotwords`` (both optional strings).
"""

from __future__ import annotations

import asyncio
import logging
import time
from collections.abc import AsyncIterator
from typing import Any

import numpy as np

from dictate.core.config import STTConfig
from dictate.core.constants import pcm_duration_ms
from dictate.core.errors import BadAudio, ProviderUnavailable
from dictate.core.interfaces import Capabilities, TranscriptResult
from dictate.core.session import SessionId

logger = logging.getLogger(__name__)
ENGINE_ID = "faster-whisper"


class FasterWhisperSTT:
    """Keeps the model loaded ("warm") and runs inference off the event loop."""

    def __init__(self, config: STTConfig) -> None:
        self._config = config
        self._model: Any | None = None
        self._load_lock = asyncio.Lock()
        self._blocklist = {phrase.strip().lower() for phrase in config.blocklist}

    async def load_model(self) -> None:
        """Load the model once (in a worker thread; loading takes seconds)."""
        async with self._load_lock:
            if self._model is not None:
                return
            loop = asyncio.get_running_loop()
            self._model = await loop.run_in_executor(None, self._load_sync)

    def _load_sync(self) -> Any:
        try:
            from faster_whisper import WhisperModel
        except ImportError as exc:
            raise ProviderUnavailable(
                ENGINE_ID, "faster-whisper is not installed (pip install 'dictate[stt]')"
            ) from exc
        return WhisperModel(
            self._config.model,
            device=self._config.device,
            compute_type=self._config.compute_type,
        )

    async def transcribe(
        self,
        session: SessionId,
        audio_pcm: bytes,
        hints: list[str] | None = None,
    ) -> TranscriptResult:
        if not audio_pcm:
            raise BadAudio("no audio to transcribe")
        if len(audio_pcm) % 2:
            raise BadAudio("PCM data has an odd number of bytes")
        await self.load_model()
        started = time.monotonic()
        loop = asyncio.get_running_loop()
        text, language = await loop.run_in_executor(None, self._transcribe_sync, audio_pcm, hints)
        # Whisper invents text such as "Thank you." on near-silence; drop exact matches.
        if text.strip().lower() in self._blocklist:
            logger.info("stt_blocklisted_hallucination session=%s", session)
            text = ""
        return TranscriptResult(
            text=text,
            language=language,
            audio_ms=pcm_duration_ms(audio_pcm),
            latency_ms=int((time.monotonic() - started) * 1000),
            engine_id=ENGINE_ID,
        )

    def _transcribe_sync(self, audio_pcm: bytes, hints: list[str] | None) -> tuple[str, str]:
        """Runs in a worker thread. WHY the segment generator is consumed here: it is
        lazy, so iterating it on the event loop would run inference on the loop."""
        assert self._model is not None
        audio = np.frombuffer(audio_pcm, dtype=np.int16).astype(np.float32) / 32768.0
        hotwords = [*self._config.hotwords, *(hints or [])]
        segments, info = self._model.transcribe(
            audio,
            language=self._config.language,
            initial_prompt=self._config.initial_prompt or None,
            hotwords=" ".join(hotwords) or None,
            condition_on_previous_text=False,  # WHY: avoids repetition loops on short clips
        )
        text = " ".join(segment.text.strip() for segment in segments).strip()
        return text, str(getattr(info, "language", self._config.language))

    async def transcribe_stream(
        self, session: SessionId, chunks: AsyncIterator[bytes]
    ) -> AsyncIterator[str]:
        """Streaming-ready interface; the local implementation buffers, then yields once."""
        buffered = bytearray()
        async for chunk in chunks:
            buffered.extend(chunk)
        result = await self.transcribe(session, bytes(buffered))
        yield result.text

    async def health(self) -> bool:
        return self._model is not None

    def capabilities(self) -> Capabilities:
        return Capabilities(
            name="faster-whisper-stt",
            flags=frozenset({"transcribe", "buffered_stream", "vocab_biasing"}),
        )
