"""Retrieval ablation: which retrieval configuration finds the gold page? No LLM involved.

    python -m evals.retrieval_ablation --suite smoke
    python -m evals.retrieval_ablation --suite india --reranker fastembed

Configurations (each run on the question text alone, the way a naive RAG system would):
  keyword (FTS) | vector | hybrid (RRF) | hybrid + rerank | hybrid + rerank + filters (company/year, as the agent does)

Metrics at *page* level: Hit@5 (a gold page is in the top 5), MRR@10 (1 / rank of the first gold page).
Results: evals/results/retrieval_ablation.md (+ .json).
"""

from __future__ import annotations

import argparse
import json
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path

from backend.app.settings import get_settings
from backend.retrieval.models import get_embedder, get_reranker
from backend.retrieval.search import Filters, Mode, RetrievedChunk, Retriever
from evals.datasets import GoldenItem, load_suite

RESULTS_DIR = Path(__file__).resolve().parent / "results"


@dataclass(frozen=True)
class Config:
    name: str
    mode: Mode
    rerank: bool
    use_filters: bool


CONFIGS = [
    Config("keyword (FTS)", "keyword", False, False),
    Config("vector", "vector", False, False),
    Config("hybrid (RRF)", "hybrid", False, False),
    Config("hybrid + rerank", "hybrid", True, False),
    Config("hybrid + rerank + filters", "hybrid", True, True),
]


def page_ranks(results: list[RetrievedChunk]) -> list[tuple[str, int, int]]:
    """Distinct pages in rank order."""
    seen: list[tuple[str, int, int]] = []
    for r in results:
        key = (r.ticker, r.fiscal_year, r.page)
        if key not in seen:
            seen.append(key)
    return seen


def score_item(item: GoldenItem, results: list[RetrievedChunk]) -> dict[str, float]:
    pages = page_ranks(results)
    gold = item.gold_page_keys
    first = next((i for i, p in enumerate(pages[:10], start=1) if p in gold), None)
    return {"hit@5": 1.0 if first and first <= 5 else 0.0, "mrr": 1.0 / first if first else 0.0}


def run(suite: str, corpora: tuple[str, ...], reranker_kind: str | None = None) -> dict[str, object]:
    settings = get_settings()
    items = [i for i in load_suite(suite) if i.gold_pages]
    retriever = Retriever(settings, get_embedder(settings), get_reranker(settings, reranker_kind))
    table: dict[str, dict[str, float]] = {}
    for cfg in CONFIGS:
        per_type: dict[str, list[dict[str, float]]] = {}
        for item in items:
            filters = Filters(
                tickers=tuple(item.company) if cfg.use_filters else (),
                fiscal_years=tuple(item.fiscal_year)
                if cfg.use_filters and len(item.fiscal_year) == 1
                else (),
                corpora=corpora,
            )
            results = retriever.search(item.question, filters, k=10, mode=cfg.mode, rerank=cfg.rerank)
            per_type.setdefault("all", []).append(score_item(item, results))
            per_type.setdefault(item.question_type, []).append(score_item(item, results))
        table[cfg.name] = {
            f"{t}:{m}": round(sum(s[m] for s in scores) / len(scores), 3)
            for t, scores in per_type.items()
            for m in ("hit@5", "mrr")
        }
    return {
        "suite": suite,
        "n_questions": len(items),
        "embedder": retriever.embedder.model_id,
        "reranker": retriever.reranker.name if retriever.reranker else "none",
        "date": datetime.now(UTC).strftime("%Y-%m-%d"),
        "results": table,
    }


def to_markdown(report: dict[str, object]) -> str:
    results: dict[str, dict[str, float]] = report["results"]  # type: ignore[assignment]
    types = sorted({k.split(":")[0] for r in results.values() for k in r} - {"all"})
    lines = [
        f"# Retrieval ablation — `{report['suite']}` suite",
        "",
        f"{report['date']} · {report['n_questions']} questions with gold pages · embedder `{report['embedder']}` · "
        f"reranker `{report['reranker']}` · page-level metrics",
        "",
        "| Configuration | Hit@5 | MRR@10 | " + " | ".join(f"Hit@5 {t}" for t in types) + " |",
        "|---|---|---|" + "---|" * len(types),
    ]
    for name, r in results.items():
        cells = [f"{r['all:hit@5']:.2f}", f"{r['all:mrr']:.2f}"] + [
            f"{r.get(f'{t}:hit@5', 0):.2f}" for t in types
        ]
        lines.append(f"| {name} | " + " | ".join(cells) + " |")
    lines += [
        "",
        "Queries are the raw question text. The last row adds the company/year filters the agent extracts.",
        "On the `smoke` suite the embedder is the deterministic *hash* embedder used in CI (lexical), so these",
        "numbers are a regression signal; real-model numbers come from the `india` suite with `EMBEDDER=fastembed`.",
    ]
    return "\n".join(lines) + "\n"


def main() -> None:
    parser = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    parser.add_argument("--suite", default="smoke", choices=["smoke", "india", "financebench"])
    parser.add_argument("--reranker", default=None, choices=["fastembed", "overlap", "none"])
    args = parser.parse_args()
    corpora = {"smoke": ("fixture",), "india": ("india",), "financebench": ("financebench",)}[args.suite]
    report = run(args.suite, corpora, args.reranker)
    RESULTS_DIR.mkdir(exist_ok=True)
    suffix = "" if args.suite == "smoke" else f"_{args.suite}"
    (RESULTS_DIR / f"retrieval_ablation{suffix}.json").write_text(json.dumps(report, indent=2) + "\n")
    md = to_markdown(report)
    (RESULTS_DIR / f"retrieval_ablation{suffix}.md").write_text(md)
    print(md)


if __name__ == "__main__":
    main()
