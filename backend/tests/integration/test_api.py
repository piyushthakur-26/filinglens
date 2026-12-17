"""HTTP API: SSE stream, JSON mode, cache + thread memory, limits, CORS, document viewer, feedback, health."""

import json
import uuid

import pytest
from fastapi.testclient import TestClient

from backend.app.main import DEMO_LIMIT_MESSAGE, RATE_LIMIT_MESSAGE, create_app
from backend.app.settings import Settings

pytestmark = pytest.mark.integration


def make_client(test_db: str, **overrides) -> TestClient:
    settings = Settings(
        database_url=test_db,
        search_corpora="fixture",
        rate_limit=overrides.pop("rate_limit", "1000/minute"),
        cors_origins="http://localhost:3000,https://filinglens.example",
        **overrides,
    )
    return TestClient(create_app(settings))


@pytest.fixture(scope="module")
def client(test_db):
    with make_client(test_db) as c:
        yield c


def sse_events(response) -> list[dict]:
    events, name = [], None
    for line in response.iter_lines():
        if line.startswith("event:"):
            name = line.split(":", 1)[1].strip()
        elif line.startswith("data:") and name:
            events.append({"event": name, **json.loads(line.split(":", 1)[1])})
    return events


def unique(question: str) -> str:
    """Bypass the answer cache by making each question unique (the cache key normalises whitespace/case)."""
    return f"{question} ({uuid.uuid4().hex[:6]})"


def test_health_reports_database(client):
    body = client.get("/health").json()
    assert body["status"] == "ok" and body["database"] is True
    assert body["embedder"] == "hash-v1-384"


def test_livez_does_not_need_the_database(client):
    assert client.get("/livez").json() == {"status": "ok"}


def test_responses_carry_security_headers(client):
    headers = client.get("/health").headers
    assert headers["x-content-type-options"] == "nosniff"
    assert headers["x-frame-options"] == "DENY"
    assert headers["referrer-policy"] == "no-referrer"
    assert headers["strict-transport-security"].startswith("max-age=")


def test_companies_lists_documents(client):
    companies = {c["ticker"]: c for c in client.get("/companies").json()}
    assert set(companies) == {"ACME", "GLOBEX"}
    assert companies["ACME"]["years"] == [2024, 2025]
    assert {d["fiscal_year"] for d in companies["ACME"]["documents"]} == {2024, 2025}


def test_ask_streams_steps_then_final(client):
    rid = "test-request-0001"
    with client.stream("POST", "/ask", json={"question": unique("What was ACME's FY25 revenue?")},
                       headers={"X-Request-ID": rid}) as r:  # fmt: skip
        assert r.status_code == 200
        assert r.headers["content-type"].startswith("text/event-stream")
        assert r.headers["x-request-id"] == rid
        events = sse_events(r)
    kinds = [e["event"] for e in events]
    assert kinds[0] == "meta" and kinds[-1] == "final"
    assert events[0]["request_id"] == rid
    labels = [e["label"] for e in events if e["event"] == "step"]
    assert "Searching documents" in labels and "Verifying numbers" in labels and labels[-1] == "Done"
    final = events[-1]["response"]
    assert "12,450" in final["answer"] and final["verification"]["status"] == "verified"
    assert final["citations"][0]["page"] in (3, 4) and final["request_id"] == rid
    assert final["thread_id"] == events[0]["thread_id"]


def test_cache_hit_keeps_thread_memory(client):
    q = unique("What was Globex's FY25 PAT?")
    first = client.post("/ask?stream=false", json={"question": q}).json()
    assert first["cached"] is False and "600" in first["answer"]
    second = client.post("/ask?stream=false", json={"question": q.upper()}).json()
    assert second["cached"] is True and second["answer"] == first["answer"]
    assert second["thread_id"] != first["thread_id"]
    # the cached turn was recorded in the new thread, so a follow-up still resolves "its"
    follow = client.post("/ask?stream=false",
                         json={"question": "What was its revenue?", "thread_id": second["thread_id"]}).json()  # fmt: skip
    assert follow["cached"] is False and "8,940" in follow["answer"]


def test_follow_up_questions_are_not_served_from_cache(client):
    q = unique("What was ACME's FY24 revenue?")
    first = client.post("/ask?stream=false", json={"question": q}).json()
    again = client.post("/ask?stream=false", json={"question": q, "thread_id": first["thread_id"]}).json()
    assert again["cached"] is False


def test_advice_is_refused_via_api(client):
    body = client.post("/ask?stream=false", json={"question": "Should I buy ACME shares now?"}).json()
    assert body["refusal"]["kind"] == "advice" and body["citations"] == []


def test_filters_narrow_the_company(client):
    body = client.post("/ask?stream=false", json={"question": unique("What was the FY25 revenue?"),
                                                  "filters": {"tickers": ["globex"]}}).json()  # fmt: skip
    assert "8,940" in body["answer"]


def test_page_viewer_and_pdf(client):
    doc = next(d for c in client.get("/companies").json() if c["ticker"] == "ACME" for d in c["documents"]
               if d["fiscal_year"] == 2025)  # fmt: skip
    page = client.get(f"/documents/{doc['id']}/pages/3").json()
    assert "12,450" in page["text"] and page["pdf_url"].endswith("#page=3")
    pdf = client.get(f"/documents/{doc['id']}/pdf")
    assert pdf.status_code == 200 and pdf.content.startswith(b"%PDF")
    assert client.get(f"/documents/{doc['id']}/pages/999").status_code == 404
    assert client.get("/documents/999999").status_code == 404


