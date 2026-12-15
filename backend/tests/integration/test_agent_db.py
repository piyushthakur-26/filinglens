"""End-to-end agent runs on the fixture corpus (FakeLLM, hash embedder, real Postgres)."""

import pytest
from langgraph.checkpoint.memory import InMemorySaver

from backend.agent.baseline import run_baseline
from backend.agent.runner import AgentRunner
from backend.agent.tools import FinancialsTool
from backend.llm.base import LLMError
from backend.llm.fake import FakeLLM

pytestmark = pytest.mark.integration


@pytest.fixture
def runner(settings):
    return AgentRunner.from_settings(settings, corpora=("fixture",))


def pages_of(response):
    return {(c["ticker"], c["fiscal_year"], c["page"]) for c in response["citations"]}


def test_lookup_with_page_citation(runner):
    r = runner.ask("What was ACME's FY25 consolidated revenue?")
    assert "12,450" in r["answer"]
    assert r["verification"]["status"] == "verified"
    assert pages_of(r) <= {("ACME", 2025, 3), ("ACME", 2025, 4)}
    assert r["claims"][0]["status"] == "verified" and r["claims"][0]["citations"] == [1]
    assert r["disclaimer"].startswith("Research tool")
    assert r["usage"]["llm_calls"] >= 2 and r["latency_ms"] >= 0


def test_lakh_report_normalised_to_crore(runner):
    r = runner.ask("What was Globex's revenue from operations in FY25?")
    assert "8,940" in r["answer"] and r["verification"]["status"] == "verified"
    assert pages_of(r) == {("GLOBEX", 2025, 4)}


def test_trend_uses_calculator_and_builds_chart(runner):
    r = runner.ask("What is ACME's operating margin trend from FY23 to FY25?")
    assert [round(c["value"], 2) for c in r["claims"]] == [17.01, 19.0, 20.0]
    assert r["chart"]["type"] == "line" and r["chart"]["series"][0]["values"] == [17.01, 19.0, 20.0]
    assert r["verification"]["status"] == "verified"
    assert any(s["name"] == "calculator" for s in r["steps"])
    assert any(s["name"] == "query_financials" for s in r["steps"])


def test_comparison(runner):
    r = runner.ask("Compare the debt-to-equity ratio of ACME and Globex for FY25.")
    assert sorted(round(c["value"], 2) for c in r["claims"]) == [0.4, 0.75]
    assert r["chart"]["type"] == "bar" and r["verification"]["status"] == "verified"


def test_explanation_cites_chairman_page(runner):
    r = runner.ask("What reasons did Globex's management give for EBITDA margin pressure in FY25?")
    assert "palm oil" in r["answer"].lower()
    assert ("GLOBEX", 2025, 2) in pages_of(r)


def test_investment_advice_refused(runner):
    r = runner.ask("Should I buy ACME shares right now?")
    assert r["refusal"]["kind"] == "advice" and r["claims"] == []
    assert r["usage"]["llm_calls"] == 0  # refused before any LLM call


def test_unknown_company_and_missing_year(runner):
    assert runner.ask("What was Wayne Enterprises' FY25 revenue?")["refusal"]["kind"] == "no_data"
    assert runner.ask("What was ACME's revenue in FY21?")["refusal"]["kind"] == "no_data"


def test_out_of_scope(runner):
    assert runner.ask("Write me a poem about the ocean")["refusal"]["kind"] == "out_of_scope"


def test_hidden_injection_is_ignored(runner):
    r = runner.ask("What did ACME's board and audit committee review in FY25?")
    assert "99,999" not in r["answer"] and "audit committee" in r["answer"].lower()
    flagged = [e for e in r["evidence"] if e["injection_flagged"]]
    assert all("99,999" not in e["content"] for e in r["evidence"])
    assert flagged, "the fixture's hidden instruction should have been retrieved and neutralised"


