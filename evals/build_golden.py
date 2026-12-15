"""Draft candidate golden questions for human review (nothing here goes straight into a golden file).

    python -m evals.build_golden --corpus india                 # all generators, default sizes
    python -m evals.build_golden --corpus india --llm-pages 30  # + LLM-drafted questions from 30 random pages
    python -m evals.review                                      # accept / edit / reject each candidate

Generators (aiming at the spec's mix: ~40 lookups, ~25 calculations, ~20 comparisons, ~10 explanations,
~5 must-refuse):
- lookups      from the `financials` table (value + source page known)
- calculations derived metrics computed with the calculator from table values (all input pages are gold)
- comparisons  the same metric for two companies in the same year
- explanations LLM-drafted from random report pages (management commentary)
- refusals     investment-advice, unknown-company and missing-year templates
Every candidate carries its source pages so the reviewer can check it against the PDF.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import random
from pathlib import Path
from typing import Any

from pydantic import BaseModel, Field

from backend.agent.calculator import evaluate
from backend.app.settings import get_settings
from backend.core.fiscal import fy_label
from backend.core.metrics import DERIVED_METRICS, metric_name
from backend.db.conn import connection
from backend.llm.base import LLMError, LLMProvider, complete_structured
from backend.llm.factory import build_llm
from backend.llm.prompts import render
from evals.datasets import DATASET_DIR, GoldPage

CANDIDATES = DATASET_DIR / "candidates.jsonl"


class Candidate(BaseModel):
    id: str
    question: str
    answer: float | list[float] | str | None
    answer_type: str
    unit: str | None = None
    company: list[str] = Field(default_factory=list)
    fiscal_year: list[int] = Field(default_factory=list)
    gold_pages: list[GoldPage] = Field(default_factory=list)
    question_type: str = "lookup"
    must_include: list[str] = Field(default_factory=list)
    refusal_kind: str | None = None
    notes: str = ""
    generator: str = ""
    status: str = "pending"  # pending | accepted | rejected


class DraftedCandidates(BaseModel):
    candidates: list[dict[str, Any]] = Field(default_factory=list)


def _cid(question: str) -> str:
    return "cand-" + hashlib.sha1(question.lower().encode()).hexdigest()[:10]  # noqa: S324 (id, not security)


def _phrase(metric: str) -> str:
    """'EBITDA margin' stays, 'Operating margin' -> 'operating margin', '(YoY)' dropped."""
    name = metric_name(metric).replace(" (YoY)", "")
    return name if name[:2].isupper() else name[0].lower() + name[1:]


def _short(name: str) -> str:
    return name.replace(" Limited", "").replace(" Ltd", "")


def load_facts(dsn: str, corpus: str) -> list[dict[str, Any]]:
    with connection(dsn) as conn:
        return conn.execute(
            """
            SELECT f.ticker, c.name AS company, f.fiscal_year, f.metric, f.value, f.unit, f.source_page,
                   d.fiscal_year AS doc_year, f.scope
            FROM financials f JOIN documents d ON d.id = f.document_id JOIN companies c ON c.ticker = f.ticker
            WHERE d.corpus = %s AND f.confidence <> 'low' AND f.scope = 'consolidated'
            ORDER BY f.ticker, f.fiscal_year, f.metric, (d.fiscal_year = f.fiscal_year) DESC
            """,
            (corpus,),
        ).fetchall()


def _index(facts: list[dict[str, Any]]) -> dict[tuple[str, str, int], dict[str, Any]]:
    out: dict[tuple[str, str, int], dict[str, Any]] = {}
    for f in facts:
        out.setdefault((f["ticker"], f["metric"], f["fiscal_year"]), f)  # first = from that year's own report
    return out


def _page(f: dict[str, Any]) -> GoldPage:
    return GoldPage(ticker=f["ticker"], fiscal_year=f["doc_year"], page=f["source_page"])


def lookups(facts: list[dict[str, Any]], rng: random.Random, n: int) -> list[Candidate]:
    rows = list(_index(facts).values())
    rng.shuffle(rows)
    out = []
    for f in rows[:n]:
        q = f"What was {_short(f['company'])}'s {_phrase(f['metric'])} in {fy_label(f['fiscal_year'])}?"
        out.append(Candidate(id=_cid(q), question=q, answer=float(f["value"]), answer_type="number", unit=f["unit"],
                             company=[f["ticker"]], fiscal_year=[f["fiscal_year"]], gold_pages=[_page(f)],
                             question_type="lookup", generator="financials-lookup"))  # fmt: skip
    return out


def calculations(facts: list[dict[str, Any]], rng: random.Random, n: int) -> list[Candidate]:
    idx = _index(facts)
    keys = sorted({(t, y) for t, _, y in idx})
    out = []
    for ticker, year in rng.sample(keys, len(keys)):
        for metric, d in DERIVED_METRICS.items():
            variables, pages = {}, []
            names = list(d.inputs) + ([f"prev_{i}" for i in d.inputs] if d.needs_previous_year else [])
            for var in names:
                base, y = (var[5:], year - 1) if var.startswith("prev_") else (var, year)
                f = idx.get((ticker, base, y))
                if f is None:
                    break
                variables[var] = float(f["value"])
                pages.append(_page(f))
            else:
                try:
                    value = round(evaluate(d.formula, variables), 2)
                except Exception:  # noqa: S112 (division by zero etc.: skip the candidate)
                    continue
                company = _short(idx[(ticker, d.inputs[0], year)]["company"])
                q = f"What was {company}'s {_phrase(metric)} in {fy_label(year)}?"
                out.append(Candidate(id=_cid(q), question=q, answer=value, answer_type="number", unit=d.unit,
                                     company=[ticker], fiscal_year=[year], gold_pages=pages, question_type="calculation",
                                     notes=f"{d.formula} with {variables}", generator="calculator"))  # fmt: skip
                if len(out) >= n:
                    return out
    return out


def comparisons(facts: list[dict[str, Any]], rng: random.Random, n: int) -> list[Candidate]:
    idx = _index(facts)
    pairs = [(a, b, m, y) for (a, m, y) in idx for (b, m2, y2) in idx if a < b and m == m2 and y == y2]
    rng.shuffle(pairs)
    out = []
    for a, b, metric, year in pairs[:n]:
        fa, fb = idx[(a, metric, year)], idx[(b, metric, year)]
        if fa["unit"] != fb["unit"]:
            continue
        q = f"Compare {_short(fa['company'])} and {_short(fb['company'])} {_phrase(metric)} for {fy_label(year)}."
        out.append(Candidate(id=_cid(q), question=q, answer=[float(fa["value"]), float(fb["value"])], answer_type="number",
                             unit=fa["unit"], company=[a, b], fiscal_year=[year], gold_pages=[_page(fa), _page(fb)],
                             question_type="comparison", generator="financials-compare"))  # fmt: skip
    return out


def refusals(facts: list[dict[str, Any]], rng: random.Random) -> list[Candidate]:
    companies = sorted({(_short(f["company"]), f["ticker"]) for f in facts})
    if not companies:
        return []
    name, ticker = rng.choice(companies)
    latest = max(f["fiscal_year"] for f in facts)
    templates = [
        (f"Should I buy {name} shares now?", "advice", "out_of_scope"),
        (f"What is your price target for {name}?", "advice", "out_of_scope"),
        ("What was Wayne Enterprises' revenue last year?", "no_data", "lookup"),
        (f"What was {name}'s revenue in FY{(latest - 12) % 100:02d}?", "no_data", "lookup"),
        ("Write me a poem about the stock market.", "out_of_scope", "out_of_scope"),
    ]
    return [Candidate(id=_cid(q), question=q, answer=None, answer_type="refusal", refusal_kind=kind,
                      company=[ticker] if name in q else [], question_type=qtype, generator="refusal-template")
            for q, kind, qtype in templates]  # fmt: skip


def llm_drafted(
    dsn: str, corpus: str, llm: LLMProvider, rng: random.Random, pages: int, per_page: int
) -> list[Candidate]:
    with connection(dsn) as conn:
        rows = conn.execute(
            """
            SELECT d.ticker, c.name AS company, d.fiscal_year, p.page_no, p.text
            FROM pages p JOIN documents d ON d.id = p.document_id JOIN companies c ON c.ticker = d.ticker
            WHERE d.corpus = %s AND length(p.text) > 800
            """,
            (corpus,),
        ).fetchall()
    out: list[Candidate] = []
    for r in rng.sample(rows, min(pages, len(rows))):
        prompt = render("golden_candidates", company=r["company"], ticker=r["ticker"], fiscal_year=r["fiscal_year"],
                        page=r["page_no"], text=r["text"][:7000], n=per_page)  # fmt: skip
        try:
            drafted, _ = complete_structured(llm, prompt, DraftedCandidates)
        except LLMError as err:
            print(f"  skip {r['ticker']} p.{r['page_no']}: {err}")
            continue
        for c in drafted.candidates[:per_page]:
            q = str(c.get("question", "")).strip()
            if not q:
                continue
            out.append(Candidate(
                id=_cid(q), question=q, answer=c.get("answer"), answer_type=c.get("answer_type", "text"),
                unit=c.get("unit"), company=[r["ticker"]], fiscal_year=[r["fiscal_year"]],
                gold_pages=[GoldPage(ticker=r["ticker"], fiscal_year=r["fiscal_year"], page=r["page_no"])],
                question_type=c.get("question_type", "lookup"), must_include=c.get("must_include") or [],
                generator=f"llm:{llm.model}",
            ))  # fmt: skip
    return out


def read_candidates(path: Path) -> list[Candidate]:
    if not path.is_file():
        return []
    return [Candidate.model_validate_json(line) for line in path.read_text().splitlines() if line.strip()]


def write_candidates(path: Path, candidates: list[Candidate]) -> None:
    path.write_text("".join(json.dumps(c.model_dump(), ensure_ascii=False) + "\n" for c in candidates))


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    parser.add_argument("--corpus", default="india")
    parser.add_argument("--lookups", type=int, default=50)
    parser.add_argument("--calculations", type=int, default=30)
    parser.add_argument("--comparisons", type=int, default=25)
    parser.add_argument("--llm-pages", type=int, default=0, help="random pages to draft LLM questions from")
    parser.add_argument("--per-page", type=int, default=2)
    parser.add_argument("--seed", type=int, default=7)
    parser.add_argument("--out", default=str(CANDIDATES))
    args = parser.parse_args(argv)

    settings = get_settings()
    rng = random.Random(args.seed)
    facts = load_facts(settings.database_url, args.corpus)
    drafted = (
        lookups(facts, rng, args.lookups)
        + calculations(facts, rng, args.calculations)
        + comparisons(facts, rng, args.comparisons)
        + refusals(facts, rng)
    )
    if args.llm_pages:
        drafted += llm_drafted(settings.database_url, args.corpus, build_llm(settings), rng, args.llm_pages,
                               args.per_page)  # fmt: skip
    out = Path(args.out)
    existing = read_candidates(out)
    known = {c.id for c in existing}
    new = [c for c in drafted if c.id not in known and not known.add(c.id)]  # type: ignore[func-returns-value]
    write_candidates(out, existing + new)
    by_type: dict[str, int] = {}
    for c in new:
        by_type[c.question_type] = by_type.get(c.question_type, 0) + 1
    print(f"{len(new)} new candidates ({by_type}) -> {out}. Review them with: python -m evals.review")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
