"""Output validator: the real guardrail around the optional LLM rewrite.

A prompt is not a guardrail; this is. If the rewrite fails any check the pipeline
discards it and keeps the rules-only text.
"""

from __future__ import annotations

import re
from dataclasses import dataclass

_WORD = re.compile(r"[\w']+")


@dataclass(frozen=True)
class ValidatorConfig:
    min_length_ratio: float = 0.5
    max_length_ratio: float = 1.3
    min_word_overlap: float = 0.5
    # Phrases a chatty model puts in front of its answer.
    preamble_prefixes: tuple[str, ...] = (
        "sure",
        "certainly",
        "absolutely",
        "of course",
        "here is",
        "here's",
        "here are",
        "okay",
        "ok",
        "as an ai",
        "i'm sorry",
        "i am sorry",
        "i apologize",
    )


@dataclass(frozen=True)
class ValidationResult:
    valid: bool
    reasons: tuple[str, ...]
    length_ratio: float
    word_overlap: float


def _words(text: str) -> list[str]:
    return _WORD.findall(text.lower())


def _starts_with_phrase(words: list[str], phrase: str) -> bool:
    expected = _WORD.findall(phrase.lower())
    return words[: len(expected)] == expected


class OutputValidator:
    def __init__(self, config: ValidatorConfig | None = None) -> None:
        self.config = config or ValidatorConfig()

    def check(self, original: str, rewritten: str) -> ValidationResult:
        original_words = _words(original)
        rewritten_words = _words(rewritten)
        if not original_words or not rewritten_words:
            return ValidationResult(False, ("empty input or output",), 0.0, 0.0)

        reasons: list[str] = []
        ratio = len(rewritten.strip()) / max(len(original.strip()), 1)
        if ratio < self.config.min_length_ratio:
            reasons.append(f"too short ({ratio:.2f} < {self.config.min_length_ratio})")
        if ratio > self.config.max_length_ratio:
            reasons.append(f"too long ({ratio:.2f} > {self.config.max_length_ratio})")

        for prefix in self.config.preamble_prefixes:
            # WHY the exemption: if the speaker really began with "okay", a rewrite that
            # also begins with "okay" is faithful, not a preamble.
            if _starts_with_phrase(rewritten_words, prefix) and not _starts_with_phrase(
                original_words, prefix
            ):
                reasons.append(f"starts with preamble {prefix!r}")
                break

        overlap = len(set(original_words) & set(rewritten_words)) / len(set(original_words))
        if overlap < self.config.min_word_overlap:
            reasons.append(f"low word overlap ({overlap:.2f} < {self.config.min_word_overlap})")

        return ValidationResult(not reasons, tuple(reasons), ratio, overlap)

    def validate(self, original: str, rewritten: str) -> bool:
        return self.check(original, rewritten).valid
