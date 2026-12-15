"""Human review of candidate questions: only what a person accepts goes into the golden set.

    python -m evals.review                       # evals/datasets/candidates.jsonl -> india_golden.jsonl
    python -m evals.review --show-page           # also print the cited page text from the database

For each pending candidate: [a]ccept, [e]dit (change any field, Enter keeps it), [r]eject, [s]kip, [q]uit.
Progress is saved after every decision, so a review can be spread over several sittings.
Check every answer against the PDF page before accepting: the generators can be wrong (that is the point).
"""

from __future__ import annotations

import argparse
import json
import re
from collections.abc import Callable
from pathlib import Path

from evals.build_golden import CANDIDATES, Candidate, read_candidates, write_candidates
from evals.datasets import DATASET_DIR, GoldenItem, GoldPage, load_suite, write_items

InputFn = Callable[[str], str]


def _next_id(golden: list[GoldenItem], prefix: str) -> str:
    numbers = [int(m.group(1)) for g in golden if (m := re.fullmatch(rf"{prefix}-(\d+)", g.id))]
    return f"{prefix}-{(max(numbers) + 1) if numbers else 1:03d}"


def _parse_answer(raw: str, answer_type: str) -> float | list[float] | str | None:
    raw = raw.strip()
    if answer_type == "refusal" or raw.lower() in ("", "none", "null"):
        return None
    if answer_type == "number":
        parts = [p.strip().replace(",", "") for p in raw.strip("[]").split(";" if ";" in raw else ",")]
        try:
            values = [float(p) for p in parts if p]
        except ValueError:
            return raw
        return values[0] if len(values) == 1 else values
    return raw


def edit(c: Candidate, ask: InputFn) -> Candidate:
    """Prompt for each field; an empty reply keeps the current value."""

    def field(label: str, current: object) -> str:
        return ask(f"  {label} [{current}]: ").strip()

    if q := field("question", c.question):
        c.question = q
    if t := field("answer_type (number|text|refusal)", c.answer_type):
        c.answer_type = t
    answer_now = "; ".join(str(a) for a in c.answer) if isinstance(c.answer, list) else c.answer
    if a := field("answer (numbers: 'a; b' for lists)", answer_now):
        c.answer = _parse_answer(a, c.answer_type)
    if u := field("unit", c.unit):
        c.unit = None if u.lower() == "none" else u
    if qt := field("question_type", c.question_type):
        c.question_type = qt
    pages_now = ", ".join(f"{p.ticker}:{p.fiscal_year}:{p.page}" for p in c.gold_pages)
    if gp := field("gold pages (TICKER:YEAR:PAGE, ...)", pages_now):
        c.gold_pages = [GoldPage(ticker=t, fiscal_year=int(y), page=int(p))
                        for t, y, p in (x.strip().split(":") for x in gp.split(",") if x.strip())]  # fmt: skip
    if mi := field("must_include (a; b)", "; ".join(c.must_include)):
        c.must_include = [x.strip() for x in mi.split(";") if x.strip()]
    if n := field("notes", c.notes):
        c.notes = n
    return c


def to_golden(c: Candidate, item_id: str) -> GoldenItem:
    return GoldenItem.model_validate(
        {**c.model_dump(exclude={"id", "generator", "status"}), "id": item_id,
         "notes": (c.notes + f" [reviewed; from {c.generator}]").strip()}
    )  # fmt: skip


def show(c: Candidate, page_text: str | None) -> None:
    answer = c.answer if not isinstance(c.answer, list) else "; ".join(str(a) for a in c.answer)
    print("\n" + "─" * 100)
    print(f"{c.id}  ({c.generator}, {c.question_type}/{c.answer_type})")
    print(f"Q: {c.question}")
    print(f"A: {answer} {c.unit or ''}".rstrip())
    if c.must_include:
        print(f"must include: {c.must_include}")
    print("pages: " + ", ".join(f"{p.ticker} FY{p.fiscal_year % 100} p.{p.page}" for p in c.gold_pages))
    if c.notes:
        print(f"notes: {c.notes}")
    if page_text:
        print("··· page text ···\n" + page_text[:2500])


def review(
    candidates_path: Path,
    golden_path: Path,
    *,
    ask: InputFn = input,
    page_text: Callable[[Candidate], str | None] | None = None,
    prefix: str = "india",
) -> dict[str, int]:
    candidates = read_candidates(candidates_path)
    golden = load_suite("india", golden_path)
    counts = {"accepted": 0, "rejected": 0, "skipped": 0}
    for c in candidates:
        if c.status != "pending":
            continue
        show(c, page_text(c) if page_text else None)
        while True:
            choice = ask("[a]ccept [e]dit [r]eject [s]kip [q]uit > ").strip().lower()[:1]
            if choice in ("a", "e", "r", "s", "q"):
                break
        if choice == "q":
            break
        if choice == "s":
            counts["skipped"] += 1
            continue
        if choice == "e":
            c = edit(c, ask)
            choice = "a" if ask("  accept edited item? [Y/n] ").strip().lower() != "n" else "r"
        if choice == "a":
            golden.append(to_golden(c, _next_id(golden, prefix)))
            c.status = "accepted"
            counts["accepted"] += 1
        else:
            c.status = "rejected"
            counts["rejected"] += 1
        write_items(golden, golden_path)  # save after every decision
        write_candidates(candidates_path, [x if x.id != c.id else c for x in candidates])
        candidates = read_candidates(candidates_path)
    return counts


def _page_loader() -> Callable[[Candidate], str | None]:
    from backend.app.settings import get_settings
    from backend.db.conn import connection

    dsn = get_settings().database_url

    def load(c: Candidate) -> str | None:
        if not c.gold_pages:
            return None
        p = c.gold_pages[0]
        with connection(dsn) as conn:
            row = conn.execute(
                "SELECT pg.text FROM pages pg JOIN documents d ON d.id = pg.document_id "
                "WHERE d.ticker = %s AND d.fiscal_year = %s AND pg.page_no = %s",
                (p.ticker, p.fiscal_year, p.page),
            ).fetchone()
        return row["text"] if row else None

    return load


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    parser.add_argument("--candidates", default=str(CANDIDATES))
    parser.add_argument("--golden", default=str(DATASET_DIR / "india_golden.jsonl"))
    parser.add_argument("--prefix", default="india")
    parser.add_argument("--show-page", action="store_true")
    args = parser.parse_args(argv)
    counts = review(Path(args.candidates), Path(args.golden), prefix=args.prefix,
                    page_text=_page_loader() if args.show_page else None)  # fmt: skip
    print(json.dumps(counts))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
