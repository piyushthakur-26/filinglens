"""Eval runner: score a pipeline on a golden suite, write results, update the scorecard, gate CI.

    python -m evals.run --suite smoke --pipeline agent --gate        # CI: fixtures + FakeLLM, fails on regressions
    python -m evals.run --suite india --pipeline agent               # real reports + Gemini/Groq (keys needed)
    python -m evals.run --suite smoke --ablation                     # naive RAG -> ... -> full agent table
    python -m evals.run --suite financebench --config hybrid_rerank  # one ablation config

Outputs: evals/results/<date>_<suite>_<config>.json (per-item + summary), evals/results/LATEST.json/.md
(scorecard served at GET /evals/latest), and with --ablation evals/results/ablation_<suite>.md.
LLM responses are cached on disk (.cache/llm) for real providers, so re-runs are reproducible and free.
"""

from __future__ import annotations

import argparse
import json
import subprocess
import sys
import time
from collections import defaultdict
from dataclasses import dataclass
from datetime import date
from pathlib import Path
from typing import Any, Literal

from backend.agent.baseline import run_baseline
from backend.agent.runner import AgentRunner
from backend.app.settings import Settings, get_settings
from backend.db.repo import PageStore
from backend.guardrails.checks import sanitize_document_text
from backend.llm.base import LLMError, LLMProvider, complete_structured
from backend.llm.cache import CachingLLM
from backend.llm.factory import build_llm
from backend.llm.prompts import render
from backend.retrieval.models import get_embedder, get_reranker
from backend.retrieval.search import Retriever
from evals import metrics as m
from evals.datasets import GoldenItem, load_suite
from evals.judges import ExplanationVerdict, FaithfulnessVerdict
from evals.noise import NoisyLLM

ROOT = Path(__file__).resolve().parents[1]
RESULTS_DIR = ROOT / "evals" / "results"
SUITE_CORPORA = {"smoke": ("fixture",), "india": ("india",), "financebench": ("financebench",)}
GATED_METRICS = (
    "accuracy",
    "numeric_accuracy",
    "refusal_accuracy",
    "citation_precision",
    "hit_at_5",
    "faithfulness",
)
GATE_MAX_DROP = 0.05  # fail CI if a gated metric drops by more than 5 points vs. the committed baseline


@dataclass(frozen=True)
class Config:
    name: str
    label: str
    pipeline: Literal["baseline", "agent"]
    mode: Literal["hybrid", "vector", "keyword"] = "hybrid"
    rerank: bool = True
    use_sql: bool = True
    verify: bool = True


CONFIGS: dict[str, Config] = {
    c.name: c
    for c in [
        Config(
            "naive_rag", "Naive RAG (vector top-6, one LLM call)", "baseline", mode="vector", rerank=False
        ),
        Config("hybrid", "+ hybrid search (vector + FTS, RRF)", "baseline", rerank=False),
        Config("hybrid_rerank", "+ reranker", "baseline"),
        Config(
            "agent_loop", "+ agent loop (plan, filters, grade, rewrite)", "agent", use_sql=False, verify=False
        ),
        Config("agent_sql", "+ SQL tool + calculator", "agent", verify=False),
        Config("agent_full", "+ verifier & repair (FilingLens)", "agent"),
    ]
}
ABLATION_ORDER = list(CONFIGS)


# ---- running ---------------------------------------------------------------------------------------------------


class Pipeline:
    """Runs one config over questions, sharing models/DB handles across items."""

    def __init__(
        self, config: Config, settings: Settings, corpora: tuple[str, ...], llm: LLMProvider
    ) -> None:
        self.config = config
        self.settings = settings.model_copy(
            update={
                "agent_use_sql": config.use_sql,
                "agent_verify": config.verify,
                "search_corpora": ",".join(corpora),
            }
        )
        self.corpora = corpora
        self.llm = llm
        self.retriever = Retriever(self.settings, get_embedder(self.settings), get_reranker(self.settings))
        self.pages = PageStore(self.settings.database_url)
        self.runner = (
            AgentRunner.from_settings(self.settings, corpora=corpora) if config.pipeline == "agent" else None
        )
        if self.runner is not None:
            self.runner.retriever = self.retriever
            self.runner.pages = self.pages

    def ask(self, question: str) -> dict[str, Any]:
        if self.runner is not None:
            return self.runner.ask(question, llm=self.llm)
        return run_baseline(
            question, settings=self.settings, retriever=self.retriever, pages=self.pages, llm=self.llm,
            corpora=self.corpora, k=6, rerank=self.config.rerank, mode=self.config.mode,
        )  # fmt: skip


