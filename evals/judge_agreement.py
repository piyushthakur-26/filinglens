"""Judge calibration: sample answers for hand-grading, then measure how well the LLM judge agrees with a human.

    python -m evals.judge_agreement sample --run evals/results/<run>.json --n 20   # -> judge_grades.csv
    # fill the human_score (1-5) and human_faithful (1/0) columns by hand, reading the cited pages
    python -m evals.judge_agreement score --grades evals/results/judge_grades.csv  # -> judge_agreement.md

See evals/judge_calibration.md for the grading rubric and how to read the numbers.
"""

from __future__ import annotations

import argparse
import csv
import json
import random
from collections import Counter
from pathlib import Path

RESULTS = Path(__file__).resolve().parent / "results"
FIELDS = ["id", "question", "gold", "answer", "citations", "judge_score", "judge_faithfulness", "human_score",
          "human_faithful", "comment"]  # fmt: skip


def sample(run_path: Path, n: int, out: Path, seed: int = 11) -> int:
    run = json.loads(run_path.read_text())
    items = [
        i
        for i in run["items"]
        if not i["refused"] and (i["explanation_score"] or i["faithfulness"] is not None)
    ]
    rng = random.Random(seed)
    chosen = rng.sample(items, min(n, len(items)))
    with out.open("w", newline="") as fh:
        writer = csv.DictWriter(fh, fieldnames=FIELDS)
        writer.writeheader()
        for i in chosen:
            writer.writerow({"id": i["id"], "question": i["question"], "gold": i["gold"], "answer": i["answer"],
                             "citations": "; ".join(i["citations"]), "judge_score": i["explanation_score"] or "",
                             "judge_faithfulness": i["faithfulness"] if i["faithfulness"] is not None else "",
                             "human_score": "", "human_faithful": "", "comment": ""})  # fmt: skip
    return len(chosen)


def weighted_kappa(a: list[int], b: list[int], k: int = 5) -> float:
    """Quadratic-weighted Cohen's kappa for ordinal 1..k scores."""
    n = len(a)
    if n == 0:
        return float("nan")
    observed = Counter(zip(a, b, strict=True))
    pa, pb = Counter(a), Counter(b)
    num = den = 0.0
    for i in range(1, k + 1):
        for j in range(1, k + 1):
            w = (i - j) ** 2 / (k - 1) ** 2
            num += w * observed[(i, j)] / n
            den += w * (pa[i] / n) * (pb[j] / n)
    return 1.0 - num / den if den else 1.0


def cohen_kappa(a: list[int], b: list[int]) -> float:
    n = len(a)
    if n == 0:
        return float("nan")
    po = sum(1 for x, y in zip(a, b, strict=True) if x == y) / n
    pe = sum((a.count(c) / n) * (b.count(c) / n) for c in set(a) | set(b))
    return (po - pe) / (1 - pe) if pe < 1 else 1.0


def score(grades: Path) -> dict[str, float | int]:
    rows = list(csv.DictReader(grades.open()))
    scored = [
        (int(r["judge_score"]), int(r["human_score"])) for r in rows if r["judge_score"] and r["human_score"]
    ]
    faithful = [(1 if float(r["judge_faithfulness"]) >= 0.999 else 0, int(r["human_faithful"]))
                for r in rows if r["judge_faithfulness"] and r["human_faithful"]]  # fmt: skip
    out: dict[str, float | int] = {"n_scores": len(scored), "n_faithfulness": len(faithful)}
    if scored:
        j, h = [s[0] for s in scored], [s[1] for s in scored]
        out["score_exact"] = sum(1 for x, y in scored if x == y) / len(scored)
        out["score_within_1"] = sum(1 for x, y in scored if abs(x - y) <= 1) / len(scored)
        out["score_weighted_kappa"] = weighted_kappa(j, h)
        out["judge_mean"], out["human_mean"] = sum(j) / len(j), sum(h) / len(h)
    if faithful:
        j, h = [f[0] for f in faithful], [f[1] for f in faithful]
        out["faithfulness_agreement"] = sum(1 for x, y in faithful if x == y) / len(faithful)
        out["faithfulness_kappa"] = cohen_kappa(j, h)
    return out


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    sub = parser.add_subparsers(dest="cmd", required=True)
    s = sub.add_parser("sample")
    s.add_argument("--run", required=True)
    s.add_argument("--n", type=int, default=20)
    s.add_argument("--out", default=str(RESULTS / "judge_grades.csv"))
    g = sub.add_parser("score")
    g.add_argument("--grades", default=str(RESULTS / "judge_grades.csv"))
    g.add_argument("--out", default=str(RESULTS / "judge_agreement.md"))
    args = parser.parse_args(argv)
    if args.cmd == "sample":
        n = sample(Path(args.run), args.n, Path(args.out))
        print(f"{n} answers to grade -> {args.out}")
        return 0
    result = score(Path(args.grades))
    lines = ["# LLM-judge vs human agreement", "", "| Metric | Value |", "|---|---:|"]
    lines += [f"| {k} | {v:.2f} |" if isinstance(v, float) else f"| {k} | {v} |" for k, v in result.items()]
    Path(args.out).write_text("\n".join(lines) + "\n")
    print("\n".join(lines))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
