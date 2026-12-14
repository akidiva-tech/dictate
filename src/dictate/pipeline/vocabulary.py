"""Vocabulary corrections for technical terms and proper nouns (done in code, never by an LLM)."""

from __future__ import annotations

import tomllib
from pathlib import Path

import tomli_w

from .replace import PhraseReplacer


class VocabularyManager:
    """Maps how Whisper tends to write a term to how the user wants it written."""

    def __init__(self, corrections: dict[str, str] | None = None) -> None:
        self._replacer = PhraseReplacer()
        for spoken, written in (corrections or {}).items():
            self.add(spoken, written)

    @property
    def corrections(self) -> dict[str, str]:
        return self._replacer.mapping

    def add(self, spoken: str, written: str) -> None:
        self._replacer.set(spoken, written)

    def remove(self, spoken: str) -> bool:
        return self._replacer.remove(spoken)

    def correct(self, text: str) -> str:
        return self._replacer.apply(text)

    @classmethod
    def from_toml(cls, path: Path) -> VocabularyManager:
        manager = cls()
        if path.exists():
            with path.open("rb") as handle:
                data = tomllib.load(handle)
            for spoken, written in data.get("vocabulary", {}).items():
                manager.add(spoken, str(written))
        return manager

    def to_toml(self, path: Path) -> None:
        path.parent.mkdir(parents=True, exist_ok=True)
        with path.open("wb") as handle:
            tomli_w.dump({"vocabulary": self.corrections}, handle)


# A small starter list. Users extend it in dictionary.toml under [vocabulary].
DEFAULT_VOCABULARY: dict[str, str] = {
    "git hub": "GitHub",
    "get hub": "GitHub",
    "vs code": "VS Code",
    "visual studio code": "VS Code",
    "pie charm": "PyCharm",
    "docker": "Docker",
    "kubernetes": "Kubernetes",
    "post gre sql": "PostgreSQL",
    "postgres": "PostgreSQL",
    "my sequel": "MySQL",
    "ci cd": "CI/CD",
    "rest api": "REST API",
    "graph ql": "GraphQL",
    "web socket": "WebSocket",
    "type script": "TypeScript",
    "java script": "JavaScript",
    "python": "Python",
    "c sharp": "C#",
    "c plus plus": "C++",
    "linux": "Linux",
    "ubuntu": "Ubuntu",
    "terraform": "Terraform",
    "ansible": "Ansible",
    "open telemetry": "OpenTelemetry",
    "elastic search": "Elasticsearch",
    "mongo db": "MongoDB",
    "rabbit mq": "RabbitMQ",
    "aws": "AWS",
    "gcp": "GCP",
    "cloud flare": "Cloudflare",
    "digital ocean": "DigitalOcean",
}
