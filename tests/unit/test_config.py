from __future__ import annotations

from pathlib import Path

import pytest

from dictate.core.config import AppConfig
from dictate.core.errors import ConfigError


def test_defaults_match_the_spec() -> None:
    config = AppConfig()
    assert config.stt.model == "small.en"
    assert config.stt.compute_type == "int8"
    assert config.cleanup.enable_llm is False  # D4
    assert config.audio.max_duration_s == 120
    assert config.audio.pre_roll_ms == 300
    assert config.audio.post_roll_ms == 200
    assert config.llm.allow_remote is False
    assert config.cleanup.min_words_for_llm == 8


def test_load_without_file_gives_defaults(tmp_path: Path) -> None:
    assert AppConfig.load(tmp_path / "missing.toml", env={}) == AppConfig()


def test_load_file_and_env_override(tmp_path: Path) -> None:
    path = tmp_path / "config.toml"
    path.write_text('[stt]\nmodel = "base.en"\n[hotkey]\nkey = "KEY_F8"\n')
    config = AppConfig.load(path, env={"DICTATE_MODEL": "tiny.en", "DICTATE_LLM_ENABLED": "true"})
    assert config.stt.model == "tiny.en"  # env wins over file
    assert config.hotkey.key == "KEY_F8"
    assert config.cleanup.enable_llm is True


def test_typo_in_config_fails_fast_with_a_clear_message(tmp_path: Path) -> None:
    path = tmp_path / "config.toml"
    path.write_text("[stt]\nmodle = 'base.en'\n")
    with pytest.raises(ConfigError, match=r"stt\.modle"):
        AppConfig.load(path, env={})


def test_invalid_value_is_reported(tmp_path: Path) -> None:
    path = tmp_path / "config.toml"
    path.write_text('[hotkey]\nkey = "F9"\n')
    with pytest.raises(ConfigError, match="hotkey.key"):
        AppConfig.load(path, env={})


def test_invalid_toml_is_reported(tmp_path: Path) -> None:
    path = tmp_path / "config.toml"
    path.write_text("[stt\n")
    with pytest.raises(ConfigError, match="not valid TOML"):
        AppConfig.load(path, env={})


def test_save_and_reload_round_trip(tmp_path: Path) -> None:
    path = tmp_path / "config.toml"
    original = AppConfig()
    original.stt.model = "base.en"
    original.save(path)
    assert AppConfig.load(path, env={}).stt.model == "base.en"
