"""Structured outputs of the LLM-as-judge prompts (`judge_faithfulness`, `judge_explanation`)."""

from __future__ import annotations

from pydantic import BaseModel, Field


class ClaimVerdict(BaseModel):
    claim: int
    supported: bool
    reason: str = ""


class FaithfulnessVerdict(BaseModel):
    verdicts: list[ClaimVerdict] = Field(default_factory=list)


class ExplanationVerdict(BaseModel):
    score: int = Field(ge=1, le=5)
    missing: list[str] = Field(default_factory=list)
    errors: list[str] = Field(default_factory=list)
    reason: str = ""
