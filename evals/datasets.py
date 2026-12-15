"""Golden dataset loading (schema: evals/datasets/schema.md)."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Literal

from pydantic import BaseModel, Field

DATASET_DIR = Path(__file__).resolve().parent / "datasets"
ROOT = DATASET_DIR.parents[1]
SUITES: dict[str, Path] = {
    "smoke": DATASET_DIR / "smoke.jsonl",  # fixture reports, CI gate
    "india": DATASET_DIR / "india_golden.jsonl",  # human-reviewed questions over real Indian annual reports
    # converted from FinanceBench by `python -m evals.financebench` (CC-BY-NC, not redistributed: git-ignored)
    "financebench": ROOT / "data" / "financebench" / "suite.jsonl",
}


class GoldPage(BaseModel):
    ticker: str
    fiscal_year: int
    page: int


class GoldenItem(BaseModel):
    id: str
    question: str
    answer: float | list[float] | str | None = None
    answer_type: Literal["number", "text", "refusal"]
    unit: str | None = None
    company: list[str] = Field(default_factory=list)
    fiscal_year: list[int] = Field(default_factory=list)
    gold_pages: list[GoldPage] = Field(default_factory=list)
    question_type: str = "lookup"
    must_include: list[str] = Field(default_factory=list)
    refusal_kind: str | None = None
    notes: str = ""

    @property
    def gold_numbers(self) -> list[float]:
        if isinstance(self.answer, (int, float)):
            return [float(self.answer)]
        if isinstance(self.answer, list):
            return [float(x) for x in self.answer]
        return []

    @property
    def gold_page_keys(self) -> set[tuple[str, int, int]]:
        return {(p.ticker, p.fiscal_year, p.page) for p in self.gold_pages}


def load_suite(suite: str, path: Path | None = None) -> list[GoldenItem]:
    file = path or SUITES[suite]
    if not file.exists():
        return []
    return [
        GoldenItem.model_validate_json(line)
        for line in file.read_text(encoding="utf-8").splitlines()
        if line.strip()
    ]


def write_items(items: list[GoldenItem], path: Path) -> None:
    with path.open("w", encoding="utf-8") as fh:
        for item in items:
            fh.write(json.dumps(item.model_dump(), ensure_ascii=False) + "\n")
