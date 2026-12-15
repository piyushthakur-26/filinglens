from backend.agent.state import Turn
from backend.agent.understanding import UnderstandOut, classify, merge, prepass
from backend.db.repo import CompanyDirectory, CompanyInfo


class FakeDirectory(CompanyDirectory):
    def __init__(self):
        self._companies = [
            CompanyInfo(
                "ACME", "ACME Ltd", ["Acme"], "Industrials", "fixture", [2024, 2025], [2023, 2024, 2025]
            ),
            CompanyInfo("GLOBEX", "Globex Ltd", ["Globex"], "FMCG", "fixture", [2025], [2024, 2025]),
            CompanyInfo("ITC", "ITC Ltd", ["ITC"], "FMCG", "india", [2025], [2025]),
            CompanyInfo(
                "M&M", "Mahindra & Mahindra Ltd", ["M&M", "Mahindra"], "Auto", "india", [2025], [2025]
            ),
        ]

    def all(self):
        return self._companies


D = FakeDirectory()


def test_resolve_companies():
    assert [c.ticker for c in D.resolve("Compare Globex and acme revenue")] == ["GLOBEX", "ACME"]
    assert [c.ticker for c in D.resolve("Compare M&M and ITC")] == ["M&M", "ITC"]
    assert D.resolve("the city has a lot of itc hotels") == []  # short uppercase tickers are case-sensitive


def test_classify():
    assert classify("What was ACME's FY25 revenue?", ["ACME"], ["revenue"]) == "lookup"
    assert classify("operating margin trend FY23-FY25", ["ACME"], ["operating_margin"]) == "calculation"
    assert classify("Compare ACME and Globex revenue", ["ACME", "GLOBEX"], ["revenue"]) == "comparison"
    assert classify("Why did margins fall?", ["ACME"], []) == "explanation"
    assert classify("Write a poem about the sea", [], []) == "out_of_scope"


def test_prepass_and_default_years():
    detected = prepass("What was ACME's revenue?", D, {})
    entities, qtype = merge(detected, None, D, [])
    assert entities.tickers == ["ACME"] and entities.years == [2025] and entities.years_defaulted
    assert qtype == "lookup"


def test_unknown_company_detected():
    detected = prepass("What was Wayne Enterprises' FY25 revenue?", D, {})
    assert detected["unknown_companies"] == ["Wayne Enterprises"]


def test_llm_cannot_invent_tickers_or_metrics():
    detected = prepass("How is the company doing?", D, {})
    llm = UnderstandOut(question_type="lookup", companies=["Initech"], tickers=["FAKE", "ACME"], years=[2025],
                        metrics=["revenue", "made_up_metric"])  # fmt: skip
    entities, _ = merge(detected, llm, D, [])
    assert (
        entities.tickers == ["ACME"]
        and entities.metrics == ["revenue"]
        and entities.unknown_companies == ["Initech"]
    )


def test_follow_up_inherits_from_history():
    history = [Turn(question="ACME FY25 revenue?", tickers=["ACME"], years=[2025], metrics=["revenue"])]
    entities, _ = merge(prepass("And what about FY24?", D, {}), None, D, history)
    assert (entities.tickers, entities.years, entities.metrics) == (["ACME"], [2024], ["revenue"])
    entities, _ = merge(prepass("What about Globex?", D, {}), None, D, history)
    assert (entities.tickers, entities.years, entities.metrics) == (["GLOBEX"], [2025], ["revenue"])


def test_ui_filters_used_when_question_has_no_company():
    entities, _ = merge(prepass("What was revenue in FY25?", D, {"tickers": ["GLOBEX"]}), None, D, [])
    assert entities.tickers == ["GLOBEX"]


def test_trend_defaults_to_last_n_years_with_figures():
    from backend.agent.understanding import trend_window

    assert trend_window("trend over the last 5 years") == 5
    assert trend_window("over the past three fiscal years") == 3
    assert trend_window("revenue trend") == 3
    assert trend_window("over the last 40 years") == 10
    # FY23 comes from the FY24 report's comparative column, so it counts for trends
    entities, _ = merge(
        prepass("What is ACME's operating margin trend over the last 3 years?", D, {}), None, D, []
    )
    assert entities.years == [2023, 2024, 2025] and entities.years_defaulted
    entities, _ = merge(prepass("ACME revenue trend over the last 2 years", D, {}), None, D, [])
    assert entities.years == [2024, 2025]
