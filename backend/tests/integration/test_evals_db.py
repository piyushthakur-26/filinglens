"""The eval runner end-to-end on the fixture corpus (what `make eval-smoke` and CI run)."""

import json

import pytest

from evals.build_golden import main as build_golden
from evals.build_golden import read_candidates
from evals.run import main as run_evals

pytestmark = pytest.mark.integration


def test_smoke_suite_scores_and_gates(test_db, tmp_path):
    assert run_evals(["--suite", "smoke", "--pipeline", "agent", "--results-dir", str(tmp_path), "--quiet",
                      "--update-baseline", "--gate"]) == 0  # fmt: skip
    (result_file,) = tmp_path.glob("20*_smoke_agent_full.json")
    summary = json.loads(result_file.read_text())["summary"]
    assert summary["n"] == 17 and summary["accuracy"] >= 0.9 and summary["confidently_wrong"] == 0.0
    assert summary["by_type"]["comparison"]["accuracy"] == 1.0
    latest = json.loads((tmp_path / "LATEST.json").read_text())
    assert "smoke/agent_full" in latest["runs"] and (tmp_path / "LATEST.md").read_text().startswith(
        "# FilingLens"
    )
    # a regression beyond 5 points fails the gate
    baseline = tmp_path / "baseline_smoke_agent_full.json"
    baseline.write_text(json.dumps({"accuracy": 1.2}))  # impossible baseline: the run must "regress"
    assert run_evals(["--suite", "smoke", "--pipeline", "agent", "--results-dir", str(tmp_path), "--quiet",
                      "--gate"]) == 1  # fmt: skip


def test_ablation_shows_verifier_catches_injected_hallucinations(test_db, tmp_path):
    args = [
        "--suite",
        "smoke",
        "--results-dir",
        str(tmp_path),
        "--quiet",
        "--no-judge",
        "--hallucinate",
        "0.4",
    ]
    for config in ("agent_sql", "agent_full"):
        assert run_evals([*args, "--config", config]) == 0
    no_verifier = json.loads(next(tmp_path.glob("*_agent_sql_h40.json")).read_text())["summary"]
    verifier = json.loads(next(tmp_path.glob("*_agent_full_h40.json")).read_text())["summary"]
    assert no_verifier["confidently_wrong"] > 0 and verifier["confidently_wrong"] == 0.0


def test_baseline_pipeline_runs(test_db, tmp_path):
    assert run_evals(["--suite", "smoke", "--config", "naive_rag", "--results-dir", str(tmp_path), "--quiet",
                      "--limit", "3"]) == 0  # fmt: skip


def test_build_golden_drafts_candidates_from_the_financials_table(test_db, tmp_path):
    out = tmp_path / "candidates.jsonl"
    assert build_golden(["--corpus", "fixture", "--out", str(out), "--lookups", "5", "--calculations", "4",
                         "--comparisons", "3"]) == 0  # fmt: skip
    cands = read_candidates(out)
    kinds = {c.question_type for c in cands}
    assert {"lookup", "calculation", "comparison"} <= kinds and all(c.status == "pending" for c in cands)
    calcs = {c.question: c.answer for c in cands if c.question_type == "calculation"}
    assert all(isinstance(v, float) for v in calcs.values())
    assert build_golden(["--corpus", "fixture", "--out", str(out), "--lookups", "5"]) == 0
    assert len(read_candidates(out)) >= len(cands)  # re-running appends only new questions
