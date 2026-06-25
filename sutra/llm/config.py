from __future__ import annotations

import json
import os
from dataclasses import dataclass, field
from pathlib import Path


@dataclass
class LLMConfig:
    base_url: str = "http://localhost:11434/v1"
    model: str = "qwen2.5:3b"
    api_key: str = "ollama"
    temperature: float = 0.0
    max_tokens: int = 512
    # Ollama context window — smaller = faster; 2048 is enough for tool-use loops
    num_ctx: int = 2048
    # Tool-call retry budget when model returns malformed JSON
    max_tool_retries: int = 2

    @classmethod
    def load(cls, catalogue_root: Path | None = None) -> "LLMConfig":
        """
        Precedence: env vars > .sutra/llm.json > defaults.

        Convenience: ``SUTRA_LLM_PROVIDER`` sets sensible defaults for a
        named provider. Explicit ``SUTRA_LLM_BASE_URL`` / _MODEL / _API_KEY
        still override the preset. Supported presets:

          - openai      → api.openai.com/v1, default model gpt-4o-mini,
                          api_key from OPENAI_API_KEY.
          - openrouter  → openrouter.ai/api/v1, default model
                          anthropic/claude-3.5-sonnet, api_key from
                          OPENROUTER_API_KEY. Use this to drive Claude
                          (or any provider) through the same OpenAI SDK.
          - ollama      → localhost:11434/v1 (the existing default).
        """
        cfg = cls()

        if catalogue_root is not None:
            cfg_file = catalogue_root / ".sutra" / "llm.json"
            if cfg_file.exists():
                try:
                    data = json.loads(cfg_file.read_text())
                    for k, v in data.items():
                        if hasattr(cfg, k):
                            setattr(cfg, k, v)
                except Exception:
                    pass

        # Provider preset — applied AFTER llm.json so explicit env vars below
        # can still override, but a typo-free way to point at a remote API.
        provider = (os.environ.get("SUTRA_LLM_PROVIDER") or "").strip().lower()
        if provider == "openai":
            cfg.base_url = "https://api.openai.com/v1"
            cfg.model    = cfg.model if cfg.model != "qwen2.5:3b" else "gpt-4o-mini"
            cfg.api_key  = os.environ.get("OPENAI_API_KEY", "") or cfg.api_key
        elif provider == "openrouter":
            cfg.base_url = "https://openrouter.ai/api/v1"
            cfg.model    = cfg.model if cfg.model != "qwen2.5:3b" else "anthropic/claude-3.5-sonnet"
            cfg.api_key  = os.environ.get("OPENROUTER_API_KEY", "") or cfg.api_key
        elif provider == "ollama":
            cfg.base_url = "http://localhost:11434/v1"
            cfg.api_key  = "ollama"

        # Explicit vars still win — last word in precedence.
        if base_url := os.environ.get("SUTRA_LLM_BASE_URL"):
            cfg.base_url = base_url
        if model := os.environ.get("SUTRA_LLM_MODEL"):
            cfg.model = model
        if api_key := os.environ.get("SUTRA_LLM_API_KEY"):
            cfg.api_key = api_key

        return cfg

    def save(self, catalogue_root: Path) -> None:
        cfg_file = catalogue_root / ".sutra" / "llm.json"
        cfg_file.parent.mkdir(parents=True, exist_ok=True)
        cfg_file.write_text(json.dumps({
            "base_url":    self.base_url,
            "model":       self.model,
            "temperature": self.temperature,
            "max_tokens":  self.max_tokens,
            "num_ctx":     self.num_ctx,
        }, indent=2))
