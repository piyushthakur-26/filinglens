"""Disk cache for LLM responses (evals only).

Re-running an eval suite with the same prompts, inputs and model replays stored responses: runs are reproducible,
fast, and do not spend free-tier quota. The key covers everything that can change the output.
"""

from __future__ import annotations

import hashlib
import json
from dataclasses import asdict
from pathlib import Path
from typing import Any

from backend.llm.base import LLMProvider, LLMResponse, LLMUsage, RenderedPrompt


class CachingLLM:
    """Wraps a provider; responses are stored as one JSON file per key under `cache_dir`."""

    def __init__(self, inner: LLMProvider, cache_dir: str | Path) -> None:
        self.inner = inner
        self.name = f"cached:{inner.name}"
        self.cache_dir = Path(cache_dir)
        self.cache_dir.mkdir(parents=True, exist_ok=True)
        self.hits = 0
        self.misses = 0

    @property
    def model(self) -> str:
        return self.inner.model

    def key(self, prompt: RenderedPrompt, json_schema: dict[str, Any] | None) -> str:
        payload = json.dumps(
            {
                "model": self.inner.model,
                "provider": self.inner.name,
                "prompt": [prompt.prompt_id, prompt.version, prompt.system, prompt.user],
                "schema": json_schema,
            },
            sort_keys=True,
            ensure_ascii=False,
        )
        return hashlib.sha256(payload.encode()).hexdigest()

    def complete(self, prompt: RenderedPrompt, *, json_schema: dict[str, Any] | None = None) -> LLMResponse:
        path = self.cache_dir / f"{self.key(prompt, json_schema)}.json"
        if path.is_file():
            data = json.loads(path.read_text(encoding="utf-8"))
            self.hits += 1
            usage = LLMUsage(**{**data["usage"], "latency_ms": 0.0})
            return LLMResponse(text=data["text"], usage=usage)
        response = self.inner.complete(prompt, json_schema=json_schema)
        self.misses += 1
        tmp = path.with_suffix(".tmp")
        tmp.write_text(json.dumps({"text": response.text, "usage": asdict(response.usage)}), encoding="utf-8")
        tmp.replace(path)
        return response
