"""Configuration models, validated by Pydantic at startup (fail fast, clear message)."""

from __future__ import annotations

import os
import re
import tomllib
from pathlib import Path
from typing import Any, Literal

import tomli_w
from platformdirs import user_cache_dir, user_config_dir, user_data_dir
from pydantic import BaseModel, ConfigDict, Field, ValidationError, field_validator

from .errors import ConfigError

APP_NAME = "dictate"
CONFIG_FILE_NAME = "config.toml"
_KEY_NAME = re.compile(r"^KEY_[A-Z0-9_]+$")


class _Section(BaseModel):
    # WHY: forbid unknown keys so a typo in config.toml fails loudly instead of
    # being silently ignored.
    model_config = ConfigDict(extra="forbid")


class HotkeyConfig(_Section):
    key: str = Field(default="KEY_F9", description="Linux evdev key name for push-to-talk")
    cancel_key: str = Field(default="KEY_ESC", description="Key that cancels in-flight work")
    min_hold_ms: int = Field(
        default=150,
        ge=0,
        le=2000,
        description="Presses shorter than this are treated as accidental taps and ignored",
    )

    @field_validator("key", "cancel_key")
    @classmethod
    def _valid_key_name(cls, value: str) -> str:
        if not _KEY_NAME.match(value):
            raise ValueError(f"{value!r} is not an evdev key name such as KEY_F9")
        return value


class AudioConfig(_Section):
    max_duration_s: int = Field(default=120, ge=5, le=300, description="Max recording length")
    pre_roll_ms: int = Field(default=300, ge=0, le=2000)
    post_roll_ms: int = Field(default=200, ge=0, le=2000)
    keep_mic_open: bool = Field(
        default=False,
        description=(
            "Keep the microphone stream open so pre-roll audio exists. Off by default "
            "because the spec says the mic is used only while the hotkey is held."
        ),
    )
    vad_aggressiveness: int = Field(default=2, ge=0, le=3, description="WebRTC VAD mode")
    min_speech_ms: int = Field(
        default=120, ge=0, le=2000, description="Less speech than this counts as silence"
    )
    speech_padding_ms: int = Field(default=150, ge=0, le=1000)


class STTConfig(_Section):
    model: str = Field(default="small.en", description="faster-whisper model name")
    device: Literal["cpu", "cuda", "auto"] = "auto"
    compute_type: Literal["int8", "int8_float16", "float16", "float32"] = "int8"
    language: str = "en"
    initial_prompt: str = ""
    hotwords: list[str] = Field(default_factory=list)
    chunk_duration_s: int = Field(default=30, ge=5, le=60, description="Chunk long recordings")
    blocklist: list[str] = Field(
        default_factory=lambda: ["thank you.", "thanks for watching.", "thanks for watching!"],
        description="Known Whisper silence hallucinations (case-insensitive, exact match)",
    )


class CleanupConfig(_Section):
    enable_llm: bool = False
    dictionary_file: str = Field(
        default="dictionary.toml", description="Vocabulary and snippets (relative to config dir)"
    )
    filler_words: list[str] = Field(default_factory=lambda: ["um", "uh", "ah", "er"])
    min_words_for_llm: int = Field(
        default=8, ge=0, description="Utterances shorter than this skip the LLM"
    )


class LLMConfig(_Section):
    provider: Literal["ollama", "openai_compatible"] = "ollama"
    base_url: str = "http://localhost:11434"
    # ASSUMPTION (see DECISIONS.md D14): a ~3B model, per D4. Tag unverified until M5.
    model: str = "llama3.2:3b"
    temperature: float = Field(default=0.0, ge=0.0, le=0.1)
    max_output_ratio: float = Field(default=1.3, ge=1.0, le=2.0)
    timeout_s: float = Field(
        default=0.5, ge=0.1, le=30.0, description="Hard timeout, then fall back"
    )
    keep_alive: str = "10m"
    allow_remote: bool = False


class TimeoutConfig(_Section):
    """Explicit timeout for every external await (spec section 10)."""

    context_s: float = Field(default=1.0, gt=0)
    audio_s: float = Field(default=2.0, gt=0)
    stt_s: float = Field(default=15.0, gt=0)
    cleanup_s: float = Field(default=2.0, gt=0)
    inject_s: float = Field(default=5.0, gt=0)
    notify_s: float = Field(default=2.0, gt=0)
    shutdown_s: float = Field(default=3.0, gt=0)


