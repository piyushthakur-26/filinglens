"""Eval scoring, gate, hallucination injection, LLM cache, FinanceBench conversion, review CLI, judge agreement."""

import json

from backend.llm.base import LLMResponse, LLMUsage, RenderedPrompt
from backend.llm.cache import CachingLLM
from evals import metrics as m
from evals.datasets import GoldenItem, GoldPage
from evals.financebench import convert, parse_numeric_answer
from evals.judge_agreement import cohen_kappa, weighted_kappa
from evals.noise import NoisyLLM, corrupt_text
from evals.run import gate, summarise

ITEM = GoldenItem(id="t1", question="What was ACME's FY25 revenue?", answer=12450, answer_type="number",
                  unit="INR crore", gold_pages=[GoldPage(ticker="ACME", fiscal_year=2025, page=3)])  # fmt: skip


def resp(answer, claims=(), citations=(), retrieved=(), refusal=None, insufficient=False):
    return {"answer": answer, "claims": list(claims), "citations": list(citations), "retrieved": list(retrieved),
            "refusal": refusal, "insufficient": insufficient}  # fmt: skip


def test_numeric_accuracy_handles_units_and_tolerance():
    assert m.numeric_correct(ITEM, resp("Revenue was ₹12,450 crore [1]."))
    assert m.numeric_correct(ITEM, resp("Revenue was 12,500 crore."))  # within 1%
    assert not m.numeric_correct(ITEM, resp("Revenue was 12,700 crore."))
    assert m.numeric_correct(ITEM, resp("Revenue was ₹1,24,500 million."))  # 124,500 mn = 12,450 cr
    assert not m.numeric_correct(ITEM, resp("Revenue was 12,450 crore", refusal={"kind": "advice"}))
    trend = GoldenItem(id="t2", question="q", answer=[17.01, 19.0, 20.0], answer_type="number", unit="%")
    assert m.numeric_correct(trend, resp("17.01%, 19.00% and 20.00% [1][2][3]"))
    assert not m.numeric_correct(trend, resp("17.01% and 19.00%"))
    assert not m.numeric_correct(ITEM, resp("See [12450]"))  # citation markers are not numbers


def test_citation_and_retrieval_metrics():
    cites = [
        {"ticker": "ACME", "fiscal_year": 2025, "page": 3},
        {"ticker": "ACME", "fiscal_year": 2025, "page": 9},
    ]
    r = resp("x", citations=cites, retrieved=[{"ticker": "ACME", "fiscal_year": 2025, "page": 9}, *cites])
    assert m.citation_precision(ITEM, r) == 0.5 and m.citation_hit(ITEM, r)
    assert m.retrieval_ranks(ITEM, r) == (1.0, 0.5)  # page 9 first, page 3 second (deduplicated)
    assert m.retrieval_ranks(ITEM, resp("x")) == (0.0, 0.0)


def test_refusal_detection():
    assert m.is_refusal(resp("no", refusal={"kind": "no_data"}))
    assert m.is_refusal(resp("I couldn't find this", insufficient=True))
    assert not m.is_refusal(resp("partial", claims=[{"text": "x"}], insufficient=True))


def test_summary_confidently_wrong_and_gate():
    rows = [
        {"question_type": "lookup", "answer_type": "number", "correct": True, "numeric_correct": True, "refused": False},
        {"question_type": "lookup", "answer_type": "number", "correct": False, "numeric_correct": False, "refused": False},
        {"question_type": "lookup", "answer_type": "number", "correct": False, "numeric_correct": False, "refused": True},
        {"question_type": "out_of_scope", "answer_type": "refusal", "correct": True, "numeric_correct": None, "refused": True},
    ]  # fmt: skip
    for r in rows:
        r.update(refusal_correct=(r["answer_type"] == "refusal") == r["refused"], citation_precision=None,
                 citation_hit=None, hit_at_5=None, rr=None, must_include=None, faithfulness=None,
                 explanation_score=None, verification="verified", latency_ms=10, cost_usd=0.001, tokens=100,
                 llm_calls=2, error=None)  # fmt: skip
    s = summarise(rows)
    assert s["accuracy"] == 0.5 and s["numeric_accuracy"] == 0.3333
    assert s["confidently_wrong"] == 0.3333  # 1 of 3 answerable questions answered wrongly
    assert s["must_refuse_recall"] == 1.0 and s["false_refusal_rate"] == 0.3333
    assert gate(s, {"accuracy": 0.54}) == []  # 4-point drop is allowed
    assert gate(s, {"accuracy": 0.60})  # 10-point drop fails
    assert gate({"accuracy": None}, {"accuracy": 0.5})  # a metric that disappears fails


