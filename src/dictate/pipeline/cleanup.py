"""Cleanup pipeline: deterministic rules first, optional LLM rewrite, then the validator."""

from __future__ import annotations

import asyncio
import logging

from dictate.core.config import CleanupConfig
from dictate.core.interfaces import AppContext, CleanResult, RewriteProvider
from dictate.core.session import SessionId

from .snippets import SnippetManager
from .stages import (
    Stage,
    apply_self_corrections,
    capitalize_and_punctuate,
    normalize_numbers,
    remove_fillers,
    spoken_punctuation,
)
from .validator import OutputValidator
from .vocabulary import VocabularyManager

logger = logging.getLogger(__name__)


class CleanupPipeline:
    """Implements the core ``Cleaner`` protocol.

    Stages 1 to 6 are deterministic. Stage 7 (LLM rewrite) is NOT deterministic and is
    off by default; stage 8 (validator) is what keeps it safe.
    """

    def __init__(
        self,
        config: CleanupConfig,
        vocabulary: VocabularyManager,
        snippets: SnippetManager,
        validator: OutputValidator,
        rewrite: RewriteProvider | None = None,
        rewrite_timeout_s: float = 0.5,
    ) -> None:
        self.config = config
        self.vocabulary = vocabulary
        self.snippets = snippets
        self.validator = validator
        self.rewrite = rewrite
        self.rewrite_timeout_s = rewrite_timeout_s

        self.stages: list[tuple[str, Stage]] = [
            ("punctuation", spoken_punctuation),
            ("fillers", lambda text: remove_fillers(text, self.config.filler_words)),
            ("self_correction", apply_self_corrections),
            ("inverse_normalization", normalize_numbers),
            ("capitalization", capitalize_and_punctuate),
            ("dictionary", self._apply_dictionary),
        ]

    def _apply_dictionary(self, text: str) -> str:
        # Vocabulary first (fix how a term is spelled), then snippets (expand triggers).
        return self.snippets.expand(self.vocabulary.correct(text))

    def run_rules(self, text: str) -> tuple[str, tuple[str, ...]]:
        """Run the deterministic stages. Returns the text and the stages that changed it."""
        applied: list[str] = []
        for name, stage in self.stages:
            updated = stage(text)
            if updated != text:
                applied.append(name)
            text = updated
        return text, tuple(applied)

    async def clean(self, session: SessionId, text: str, context: AppContext) -> CleanResult:
        if not text.strip():
            return CleanResult(text="", stages_applied=(), used_llm=False, fell_back_to_raw=True)

        ruled, applied = self.run_rules(text)
        stages = list(applied)
        if not self._should_rewrite(ruled):
            return CleanResult(ruled, tuple(stages), used_llm=False, fell_back_to_raw=False)

        assert self.rewrite is not None  # guaranteed by _should_rewrite
        outcome, rewritten = await self._try_rewrite(self.rewrite, session, ruled, context)
        if rewritten is not None:
            stages.append("llm_rewrite")
            return CleanResult(rewritten, tuple(stages), used_llm=True, fell_back_to_raw=False)
        stages.append(outcome)
        return CleanResult(ruled, tuple(stages), used_llm=False, fell_back_to_raw=True)

    def _should_rewrite(self, text: str) -> bool:
        return (
            self.config.enable_llm
            and self.rewrite is not None
            and len(text.split()) >= self.config.min_words_for_llm
        )

    async def _try_rewrite(
        self, rewrite: RewriteProvider, session: SessionId, text: str, context: AppContext
    ) -> tuple[str, str | None]:
        """Returns (outcome label, validated rewrite or None). Never raises on provider errors."""
        try:
            candidate = await asyncio.wait_for(
                rewrite.rewrite(session, text, context), self.rewrite_timeout_s
            )
        except TimeoutError:
            logger.warning("llm_timeout session=%s", session)
            return "llm_timeout", None
        except Exception:
            logger.warning("llm_failed session=%s", session, exc_info=True)
            return "llm_failed", None
        verdict = self.validator.check(text, candidate)
        if not verdict.valid:
            # Reasons describe lengths and ratios only, never the text itself.
            logger.info("llm_rejected session=%s reasons=%s", session, "; ".join(verdict.reasons))
            return "llm_rejected", None
        return "llm_rewrite", candidate


__all__ = ["CleanupPipeline"]
