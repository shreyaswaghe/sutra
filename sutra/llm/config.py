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
