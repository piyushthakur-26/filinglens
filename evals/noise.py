"""Hallucination injection for evals: make the answer-writing model state wrong numbers some of the time.

The offline FakeLLM never invents numbers, so on its own it cannot show what the deterministic verifier is for.
`NoisyLLM` wraps any provider and, for a deterministic share of `answer` / `baseline_answer` calls, inflates every
claimed number by 8% (in the claim value and in the text) — the classic "plausible but wrong figure" failure.
With the verifier on, those claims fail the page check and are repaired or withheld; with it off, they reach
the user. The ablation's "Confidently wrong" column measures exactly that.
"""

from __future__ import annotations

import hashlib
import json
import re
from typing import Any

from backend.core.numbers import extract_numbers, format_indian
from backend.llm.base import LLMProvider, LLMResponse, RenderedPrompt

NOISY_PROMPTS = {"answer", "baseline_answer"}
FACTOR = 1.08


def _restyle(raw: str, value: float) -> str:
    decimals = len(raw.split(".")[1]) if "." in raw else 0
    if "," in raw:
        return format_indian(value, decimals)
    return f"{value:.{decimals}f}"


def corrupt_text(text: str, originals: list[float]) -> str:
    """Replace each mention of an original value in `text` with the inflated value, keeping its formatting."""
    out = text
    for mention in extract_numbers(text):
        if any(abs(mention.value - o) <= max(0.011, abs(o) * 1e-4) for o in originals):
            out = re.sub(rf"(?<![\d,.]){re.escape(mention.raw)}(?![\d,]|\.\d)",
                         _restyle(mention.raw, mention.value * FACTOR), out, count=1)  # fmt: skip
    return out


class NoisyLLM:
    def __init__(self, inner: LLMProvider, rate: float) -> None:
        self.inner = inner
        self.rate = rate
        self.name = f"noisy:{inner.name}"
        self.corrupted = 0

    @property
    def model(self) -> str:
        return f"{self.inner.model}+hallucinate{self.rate:.0%}"

    def _selected(self, prompt: RenderedPrompt) -> bool:
        # keyed on the question only, so every ablation config corrupts the same questions
        key = str(prompt.variables.get("question", prompt.user))
        digest = hashlib.sha256(key.encode()).hexdigest()
        return int(digest[:8], 16) % 1000 < self.rate * 1000

    def complete(self, prompt: RenderedPrompt, *, json_schema: dict[str, Any] | None = None) -> LLMResponse:
        response = self.inner.complete(prompt, json_schema=json_schema)
        if prompt.prompt_id not in NOISY_PROMPTS or not self._selected(prompt):
            return response
        try:
            data = json.loads(response.text)
        except json.JSONDecodeError:
            return response
        originals = [
            float(c["value"]) for c in data.get("claims", []) if isinstance(c.get("value"), (int, float))
        ]
        if not originals:
            return response
        for claim in data["claims"]:
            if isinstance(claim.get("value"), (int, float)):
                claim["value"] = round(float(claim["value"]) * FACTOR, 4)
            claim["text"] = corrupt_text(str(claim.get("text", "")), originals)
        data["narrative"] = corrupt_text(str(data.get("narrative", "")), originals)
        self.corrupted += 1
        return LLMResponse(text=json.dumps(data, ensure_ascii=False), usage=response.usage)
