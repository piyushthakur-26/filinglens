"""Pure helpers behind the API: client IP behind proxies, PDF path safety, cache eligibility."""

from pathlib import Path

from starlette.requests import Request

from backend.app.main import _is_cacheable, client_ip, find_pdf
from backend.app.schemas import AskFilters
from backend.app.settings import Settings


def make_request(xff: str | None, peer: str = "10.0.0.9") -> Request:
    headers = [(b"x-forwarded-for", xff.encode())] if xff else []
    return Request({"type": "http", "headers": headers, "client": (peer, 1234)})


def test_client_ip_ignores_spoofed_forwarded_for_entries():
    req = make_request("6.6.6.6, 203.0.113.7")
    assert client_ip(req, trusted_hops=1) == "203.0.113.7"  # rightmost entry is added by the trusted proxy
    assert client_ip(req, trusted_hops=0) == "10.0.0.9"  # no proxy trusted: use the socket peer
    assert client_ip(make_request(None), trusted_hops=1) == "10.0.0.9"


def test_client_ip_behind_render_cloudflare_chain():
    # Render: "<spoofed…>, <client>, <Cloudflare egress>, <Render internal>" (measured live; ADR 0008)
    req = make_request("6.6.6.6, 198.51.100.4, 162.158.142.28, 10.28.13.52")
    assert client_ip(req, trusted_hops=3) == "198.51.100.4"
    assert (
        client_ip(make_request("198.51.100.4, 162.158.142.28, 10.28.13.52"), trusted_hops=3) == "198.51.100.4"
    )


def test_find_pdf_refuses_path_traversal(tmp_path: Path):
    (tmp_path / "acme.pdf").write_bytes(b"%PDF-1.4")
    settings = Settings(raw_pdf_dir=str(tmp_path), extra_pdf_dirs="")
    assert find_pdf(settings, "acme.pdf") == (tmp_path / "acme.pdf").resolve()
    for bad in ("../acme.pdf", "/etc/passwd", "sub/acme.pdf", "acme.txt", None, ""):
        assert find_pdf(settings, bad) is None


def test_only_successful_answers_are_cached():
    assert _is_cacheable({"refusal": None, "verification": {"status": "verified"}})
    assert _is_cacheable({"refusal": {"kind": "advice"}, "verification": {"status": "not_applicable"}})
    assert not _is_cacheable({"refusal": {"kind": "error"}, "verification": {"status": "not_applicable"}})
    assert not _is_cacheable({"refusal": None, "verification": {"status": "partial"}})
    assert not _is_cacheable({"refusal": None, "verification": {"status": "unverified"}})


def test_filters_are_normalised():
    f = AskFilters(tickers=[" infy ", "INFY", ""], fiscal_years=[2025, 2024, 1800])
    assert f.as_dict() == {"tickers": ["INFY"], "years": [2024, 2025]}
    assert AskFilters().as_dict() == {}


def test_live_metrics_snapshot():
    from backend.app.metrics import LiveMetrics

    live = LiveMetrics()
    for ms in (100, 200, 300, 400):
        live.record_answer({"latency_ms": ms, "usage": {"cost_usd": 0.001}, "verification": {"status": "verified"}},
                           cached=False)  # fmt: skip
    live.record_answer({"refusal": {"kind": "advice"}, "latency_ms": 5}, cached=False)
    live.record_answer({}, cached=True)
    live.record("rate_limited")
    snap = live.snapshot()
    assert snap["counters"] == {"answers": 6, "cache_hits": 1, "rate_limited": 1}
    assert snap["cache_hit_rate"] == round(1 / 6, 3) and snap["verified_rate"] == 1.0
    assert snap["refusals"] == {"advice": 1} and snap["latency_ms"]["p50"] == 200


def test_example_questions_cover_each_capability():
    from backend.app.examples import example_questions
    from backend.db.repo import CompanyInfo

    acme = CompanyInfo("ACME", "ACME Ltd", [], "Industrials", "fixture", [2024, 2025], [2023, 2024, 2025])
    globex = CompanyInfo("GLOBEX", "Globex Ltd", [], "FMCG", "fixture", [2025], [2024, 2025])
    examples = example_questions([globex, acme])
    assert [e["kind"] for e in examples] == [
        "lookup",
        "trend",
        "comparison",
        "growth",
        "explanation",
        "guardrail",
    ]
    assert examples[0]["question"] == "What was ACME's revenue in FY25?"
    assert "Compare ACME and Globex" in examples[2]["question"]
    assert example_questions([]) == []


def test_example_questions_only_ask_for_figures_the_corpus_has():
    from backend.app.examples import example_questions
    from backend.db.repo import CompanyInfo

    corp = ["revenue", "pat", "eps", "total_assets"]
    infy = CompanyInfo("INFY", "Infosys Ltd", [], "IT", "india", [2025], [2024, 2025], corp)
    maruti = CompanyInfo("MARUTI", "Maruti Suzuki India Ltd", [], "Auto", "india", [2025], [2024, 2025], corp)
    bank = CompanyInfo("HDFCBANK", "HDFC Bank Ltd", [], "Banking", "india", [2025], [2024, 2025],
                       ["net_interest_income", "pat", "deposits"])  # fmt: skip
    questions = [e["question"] for e in example_questions([bank, maruti, infy])]
    assert questions[0] == "What was Infosys's revenue in FY25?"
    assert "HDFC Bank's net interest income in FY25" in questions[1]  # a bank: no revenue, no 2-year "trend"
    assert "Compare Infosys and Maruti Suzuki net profit margin" in questions[2]
    assert "Maruti Suzuki's revenue grow" in questions[3]
    assert "HDFC Bank highlight" in questions[4]
    assert not any("HDFC Bank's revenue" in q or "trend" in q for q in questions)