class Echo:
    name = "echo"
    model = "echo-1"

    def __init__(self, text):
        self.text, self.calls = text, 0

    def complete(self, prompt, *, json_schema=None):
        self.calls += 1
        return LLMResponse(self.text, LLMUsage(prompt.prompt_id, "echo", "echo-1", 10, 5, 1.0))


def test_caching_llm_replays_responses(tmp_path):
    inner = Echo('{"ok": true}')
    llm = CachingLLM(inner, tmp_path)
    p = RenderedPrompt("answer", 1, "sys", "user")
    assert llm.complete(p).text == llm.complete(p).text == '{"ok": true}'
    assert inner.calls == 1 and (llm.hits, llm.misses) == (1, 1)
    llm.complete(RenderedPrompt("answer", 2, "sys", "user"))  # a new prompt version is a cache miss
    assert inner.calls == 2


def test_noisy_llm_inflates_claimed_numbers_consistently():
    assert corrupt_text("Revenue was ₹12,450 crore [F1]", [12450.0]) == "Revenue was ₹13,446 crore [F1]"
    draft = {"narrative": "Margin was 20.00% [C1].", "claims": [{"text": "Margin was 20.00%", "value": 20.0}]}
    noisy = NoisyLLM(Echo(json.dumps(draft)), rate=1.0)
    out = json.loads(noisy.complete(RenderedPrompt("answer", 1, "s", "u", {"question": "q"})).text)
    assert out["claims"][0]["value"] == 21.6 and "21.60%" in out["narrative"]
    untouched = NoisyLLM(Echo(json.dumps(draft)), rate=1.0).complete(RenderedPrompt("plan", 1, "s", "u"))
    assert json.loads(untouched.text) == draft  # only answer-writing prompts are corrupted
    assert NoisyLLM(Echo("{}"), rate=0.0)._selected(RenderedPrompt("answer", 1, "s", "u")) is False


def test_financebench_conversion_shifts_pages_to_one_based():
    assert parse_numeric_answer("$1577.00") == (1577.0, None)
    assert parse_numeric_answer("24.6%") == (24.6, "%")
    assert parse_numeric_answer("$5.6 billion") == (5.6, "USD billion")
    assert parse_numeric_answer("Yes, the quick ratio is 1.57") is None
    q = {"financebench_id": "financebench_id_00757", "doc_name": "AMD_2022_10K", "question": "Q?", "answer": "16%",
         "question_type": "novel-generated", "evidence": [{"evidence_page_num": 11}]}  # fmt: skip
    (item,) = convert([q, {**q, "doc_name": "OTHER_2020_10K"}], {"AMD_2022_10K": ("AMD", 2022)})
    assert item.id == "fb-00757" and item.answer == 16.0 and item.unit == "%"
    assert item.gold_pages[0].page == 12 and item.question_type == "lookup"


def test_review_cli_accepts_edits_and_rejects(tmp_path):
    from evals.build_golden import Candidate, read_candidates, write_candidates
    from evals.review import review

    cands = tmp_path / "c.jsonl"
    golden = tmp_path / "g.jsonl"
    write_candidates(cands, [
        Candidate(id="c1", question="Q1?", answer=1.0, answer_type="number", unit="INR crore"),
        Candidate(id="c2", question="Q2?", answer=2.0, answer_type="number"),
        Candidate(id="c3", question="Q3?", answer=3.0, answer_type="number"),
        Candidate(id="c4", question="Q4?", answer=4.0, answer_type="number"),
    ])  # fmt: skip
    # c1 accept; c2 edit answer to 2.5 and accept; c3 reject; c4 quit (stays pending)
    replies = iter(["a", "e", "", "", "2.5", "", "", "ACME:2025:4", "", "", "y", "r", "q"])
    counts = review(cands, golden, ask=lambda _: next(replies))
    assert counts == {"accepted": 2, "rejected": 1, "skipped": 0}
    items = [json.loads(line) for line in golden.read_text().splitlines()]
    assert [i["id"] for i in items] == ["india-001", "india-002"]
    assert items[1]["answer"] == 2.5 and items[1]["gold_pages"] == [
        {"ticker": "ACME", "fiscal_year": 2025, "page": 4}
    ]
    assert [c.status for c in read_candidates(cands)] == ["accepted", "accepted", "rejected", "pending"]


def test_judge_agreement_statistics():
    assert weighted_kappa([1, 2, 3, 4, 5], [1, 2, 3, 4, 5]) == 1.0
    assert weighted_kappa([1, 2, 3, 4, 5], [2, 3, 4, 5, 4]) > 0.5
    assert cohen_kappa([1, 0, 1, 0], [1, 0, 1, 0]) == 1.0
    assert cohen_kappa([1, 1, 0, 0], [0, 0, 1, 1]) == -1.0