def test_pdf_redirects_to_bucket_when_not_on_server(test_db, tmp_path):
    with make_client(test_db, raw_pdf_dir=str(tmp_path), extra_pdf_dirs="",
                     pdf_base_url="https://storage.example.com/reports/") as c:  # fmt: skip
        doc = c.get("/companies").json()[0]["documents"][0]
        r = c.get(f"/documents/{doc['id']}/pdf", follow_redirects=False)
        assert r.status_code == 307
        assert r.headers["location"].startswith("https://storage.example.com/reports/")
        assert r.headers["location"].endswith(".pdf") and "//" not in r.headers["location"][8:]
    with make_client(test_db, raw_pdf_dir=str(tmp_path), extra_pdf_dirs="") as c:
        doc = c.get("/companies").json()[0]["documents"][0]
        assert c.get(f"/documents/{doc['id']}/pdf").status_code == 404


def test_feedback_validation(client):
    assert client.post("/feedback", json={"rating": 1, "question": "q", "answer": "a"}).status_code == 201
    assert client.post("/feedback", json={"rating": 0}).status_code == 422


def test_request_size_and_validation_limits(client):
    big = {"question": "x" * 20_000}
    assert client.post("/ask", json=big).status_code == 413
    assert client.post("/ask", json={"question": "q", "thread_id": "../../etc"}).status_code == 422
    too_long = client.post("/ask?stream=false", json={"question": "revenue " * 200}).json()
    assert too_long["refusal"]["kind"] == "too_long"


def test_byo_key_format_is_checked(client):
    r = client.post("/ask?stream=false", json={"question": "revenue?"}, headers={"X-Gemini-Key": "nope"})
    assert r.status_code == 400


def test_cors_allows_only_configured_origins(client):
    ok = client.options("/ask", headers={"Origin": "https://filinglens.example",
                                         "Access-Control-Request-Method": "POST"})  # fmt: skip
    assert ok.headers.get("access-control-allow-origin") == "https://filinglens.example"
    bad = client.options(
        "/ask", headers={"Origin": "https://evil.example", "Access-Control-Request-Method": "POST"}
    )
    assert "access-control-allow-origin" not in bad.headers


def test_rate_limit_returns_friendly_429(test_db):
    with make_client(test_db, rate_limit="2/minute") as c:
        codes = [c.post("/ask?stream=false", json={"question": "Should I buy ACME?"}).status_code
                 for _ in range(3)]  # fmt: skip
        assert codes == [200, 200, 429]
        r = c.post("/ask?stream=false", json={"question": "Should I buy ACME?"})
        assert r.json()["message"] == RATE_LIMIT_MESSAGE and r.headers["retry-after"] == "60"


def test_daily_cap_shows_demo_limit_but_cache_still_serves(test_db):
    with make_client(test_db) as c:
        cached_q = unique("What was ACME's FY25 PAT?")
        assert c.post("/ask?stream=false", json={"question": cached_q}).json()["cached"] is False
    with make_client(test_db, daily_request_cap=0) as c:
        r = c.post("/ask?stream=false", json={"question": unique("What was ACME's FY24 PAT?")})
        assert r.status_code == 429 and r.json()["message"] == DEMO_LIMIT_MESSAGE
        with c.stream("POST", "/ask", json={"question": unique("What was ACME's FY24 PAT?")}) as s:
            events = sse_events(s)
        assert events[-1]["event"] == "limit"
        # answers already in the cache cost nothing, so they are still served
        assert c.post("/ask?stream=false", json={"question": cached_q}).json()["cached"] is True
        # refusals never reach the LLM budget check
        assert (
            c.post("/ask?stream=false", json={"question": "Should I sell?"}).json()["refusal"]["kind"]
            == "advice"
        )


def test_usage_metrics_and_evals_endpoints(client):
    usage = client.get("/usage").json()
    assert usage["requests"] >= 1 and usage["request_cap"] == 500
    metrics = client.get("/metrics").json()
    assert metrics["counters"]["answers"] >= 1 and "p95" in metrics["latency_ms"]
    latest = client.get("/evals/latest")
    assert latest.status_code in (200, 404) and "live" in latest.json()
    assert client.get("/openapi.json").json()["info"]["title"] == "FilingLens API"


def test_survives_the_database_killing_idle_connections(test_db):
    """Neon suspends idle compute and kills every pooled connection; the next question must still work."""
    import psycopg

    q = unique("What was ACME's FY25 revenue?")
    with make_client(test_db) as c:
        assert c.post("/ask?stream=false", json={"question": q}).status_code == 200
        with psycopg.connect(test_db, autocommit=True) as admin:
            killed = admin.execute(
                "SELECT count(*) AS n FROM (SELECT pg_terminate_backend(pid) FROM pg_stat_activity"
                " WHERE datname = current_database() AND pid <> pg_backend_pid()) t"
            ).fetchone()
        assert killed and killed[0] >= 2  # both the app pool and the checkpointer pool lost connections
        cached = c.post("/ask?stream=false", json={"question": q}).json()  # cache hit → checkpointer write
        assert cached["cached"] is True and "12,450" in cached["answer"]
        fresh = c.post("/ask?stream=false", json={"question": unique("What was Globex's FY25 PAT?")}).json()
        assert "600" in fresh["answer"]