def judge_sources(response: dict[str, Any], pages: PageStore) -> list[dict[str, str]]:
    """What the judge may check claims against: the full text of every cited page, plus calculator results."""
    sources: list[dict[str, str]] = []
    keys = {(int(c["document_id"]), int(c["page"])) for c in response.get("citations", [])}
    texts = pages.get_many(keys)
    for c in response.get("citations", []):
        text = texts.get((int(c["document_id"]), int(c["page"])))
        if text:
            sources.append({"id": str(c["n"]), "text": sanitize_document_text(text)[0][:6000]})
    for call in response.get("steps", []):
        if call.get("name") == "calculator" and not call.get("error"):
            args = call.get("args", {})
            sources.append({"id": f"calc{len(sources)}",
                            "text": f"Calculator: {args.get('expression')} with {args.get('variables')} -> "
                                    f"{call.get('summary')}"})  # fmt: skip
    return sources


def faithfulness(
    question: str, response: dict[str, Any], pages: PageStore, judge: LLMProvider
) -> float | None:
    """Share of the answer's claims the judge finds supported by the cited pages."""
    claims = [str(c.get("text", "")) for c in response.get("claims", []) if c.get("text")]
    if m.is_refusal(response) or not claims:
        return None
    sources = judge_sources(response, pages)
    if not sources:
        return 0.0
    verdict, _ = complete_structured(
        judge,
        render("judge_faithfulness", question=question, claims=claims, sources=sources),
        FaithfulnessVerdict,
    )
    supported = {v.claim for v in verdict.verdicts if v.supported}
    return len([i for i in range(len(claims)) if i in supported]) / len(claims)


def explanation_score(item: GoldenItem, response: dict[str, Any], judge: LLMProvider) -> int | None:
    if item.answer_type != "text" or not isinstance(item.answer, str):
        return None
    verdict, _ = complete_structured(
        judge,
        render("judge_explanation", question=item.question, reference=item.answer, key_points=item.must_include,
               answer=str(response.get("answer", ""))),
        ExplanationVerdict,
    )  # fmt: skip
    return verdict.score


def score_item(
    item: GoldenItem, response: dict[str, Any], pages: PageStore, judge: LLMProvider | None
) -> dict[str, Any]:
    refused = m.is_refusal(response)
    numeric = m.numeric_correct(item, response) if item.answer_type == "number" else None
    coverage = m.must_include_coverage(item, response)
    ranks = m.retrieval_ranks(item, response)
    faith = judge_score = None
    judge_error = None
    if judge is not None:
        try:
            faith = faithfulness(item.question, response, pages, judge)
            judge_score = explanation_score(item, response, judge)
        except LLMError as err:
            judge_error = str(err)[:200]
    if item.answer_type == "refusal":
        correct: bool | None = refused
    elif item.answer_type == "number":
        correct = bool(numeric) and not refused
    elif coverage is not None:
        correct = not refused and coverage >= 0.5
    elif judge_score is not None:
        correct = not refused and judge_score >= 4
    else:
        correct = None
    usage = response.get("usage") or {}
    return {
        "id": item.id,
        "question": item.question,
        "question_type": item.question_type,
        "answer_type": item.answer_type,
        "correct": correct,
        "numeric_correct": numeric,
        "refused": refused,
        "refusal_correct": m.refusal_correct(item, response),
        "citation_precision": m.citation_precision(item, response),
        "citation_hit": m.citation_hit(item, response),
        "hit_at_5": ranks[0] if ranks else None,
        "rr": ranks[1] if ranks else None,
        "must_include": coverage,
        "faithfulness": faith,
        "explanation_score": judge_score,
        "judge_error": judge_error,
        "verification": (response.get("verification") or {}).get("status"),
        "latency_ms": response.get("latency_ms", 0),
        "cost_usd": float(usage.get("cost_usd", 0.0)),
        "tokens": int(usage.get("input_tokens", 0)) + int(usage.get("output_tokens", 0)),
        "llm_calls": int(usage.get("llm_calls", 0)),
        "gold": item.answer,
        "answer": str(response.get("answer", ""))[:1500],
        "citations": [
            f"{c['ticker']} FY{c['fiscal_year'] % 100} p.{c['page']}" for c in response.get("citations", [])
        ],
        "error": response.get("_error"),
    }