InjectionMethod = Literal["paste", "paste_shift", "type"]


def _default_strategies() -> dict[str, InjectionMethod]:
    terminals = ["gnome-terminal", "konsole", "xterm", "alacritty", "kitty", "terminator", "tilix"]
    apps = ["code", "firefox", "chrome", "chromium"]
    strategies: dict[str, InjectionMethod] = {name: "paste_shift" for name in terminals}
    strategies.update({name: "paste" for name in apps})
    return strategies


class InjectionConfig(_Section):
    default_method: InjectionMethod = "paste"
    clipboard_restore_delay_ms: int = Field(default=200, ge=50, le=2000)
    command_timeout_s: float = Field(default=2.0, gt=0)
    per_app_strategies: dict[str, InjectionMethod] = Field(default_factory=_default_strategies)
    deny_apps: list[str] = Field(
        default_factory=lambda: ["keepassxc", "bitwarden", "1password"],
        description="Apps that must never be sent to a remote provider",
    )


class TelemetryConfig(_Section):
    enabled: bool = True
    db_path: str | None = None
    retention_days: int = Field(default=30, ge=1, le=365)


class AppConfig(_Section):
    hotkey: HotkeyConfig = Field(default_factory=HotkeyConfig)
    audio: AudioConfig = Field(default_factory=AudioConfig)
    stt: STTConfig = Field(default_factory=STTConfig)
    cleanup: CleanupConfig = Field(default_factory=CleanupConfig)
    llm: LLMConfig = Field(default_factory=LLMConfig)
    injection: InjectionConfig = Field(default_factory=InjectionConfig)
    timeouts: TimeoutConfig = Field(default_factory=TimeoutConfig)
    telemetry: TelemetryConfig = Field(default_factory=TelemetryConfig)

    @property
    def config_dir(self) -> Path:
        return Path(user_config_dir(APP_NAME))

    @property
    def data_dir(self) -> Path:
        return Path(user_data_dir(APP_NAME))

    @property
    def cache_dir(self) -> Path:
        return Path(user_cache_dir(APP_NAME))

    @property
    def dictionary_path(self) -> Path:
        return self.config_dir / self.cleanup.dictionary_file

    @classmethod
    def load(cls, path: Path | None = None, env: dict[str, str] | None = None) -> AppConfig:
        """Load config from TOML (if present) plus ``DICTATE_*`` environment overrides.

        Raises ConfigError with a readable message on any problem.
        """
        environ = dict(os.environ) if env is None else env
        config_file = path or Path(user_config_dir(APP_NAME)) / CONFIG_FILE_NAME
        data: dict[str, Any] = {}
        if config_file.exists():
            try:
                with config_file.open("rb") as handle:
                    data = tomllib.load(handle)
            except tomllib.TOMLDecodeError as exc:
                raise ConfigError(f"{config_file} is not valid TOML: {exc}") from exc

        _apply_env_overrides(data, environ)
        try:
            return cls.model_validate(data)
        except ValidationError as exc:
            problems = "; ".join(
                f"{'.'.join(str(p) for p in err['loc'])}: {err['msg']}" for err in exc.errors()
            )
            raise ConfigError(f"Invalid configuration in {config_file}: {problems}") from exc

    def save(self, path: Path | None = None) -> Path:
        config_file = path or self.config_dir / CONFIG_FILE_NAME
        config_file.parent.mkdir(parents=True, exist_ok=True)
        with config_file.open("wb") as handle:
            tomli_w.dump(self.model_dump(exclude_none=True), handle)
        return config_file

    def to_toml(self) -> str:
        return tomli_w.dumps(self.model_dump(exclude_none=True))


def _apply_env_overrides(data: dict[str, Any], environ: dict[str, str]) -> None:
    """Mutate ``data`` with the small set of supported environment overrides."""
    if model := environ.get("DICTATE_MODEL"):
        data.setdefault("stt", {})["model"] = model
    if device := environ.get("DICTATE_DEVICE"):
        data.setdefault("stt", {})["device"] = device
    if key := environ.get("DICTATE_HOTKEY"):
        data.setdefault("hotkey", {})["key"] = key
    if (llm := environ.get("DICTATE_LLM_ENABLED")) is not None:
        data.setdefault("cleanup", {})["enable_llm"] = llm.strip().lower() in {"1", "true", "yes"}
