"""Convert FinanceBench (open-source 150) into the FilingLens golden schema, for the documents we ingested.

    python scripts/download_financebench.py --limit-docs 5      # questions + PDFs into data/financebench/
    EMBEDDER=fastembed python -m backend.ingestion.cli --manifest data/financebench/manifest.yaml \\
        --pdf-dir data/financebench/pdfs
    python -m evals.financebench                                # -> data/financebench/suite.jsonl
    python -m evals.run --suite financebench --pipeline agent

FinanceBench is CC-BY-NC-4.0 (Patronus AI): the converted file stays in git-ignored data/, never committed.
Note: FinanceBench `evidence_page_num` is 0-based; our pages are 1-based (verified on AMD_2022_10K).
"""

from __future__ import annotations

import argparse
import json
import re
from pathlib import Path
from typing import Any

import yaml

from evals.datasets import ROOT, SUITES, GoldenItem, GoldPage, write_items

DEFAULT_DIR = ROOT / "data" / "financebench"
_NUMBER_ANSWER = re.compile(
    r"^\s*(?P<neg>-)?\$?\s?(?P<num>-?[\d,]+(?:\.\d+)?)\s*(?P<unit>%|million|billion|thousand)?\s*\.?\s*$",
    re.I,
)
_TYPE_MAP = {
    "metrics-generated": "calculation",
    "domain-relevant": "explanation",
    "novel-generated": "lookup",
}


def parse_numeric_answer(answer: str) -> tuple[float, str | None] | None:
    """'$1577.00' -> (1577.0, None); '24.6%' -> (24.6, '%'); '$5.6 billion' -> (5.6, 'USD billion')."""
    match = _NUMBER_ANSWER.match(answer)
    if not match:
        return None
    value = float(match.group("num").replace(",", ""))
    if match.group("neg"):
        value = -value
    unit = (match.group("unit") or "").lower()
    if unit == "%":
        return value, "%"
    return value, f"USD {unit}" if unit else None


def convert(questions: list[dict[str, Any]], doc_tickers: dict[str, tuple[str, int]]) -> list[GoldenItem]:
    items = []
    for q in questions:
        if q["doc_name"] not in doc_tickers:
            continue
        ticker, year = doc_tickers[q["doc_name"]]
        numeric = parse_numeric_answer(str(q["answer"]))
        pages = sorted(
            {
                int(e["evidence_page_num"]) + 1
                for e in q.get("evidence", [])
                if e.get("evidence_page_num") is not None
            }
        )
        items.append(
            GoldenItem(
                id=str(q["financebench_id"]).replace("financebench_id_", "fb-"),
                question=q["question"],
                answer=numeric[0] if numeric else str(q["answer"]),
                answer_type="number" if numeric else "text",
                unit=numeric[1] if numeric else None,
                company=[ticker],
                fiscal_year=[year],
                gold_pages=[GoldPage(ticker=ticker, fiscal_year=year, page=p) for p in pages],
                question_type=_TYPE_MAP.get(q.get("question_type", ""), "lookup"),
                notes=f"FinanceBench {q.get('question_type')} / {q.get('question_reasoning')}; doc {q['doc_name']}",
            )
        )
    return items


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    parser.add_argument("--questions", default=str(DEFAULT_DIR / "questions.jsonl"))
    parser.add_argument("--manifest", default=str(DEFAULT_DIR / "manifest.yaml"))
    parser.add_argument("--out", default=str(SUITES["financebench"]))
    args = parser.parse_args(argv)

    manifest = yaml.safe_load(Path(args.manifest).read_text())
    doc_tickers = {Path(r["file"]).stem: (r["ticker"], int(r["fiscal_year"])) for r in manifest["reports"]}
    questions = [json.loads(line) for line in Path(args.questions).read_text().splitlines() if line.strip()]
    items = convert(questions, doc_tickers)
    out = Path(args.out)
    out.parent.mkdir(parents=True, exist_ok=True)
    write_items(items, out)
    numeric = sum(1 for i in items if i.answer_type == "number")
    print(
        f"{len(items)} FinanceBench questions ({numeric} numeric) for {len(doc_tickers)} documents -> {out}"
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