def _rate(rows: list[dict[str, Any]], key: str) -> float | None:
    values = [float(r[key]) for r in rows if r.get(key) is not None]
    return m.mean(values)


def summarise(rows: list[dict[str, Any]]) -> dict[str, Any]:
    answered = [r for r in rows if not r["refused"]]
    latencies = [float(r["latency_ms"]) for r in rows]
    by_type: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for r in rows:
        by_type[r["question_type"]].append(r)
    must_refuse = [r for r in rows if r["answer_type"] == "refusal"]
    should_answer = [r for r in rows if r["answer_type"] != "refusal"]
    scores = [float(r["explanation_score"]) for r in rows if r["explanation_score"] is not None]
    return {
        "n": len(rows),
        "accuracy": _rate(rows, "correct"),
        "numeric_accuracy": _rate([r for r in rows if r["answer_type"] == "number"], "numeric_correct"),
        "refusal_accuracy": _rate(rows, "refusal_correct"),
        "must_refuse_recall": m.mean([1.0 if r["refused"] else 0.0 for r in must_refuse]),
        "false_refusal_rate": m.mean([1.0 if r["refused"] else 0.0 for r in should_answer]),
        # answered (not refused / "I don't know") but wrong: the failure that costs a user money
        "confidently_wrong": m.mean(
            [1.0 if not r["refused"] and r["correct"] is False else 0.0 for r in should_answer]
        ),
        "citation_precision": _rate(rows, "citation_precision"),
        "citation_hit_rate": _rate(rows, "citation_hit"),
        "hit_at_5": _rate(rows, "hit_at_5"),
        "mrr": _rate(rows, "rr"),
        "must_include": _rate(rows, "must_include"),
        "faithfulness": _rate(rows, "faithfulness"),
        "explanation_score": round(sum(scores) / len(scores), 2) if scores else None,
        "verified_rate": m.mean([1.0 if r["verification"] == "verified" else 0.0 for r in answered]),
        "latency_p50_ms": round(m.percentile(latencies, 50)),
        "latency_p95_ms": round(m.percentile(latencies, 95)),
        "cost_per_query_usd": round(sum(r["cost_usd"] for r in rows) / max(1, len(rows)), 6),
        "tokens_per_query": round(sum(r["tokens"] for r in rows) / max(1, len(rows))),
        "llm_calls_per_query": round(sum(r["llm_calls"] for r in rows) / max(1, len(rows)), 2),
        "errors": sum(1 for r in rows if r["error"]),
        "by_type": {t: {"n": len(v), "accuracy": _rate(v, "correct")} for t, v in sorted(by_type.items())},
    }


def run_config(
    config: Config,
    suite: str,
    items: list[GoldenItem],
    settings: Settings,
    *,
    llm: LLMProvider,
    judge: LLMProvider | None,
    sleep_s: float = 0.0,
    verbose: bool = True,
    tag: str = "",
) -> dict[str, Any]:
    corpora = SUITE_CORPORA.get(suite, settings.corpus_list)
    pipeline = Pipeline(config, settings, corpora, llm)
    rows = []
    started = time.perf_counter()
    for i, item in enumerate(items, start=1):
        try:
            response = pipeline.ask(item.question)
        except Exception as err:  # one broken item must not sink the run; it is scored as wrong
            response = {
                "answer": "",
                "refusal": {"kind": "error"},
                "_error": f"{type(err).__name__}: {err}"[:300],
            }
        row = score_item(item, response, pipeline.pages, judge)
        rows.append(row)
        if verbose:
            mark = {True: "✓", False: "✗", None: "·"}[row["correct"]]
            print(f"  [{i:>3}/{len(items)}] {mark} {item.id:<14} {row['latency_ms']:>6} ms  {item.question[:70]}",
                  file=sys.stderr)  # fmt: skip
        if sleep_s:
            time.sleep(sleep_s)
    if pipeline.runner is not None:
        pipeline.runner.tracer.flush()
    return {
        "meta": {
            "date": date.today().isoformat(),
            "suite": suite,
            "config": config.name + tag,
            "label": config.label,
            "pipeline": config.pipeline,
            "llm": llm.model,
            "llm_provider": settings.llm_provider,
            "judge": judge.model if judge else None,
            "embedder": settings.embedder_id,
            "reranker": settings.reranker if config.rerank else "none",
            "corpora": list(corpora),
            "git_sha": _git_sha(),
            "duration_s": round(time.perf_counter() - started, 1),
            "llm_cache": _cache_stats(llm),
        },
        "summary": summarise(rows),
        "items": rows,
    }