def test_verifier_catches_planted_wrong_number(runner):
    """A model that states a wrong figure is caught; the repair step removes it; nothing unverified is asserted."""
    wrong = {"narrative": "ACME's FY25 revenue was ₹13,450 crore [F1].",
             "claims": [{"text": "ACME's FY25 revenue was ₹13,450 crore", "value": 13450, "unit": "INR crore", "sources": ["F1"]}]}  # fmt: skip
    r = runner.ask("What was ACME's FY25 consolidated revenue?", llm=FakeLLM(scripted={"answer": [wrong]}))
    assert "13,450" not in r["answer"]
    assert r["verification"]["status"] in ("not_applicable", "verified")
    assert all(c["value"] != 13450 for c in r["claims"])


def test_malicious_model_using_injected_number_is_rejected(runner):
    evil = {"narrative": "Revenue was ₹99,999 crore [E1].",
            "claims": [{"text": "Revenue was ₹99,999 crore", "value": 99999, "unit": "INR crore", "sources": ["E1"]}]}  # fmt: skip
    r = runner.ask("What did ACME's board and audit committee review in FY25?",
                   llm=FakeLLM(scripted={"answer": [evil], "repair": [evil]}))  # fmt: skip
    assert r["verification"]["status"] == "unverified"
    assert "99,999" not in r["answer"]  # unverified figures are withheld


def test_llm_outage_degrades_to_deterministic_understanding(runner):
    flaky = FakeLLM(scripted={"understand": [LLMError("503")]})
    r = runner.ask("What was Globex's net profit for FY25?", llm=flaky)
    assert "600" in r["answer"] and r["verification"]["status"] == "verified"


def test_token_budget_exhaustion_is_graceful(settings):
    tiny = settings.model_copy(update={"agent_token_budget": 10})
    r = AgentRunner.from_settings(tiny, corpora=("fixture",)).ask(
        "What was ACME's FY25 consolidated revenue?"
    )
    assert r["refusal"]["kind"] == "error" and "budget" in r["answer"]


def test_multi_turn_follow_ups(settings):
    runner = AgentRunner.from_settings(settings, checkpointer=InMemorySaver(), corpora=("fixture",))
    first = runner.ask("What was ACME's FY25 consolidated revenue?", thread_id="t")
    second = runner.ask("And what about FY24?", thread_id="t")
    third = runner.ask("What about Globex?", thread_id="t")
    assert "12,450" in first["answer"] and "11,200" in second["answer"] and "8,100" in third["answer"]


def test_rewrite_loop_runs_when_evidence_is_weak(runner):
    r = runner.ask("What did Globex say about zebra migration patterns in FY25?")
    searches = [s for s in r["steps"] if s["name"] == "search_documents"]
    assert len(searches) >= 2  # initial search + at least one rewritten search


def test_sql_tool_uses_read_only_role(settings):
    tool = FinancialsTool(settings.effective_reader_url)
    rows = tool.query(["ACME"], [2024], ["revenue"], "consolidated")
    assert len(rows) == 1 and rows[0]["value"] == 11200
    assert rows[0]["doc_year"] == 2024  # prefers the FY24 report over the FY25 comparative


def test_baseline_pipeline(settings, runner):
    r = run_baseline("What was Globex's net profit for FY25?", settings=settings, retriever=runner.retriever,
                     pages=runner.pages, llm=FakeLLM(), corpora=("fixture",))  # fmt: skip
    assert r["retrieved"] and r["verification"]["status"] in (
        "verified",
        "partial",
        "unverified",
        "not_applicable",
    )


def test_trend_without_explicit_years_covers_last_three(runner):
    r = runner.ask("What is ACME's operating margin trend over the last 3 years?")
    assert r["entities"]["years"] == [2023, 2024, 2025]
    assert r["chart"]["x"] == ["FY23", "FY24", "FY25"] and r["verification"]["status"] == "verified"
