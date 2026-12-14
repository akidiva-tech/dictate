"""Snippet expansion: a short spoken trigger becomes a fixed block of text, exactly as written."""

from __future__ import annotations

import tomllib
from pathlib import Path

import tomli_w

from .replace import PhraseReplacer


class SnippetManager:
    def __init__(self, snippets: dict[str, str] | None = None) -> None:
        self._replacer = PhraseReplacer()
        for trigger, expansion in (snippets or {}).items():
            self.add(trigger, expansion)

    @property
    def snippets(self) -> dict[str, str]:
        return self._replacer.mapping

    def add(self, trigger: str, expansion: str) -> None:
        self._replacer.set(trigger, expansion)

    def remove(self, trigger: str) -> bool:
        return self._replacer.remove(trigger)

    def expand(self, text: str) -> str:
        return self._replacer.apply(text)

    @classmethod
    def from_toml(cls, path: Path) -> SnippetManager:
        manager = cls()
        if path.exists():
            with path.open("rb") as handle:
                data = tomllib.load(handle)
            for trigger, expansion in data.get("snippets", {}).items():
                manager.add(trigger, str(expansion))
        return manager

    def to_toml(self, path: Path) -> None:
        path.parent.mkdir(parents=True, exist_ok=True)
        with path.open("wb") as handle:
            tomli_w.dump({"snippets": self.snippets}, handle)


# WHY empty: the old defaults ("email" -> user@example.com, "date" -> "{{DATE}}") rewrote
# ordinary words in everyone's dictation. Snippets are strictly opt-in, from dictionary.toml.
DEFAULT_SNIPPETS: dict[str, str] = {}