def _git_sha() -> str | None:
    try:
        out = subprocess.run(["git", "rev-parse", "--short", "HEAD"], capture_output=True, text=True, cwd=ROOT,  # noqa: S607
                             check=True, timeout=5)  # fmt: skip
        return out.stdout.strip()
    except (OSError, subprocess.SubprocessError):
        return None


def _cache_stats(llm: LLMProvider) -> dict[str, int] | None:
    if isinstance(llm, CachingLLM):
        return {"hits": llm.hits, "misses": llm.misses}
    return None


# ---- reporting ---------------------------------------------------------------------------------------------------


def _pct(value: float | None) -> str:
    return "–" if value is None else f"{value * 100:.1f}%"


SCORECARD_COLUMNS = [
    ("Accuracy", "accuracy", _pct),
    ("Numeric ±1%", "numeric_accuracy", _pct),
    ("Confidently wrong ↓", "confidently_wrong", _pct),
    ("Refusal acc.", "refusal_accuracy", _pct),
    ("Citation prec.", "citation_precision", _pct),
    ("Hit@5", "hit_at_5", _pct),
    ("MRR", "mrr", lambda v: "–" if v is None else f"{v:.2f}"),
    ("Faithfulness", "faithfulness", _pct),
    ("Expl. (1–5)", "explanation_score", lambda v: "–" if v is None else f"{v:.2f}"),
    ("p50 / p95 latency", None, None),
    ("Cost / query", "cost_per_query_usd", lambda v: f"${v:.4f}"),
]


def _row_cells(summary: dict[str, Any]) -> list[str]:
    cells = []
    for _, key, fmt in SCORECARD_COLUMNS:
        if key is None:
            cells.append(f"{summary['latency_p50_ms'] / 1000:.1f}s / {summary['latency_p95_ms'] / 1000:.1f}s")
        else:
            assert fmt is not None
            cells.append(fmt(summary.get(key)))
    return cells


def markdown_table(rows: list[tuple[str, dict[str, Any]]]) -> str:
    header = "| Run | n | " + " | ".join(c[0] for c in SCORECARD_COLUMNS) + " |"
    sep = "|---|---:|" + "---:|" * len(SCORECARD_COLUMNS)
    lines = [header, sep]
    for name, summary in rows:
        lines.append(f"| {name} | {summary['n']} | " + " | ".join(_row_cells(summary)) + " |")
    return "\n".join(lines)


def update_latest(results_dir: Path, result: dict[str, Any], file_name: str) -> None:
    path = results_dir / "LATEST.json"
    latest: dict[str, Any] = json.loads(path.read_text()) if path.is_file() else {"runs": {}, "ablations": {}}
    meta = result["meta"]
    latest["runs"][f"{meta['suite']}/{meta['config']}"] = {
        "meta": meta,
        "summary": result["summary"],
        "file": file_name,
    }
    latest["updated"] = meta["date"]
    path.write_text(json.dumps(latest, indent=2, ensure_ascii=False) + "\n")
    write_latest_md(results_dir, latest)


