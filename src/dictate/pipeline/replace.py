"""Shared single-pass, whole-phrase, case-insensitive replacement.

WHY single pass: replacing one phrase at a time lets an earlier replacement's output be
rewritten again by a later rule (for example a snippet that expands into a word that is
itself a vocabulary key). One combined pattern makes each input word match at most once.
"""

from __future__ import annotations

import re


class PhraseReplacer:
    def __init__(self) -> None:
        self._mapping: dict[str, str] = {}
        self._pattern: re.Pattern[str] | None = None

    @property
    def mapping(self) -> dict[str, str]:
        return dict(self._mapping)

    def set(self, phrase: str, replacement: str) -> None:
        key = phrase.strip().lower()
        if not key:
            raise ValueError("phrase must not be empty")
        self._mapping[key] = replacement
        self._pattern = None

    def remove(self, phrase: str) -> bool:
        removed = self._mapping.pop(phrase.strip().lower(), None) is not None
        if removed:
            self._pattern = None
        return removed

    def apply(self, text: str) -> str:
        if not self._mapping:
            return text
        if self._pattern is None:
            # Longest phrases first so "git hub actions" beats "git hub".
            alternatives = "|".join(
                re.escape(key).replace(r"\ ", r"\s+")
                for key in sorted(self._mapping, key=len, reverse=True)
            )
            self._pattern = re.compile(rf"(?<!\w)(?:{alternatives})(?!\w)", re.IGNORECASE)
        mapping = self._mapping

        def substitute(match: re.Match[str]) -> str:
            key = re.sub(r"\s+", " ", match.group(0).lower())
            # WHY a function, not a template string: replacements may contain backslashes.
            return mapping.get(key, match.group(0))

        return self._pattern.sub(substitute, text)
