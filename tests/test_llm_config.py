"""LLMConfig provider presets — verifies the SUTRA_LLM_PROVIDER shortcut
flips base_url + default model + api-key source for each supported
provider. The explicit SUTRA_LLM_* env vars must still win as the
last word in precedence."""
from __future__ import annotations

import os

import pytest

from sutra.llm.config import LLMConfig


@pytest.fixture(autouse=True)
def _clean_env(monkeypatch):
    # Wipe every SUTRA_LLM_* / provider API key var so test order
    # doesn't matter and the defaults are pristine.
    for k in (
        "SUTRA_LLM_PROVIDER", "SUTRA_LLM_BASE_URL", "SUTRA_LLM_MODEL",
        "SUTRA_LLM_API_KEY",
        "OPENAI_API_KEY", "ANTHROPIC_API_KEY", "OPENROUTER_API_KEY",
    ):
        monkeypatch.delenv(k, raising=False)


def test_no_provider_returns_ollama_defaults():
    cfg = LLMConfig.load()
    assert cfg.base_url == "http://localhost:11434/v1"
    assert cfg.model    == "qwen2.5:3b"
    assert cfg.api_key  == "ollama"


def test_openai_preset(monkeypatch):
    monkeypatch.setenv("SUTRA_LLM_PROVIDER", "openai")
    monkeypatch.setenv("OPENAI_API_KEY", "sk-test-openai")
    cfg = LLMConfig.load()
    assert cfg.base_url == "https://api.openai.com/v1"
    assert cfg.model    == "gpt-4o-mini"
    assert cfg.api_key  == "sk-test-openai"


def test_anthropic_preset(monkeypatch):
    monkeypatch.setenv("SUTRA_LLM_PROVIDER", "anthropic")
    monkeypatch.setenv("ANTHROPIC_API_KEY", "sk-ant-test")
    cfg = LLMConfig.load()
    assert cfg.base_url == "https://api.anthropic.com/v1"
    assert cfg.model    == "claude-sonnet-4-6"
    assert cfg.api_key  == "sk-ant-test"


def test_openrouter_preset(monkeypatch):
    monkeypatch.setenv("SUTRA_LLM_PROVIDER", "openrouter")
    monkeypatch.setenv("OPENROUTER_API_KEY", "sk-or-test")
    cfg = LLMConfig.load()
    assert cfg.base_url == "https://openrouter.ai/api/v1"
    assert cfg.model    == "anthropic/claude-3.5-sonnet"
    assert cfg.api_key  == "sk-or-test"


def test_ollama_preset_explicit(monkeypatch):
    monkeypatch.setenv("SUTRA_LLM_PROVIDER", "ollama")
    cfg = LLMConfig.load()
    assert cfg.base_url == "http://localhost:11434/v1"
    assert cfg.api_key  == "ollama"


def test_unknown_provider_keeps_defaults(monkeypatch):
    monkeypatch.setenv("SUTRA_LLM_PROVIDER", "no-such-thing")
    cfg = LLMConfig.load()
    # Falls through every elif — defaults remain.
    assert cfg.base_url == "http://localhost:11434/v1"


def test_provider_case_insensitive(monkeypatch):
    monkeypatch.setenv("SUTRA_LLM_PROVIDER", "  Anthropic  ")
    monkeypatch.setenv("ANTHROPIC_API_KEY", "sk-x")
    cfg = LLMConfig.load()
    assert cfg.base_url == "https://api.anthropic.com/v1"
    assert cfg.api_key  == "sk-x"


def test_explicit_env_vars_beat_preset(monkeypatch):
    """Last-word precedence: SUTRA_LLM_BASE_URL / _MODEL / _API_KEY
    win over the provider preset defaults."""
    monkeypatch.setenv("SUTRA_LLM_PROVIDER", "anthropic")
    monkeypatch.setenv("ANTHROPIC_API_KEY", "preset-key")
    monkeypatch.setenv("SUTRA_LLM_BASE_URL", "https://custom.example.com/v1")
    monkeypatch.setenv("SUTRA_LLM_MODEL",    "custom-model")
    monkeypatch.setenv("SUTRA_LLM_API_KEY",  "explicit-key")
    cfg = LLMConfig.load()
    assert cfg.base_url == "https://custom.example.com/v1"
    assert cfg.model    == "custom-model"
    assert cfg.api_key  == "explicit-key"


def test_preset_keeps_explicit_model_override(monkeypatch):
    """Preset only fills in the model when it's still the qwen2.5:3b
    default — a user-specified SUTRA_LLM_MODEL is preserved."""
    monkeypatch.setenv("SUTRA_LLM_PROVIDER", "anthropic")
    monkeypatch.setenv("ANTHROPIC_API_KEY", "sk-x")
    monkeypatch.setenv("SUTRA_LLM_MODEL", "claude-opus-4-7")
    cfg = LLMConfig.load()
    assert cfg.model == "claude-opus-4-7"


def test_llm_json_under_catalogue_root(tmp_path, monkeypatch):
    import json
    sutra_dir = tmp_path / ".sutra"
    sutra_dir.mkdir()
    (sutra_dir / "llm.json").write_text(json.dumps({
        "base_url": "https://file.example.com/v1",
        "model":    "from-file",
    }))
    cfg = LLMConfig.load(catalogue_root=tmp_path)
    assert cfg.base_url == "https://file.example.com/v1"
    assert cfg.model    == "from-file"


def test_env_vars_beat_llm_json(tmp_path, monkeypatch):
    """Env vars are the LAST word — they beat both presets AND llm.json."""
    import json
    sutra_dir = tmp_path / ".sutra"
    sutra_dir.mkdir()
    (sutra_dir / "llm.json").write_text(json.dumps({
        "base_url": "https://file.example.com/v1",
    }))
    monkeypatch.setenv("SUTRA_LLM_BASE_URL", "https://env.example.com/v1")
    cfg = LLMConfig.load(catalogue_root=tmp_path)
    assert cfg.base_url == "https://env.example.com/v1"