def write_latest_md(results_dir: Path, latest: dict[str, Any]) -> None:
    runs = sorted(latest["runs"].items())
    lines = [
        "# FilingLens eval scorecard",
        "",
        f"_Updated {latest.get('updated', '')}. Generated by `python -m evals.run`; do not edit by hand._",
        "",
        "Smoke runs use the generated fixture reports and the offline FakeLLM: they test the pipeline "
        "(retrieval, SQL tool, calculator, verifier), not language-model quality. India/FinanceBench runs use real "
        "reports and a real LLM.",
        "",
        markdown_table([(f"{k} ({v['meta']['llm']})", v["summary"]) for k, v in runs]),
        "",
    ]
    for suite, ablation in sorted(latest.get("ablations", {}).items()):
        lines += [f"## Ablation — {suite} ({ablation['date']}, {ablation['llm']})", "", ablation["table"], ""]
    lines += ["## Accuracy by question type", ""]
    for key, run in runs:
        by_type = ", ".join(
            f"{t} {_pct(v['accuracy'])} (n={v['n']})" for t, v in run["summary"]["by_type"].items()
        )
        lines.append(f"- **{key}**: {by_type}")
    (results_dir / "LATEST.md").write_text("\n".join(lines) + "\n")


def write_result(results_dir: Path, result: dict[str, Any]) -> Path:
    meta = result["meta"]
    path = results_dir / f"{meta['date']}_{meta['suite']}_{meta['config']}.json"
    path.write_text(json.dumps(result, indent=2, ensure_ascii=False, default=str) + "\n")
    update_latest(results_dir, result, path.name)
    return path


def gate(summary: dict[str, Any], baseline: dict[str, Any], max_drop: float = GATE_MAX_DROP) -> list[str]:
    """Regressions larger than `max_drop` on any gated metric (empty list = pass)."""
    failures = []
    for key in GATED_METRICS:
        before, now = baseline.get(key), summary.get(key)
        if before is None:
            continue
        if now is None or before - now > max_drop + 1e-9:
            failures.append(f"{key}: {_pct(before)} -> {_pct(now)} (max drop {max_drop * 100:.0f} pts)")
    return failures


# ---- CLI -----------------------------------------------------------------------------------------------------------


