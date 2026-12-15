import pytest

from backend.agent.respond import CitationIndex, _doc_label
from backend.agent.runner import step_events
from backend.agent.state import Calculation, Evidence, Fact
from backend.agent.tools import FinancialsTool, ToolArgumentError


@pytest.mark.parametrize(
    ("args", "msg"),
    [((["ACME'; DROP TABLE financials;--"], [2025], ["revenue"], "consolidated"), "tickers"),
     ((["ACME"], [2025], ["revenue; DELETE"], "consolidated"), "metrics"),
     ((["ACME"], [99999], ["revenue"], "consolidated"), "years"),
     ((["ACME"], [2025], ["revenue"], "both"), "scope"),
     (([], [2025], ["revenue"], "consolidated"), "tickers")],
)  # fmt: skip
def test_financials_tool_rejects_bad_arguments(args, msg):
    with pytest.raises(ToolArgumentError, match=msg):
        FinancialsTool("postgresql://unused").validate(*args)


def test_citation_markers_render_to_numbered_chips():
    f1 = Fact(id="F1", ticker="ACME", company="ACME Ltd", fiscal_year=2024, scope="consolidated", metric="revenue",
              value=11200, unit="INR crore", document_id=1, doc_year=2025, source_page=4)  # fmt: skip
    f2 = f1.model_copy(update={"id": "F2", "metric": "operating_profit", "value": 2128})
    c1 = Calculation(id="C1", ticker="ACME", company="ACME Ltd", fiscal_year=2024, metric="operating_margin",
                     expression="x", inputs={"operating_profit": "F2", "revenue": "F1"}, values={}, result=19.0, unit="%")  # fmt: skip
    e1 = Evidence(id="E1", chunk_id=9, document_id=2, ticker="ACME", company="ACME Ltd", fiscal_year=2025,
                  doc_type="annual_report", page=2, content="Margins improved.")  # fmt: skip
    index = CitationIndex([f1, f2], [c1], [e1], {1: "annual_report", 2: "annual_report"})
    out = index.render_markers("Margin was 19% [C1] because costs fell [E1][F1]. Unknown [Z9].")
    assert out == "Margin was 19% [1] because costs fell [2][1]. Unknown [Z9]."
    assert [c.label for c in index.citations] == ["ACME AR FY25 · p.4", "ACME AR FY25 · p.2"]
    assert _doc_label("AMD", "10k", 2022, 54) == "AMD 10-K FY22 · p.54"


def test_step_events():
    act = step_events("act", {"tool_calls": [{"name": "search_documents"}, {"name": "query_financials"}],
                              "evidence": [1, 2], "facts": [1], "calculations": [1]})  # fmt: skip
    assert [e["label"] for e in act] == ["Searching documents", "Querying financials", "Calculating"]
    assert step_events("plan", {"sub_questions": [1, 2]})[0]["detail"] == "2 sub-questions"
    assert step_events("finalize", {}) == []