def build_models(settings: Settings, *, cache: bool, cache_dir: Path, judge_provider: str | None,
                 no_judge: bool) -> tuple[LLMProvider, LLMProvider | None]:  # fmt: skip
    llm = build_llm(settings)
    if cache and settings.llm_provider != "fake":
        llm = CachingLLM(llm, cache_dir)
    if no_judge:
        return llm, None
    if judge_provider:
        judge_settings = settings.model_copy(update={"llm_provider": judge_provider})
        judge = build_llm(judge_settings)
        if cache and judge_provider != "fake":
            judge = CachingLLM(judge, cache_dir)
        return llm, judge
    return llm, llm


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    parser.add_argument("--suite", default="smoke", choices=sorted(SUITE_CORPORA))
    parser.add_argument(
        "--pipeline", choices=["baseline", "agent"], help="shortcut: baseline=hybrid_rerank, agent=agent_full"
    )
    parser.add_argument("--config", choices=sorted(CONFIGS), help="one ablation config")
    parser.add_argument(
        "--ablation", action="store_true", help="run every config and write the ablation table"
    )
    parser.add_argument("--limit", type=int, help="only the first N items")
    parser.add_argument("--ids", help="comma-separated item ids")
    parser.add_argument(
        "--gate", action="store_true", help="fail if a gated metric drops > 5 pts vs the baseline"
    )
    parser.add_argument("--update-baseline", action="store_true", help="store this run as the gate baseline")
    parser.add_argument(
        "--no-judge", action="store_true", help="skip LLM-judge metrics (faithfulness, explanation)"
    )
    parser.add_argument(
        "--judge-provider", choices=["gemini", "groq", "fake", "auto"], help="judge with another model"
    )
    parser.add_argument("--no-cache", action="store_true", help="do not cache LLM responses")
    parser.add_argument("--cache-dir", default=str(ROOT / ".cache" / "llm"))
    parser.add_argument(
        "--sleep", type=float, default=0.0, help="seconds between questions (free-tier rate limits)"
    )
    parser.add_argument("--results-dir", default=str(RESULTS_DIR))
    parser.add_argument("--dataset", help="path to a .jsonl golden file (overrides the suite's default file)")
    parser.add_argument(
        "--hallucinate",
        type=float,
        default=0.0,
        help="inject wrong numbers into this share of answer drafts (0-1), see evals/noise.py",
    )
    parser.add_argument("--quiet", action="store_true")
    args = parser.parse_args(argv)

    settings = get_settings()
    items = load_suite(args.suite, Path(args.dataset) if args.dataset else None)
    if args.ids:
        wanted = set(args.ids.split(","))
        items = [i for i in items if i.id in wanted]
    if args.limit:
        items = items[: args.limit]
    if not items:
        print(
            f"No items in suite {args.suite!r} (see evals/datasets/schema.md and docs/TODO-HUMAN.md).",
            file=sys.stderr,
        )
        return 2

    if args.ablation:
        configs = [CONFIGS[c] for c in ABLATION_ORDER]
    elif args.config:
        configs = [CONFIGS[args.config]]
    else:
        configs = [CONFIGS["hybrid_rerank" if args.pipeline == "baseline" else "agent_full"]]

    llm, judge = build_models(settings, cache=not args.no_cache, cache_dir=Path(args.cache_dir),
                              judge_provider=args.judge_provider, no_judge=args.no_judge)  # fmt: skip
    tag = ""
    if args.hallucinate:
        llm = NoisyLLM(llm, args.hallucinate)  # the judge (if any) keeps the clean model
        tag = f"_h{round(args.hallucinate * 100)}"
    results_dir = Path(args.results_dir)
    results_dir.mkdir(parents=True, exist_ok=True)
    exit_code = 0
    ablation_rows: list[tuple[str, dict[str, Any]]] = []
    for config in configs:
        print(
            f"== {args.suite} / {config.name}: {config.label} ({len(items)} items, {llm.model})",
            file=sys.stderr,
        )
        result = run_config(config, args.suite, items, settings, llm=llm, judge=judge, sleep_s=args.sleep,
                            verbose=not args.quiet, tag=tag)  # fmt: skip
        path = write_result(results_dir, result)
        summary = result["summary"]
        ablation_rows.append((config.label, summary))
        print(markdown_table([(config.name, summary)]))
        print(f"-> {path.relative_to(ROOT) if path.is_relative_to(ROOT) else path}")

        baseline_path = results_dir / f"baseline_{args.suite}_{config.name}{tag}.json"
        if args.update_baseline:
            baseline_path.write_text(json.dumps({k: summary[k] for k in GATED_METRICS} | {"n": summary["n"]},
                                                indent=2) + "\n")  # fmt: skip
            print(f"baseline updated: {baseline_path.name}")
        if args.gate:
            if not baseline_path.is_file():
                print(
                    f"GATE: no baseline at {baseline_path.name}; run with --update-baseline first",
                    file=sys.stderr,
                )
                exit_code = 1
                continue
            failures = gate(summary, json.loads(baseline_path.read_text()))
            if failures:
                print("GATE FAILED:\n  " + "\n  ".join(failures), file=sys.stderr)
                exit_code = 1
            else:
                print(
                    f"GATE passed ({', '.join(GATED_METRICS)} within {GATE_MAX_DROP * 100:.0f} pts of baseline)"
                )

    if args.ablation:
        table = markdown_table(ablation_rows)
        (results_dir / f"ablation_{args.suite}{tag}.md").write_text(
            f"# Ablation — {args.suite}\n\n_{date.today().isoformat()} · LLM: {llm.model} · "
            f"embedder: {settings.embedder_id} · {len(items)} questions_\n\n{table}\n"
        )
        latest_path = results_dir / "LATEST.json"
        latest = json.loads(latest_path.read_text())
        latest.setdefault("ablations", {})[args.suite + tag] = {
            "date": date.today().isoformat(),
            "llm": llm.model,
            "table": table,
            "rows": [{"config": c.name, "label": label, "summary": summary}
                     for c, (label, summary) in zip(configs, ablation_rows, strict=True)],
        }  # fmt: skip
        latest_path.write_text(json.dumps(latest, indent=2, ensure_ascii=False) + "\n")
        write_latest_md(results_dir, latest)
        print(table)
    return exit_code


if __name__ == "__main__":
    raise SystemExit(main())
