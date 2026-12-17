"""FilingLens HTTP API.

    POST /ask                          SSE stream of agent steps, then the final cited answer (or JSON with ?stream=false)
    GET  /companies                    companies + ingested documents
    GET  /documents/{id}               document metadata
    GET  /documents/{id}/pages/{n}     page text for the citation viewer (+ PDF link when available)
    GET  /documents/{id}/pdf           the PDF itself, when the file is present on the server
    POST /feedback                     thumbs up/down on an answer
    GET  /usage                        today's demo usage vs. the daily caps
    GET  /evals/latest                 latest eval scorecard (written by `make eval-full`)
    GET  /health                       liveness + database connectivity

Run: `make api` (uvicorn, PORT from env). OpenAPI docs at /docs.
"""

from __future__ import annotations

import asyncio
import json
import logging
import re
import uuid
from collections.abc import AsyncIterator, Iterator
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Any
from urllib.parse import quote

from fastapi import FastAPI, Header, HTTPException, Query, Request, Response
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, JSONResponse, RedirectResponse
from langgraph.checkpoint.postgres import PostgresSaver
from psycopg.rows import dict_row
from psycopg_pool import ConnectionPool
from slowapi import Limiter
from slowapi.errors import RateLimitExceeded
from sse_starlette import EventSourceResponse
from starlette.concurrency import iterate_in_threadpool, run_in_threadpool

from backend.agent.runner import AgentRunner
from backend.app.examples import example_questions
from backend.app.metrics import LiveMetrics
from backend.app.observability import RequestContextMiddleware, configure_logging, request_id_var
from backend.app.schemas import AskRequest, CompanyOut, FeedbackRequest, HealthOut, PageOut
from backend.app.settings import Settings, get_settings
from backend.db import repo
from backend.db.conn import close_pools
from backend.guardrails.checks import check_input
from backend.llm.base import LLMError, LLMProvider
from backend.llm.factory import build_llm

log = logging.getLogger("filinglens.api")

VERSION = "1.1.2"
DEMO_LIMIT_MESSAGE = (
    "Demo limit reached — add your own free Gemini key (Settings → API key) or try again tomorrow."
)
RATE_LIMIT_MESSAGE = "You're asking a little too fast. Please wait a minute and try again."
_GEMINI_KEY_RE = re.compile(r"^[A-Za-z0-9_\-]{20,200}$")
# Refusals worth caching (deterministic for a given corpus); errors and budget stops are not.
_CACHEABLE_REFUSALS = {None, "advice", "abuse", "out_of_scope", "no_data", "empty", "too_long"}


# ---- helpers ------------------------------------------------------------------------------------------------


def client_ip(request: Request, trusted_hops: int) -> str:
    """Client address for rate limiting.

    Behind N trusted proxies (Cloud Run: 1, Render: 3) the real client is the N-th entry from the right of
    X-Forwarded-For; entries further left are client-controlled and ignored.
    """
    if trusted_hops > 0:
        forwarded = [p.strip() for p in request.headers.get("x-forwarded-for", "").split(",") if p.strip()]
        if len(forwarded) >= trusted_hops:
            return forwarded[-trusted_hops]
    return request.client.host if request.client else "unknown"


def _pdf_dirs(settings: Settings) -> list[Path]:
    dirs = [settings.raw_pdf_dir, *settings.extra_pdf_dirs.split(",")]
    return [Path(d.strip()).resolve() for d in dirs if d.strip()]


def find_pdf(settings: Settings, file_name: str | None) -> Path | None:
    """Locate a document's PDF in the allowed folders. File names never contain path separators."""
    if not file_name or Path(file_name).name != file_name or not file_name.lower().endswith(".pdf"):
        return None
    for folder in _pdf_dirs(settings):
        candidate = (folder / file_name).resolve()
        if candidate.parent == folder and candidate.is_file():
            return candidate
    return None


def _is_cacheable(response: dict[str, Any]) -> bool:
    refusal = response.get("refusal") or {}
    kind = refusal.get("kind") if refusal else None
    status = (response.get("verification") or {}).get("status")
    return kind in _CACHEABLE_REFUSALS and status in ("verified", "not_applicable")


class AppServices:
    """Long-lived objects shared by all requests (created in the lifespan, closed on shutdown)."""

    def __init__(self, settings: Settings, runner: AgentRunner, checkpoint_pool: ConnectionPool[Any] | None):
        self.settings = settings
        self.runner = runner
        self.checkpoint_pool = checkpoint_pool
        self.metrics = LiveMetrics()


def _open_services(settings: Settings) -> AppServices:
    pool: ConnectionPool[Any] = ConnectionPool(
        settings.database_url,
        min_size=1,
        max_size=10,
        kwargs={"autocommit": True, "prepare_threshold": 0, "row_factory": dict_row},
        # Neon suspends idle compute and kills pooled connections: test each one on checkout, or the
        # first question after a quiet spell fails with AdminShutdown (as the main pool already does).
        check=ConnectionPool.check_connection,
        open=True,
        name="checkpointer",
    )
    saver = PostgresSaver(pool)
    saver.setup()  # idempotent: creates/migrates LangGraph's checkpoint tables
    runner = AgentRunner.from_settings(settings, checkpointer=saver)
    runner.retriever.check_embedder()  # fail fast if serving and ingestion embedders differ
    runner.retriever.embedder.embed_query("warm up")  # load ONNX models before the first user request
    if runner.retriever.reranker is not None:
        runner.retriever.reranker.score("warm up", ["warm up"])
    return AppServices(settings, runner, pool)


# ---- app factory --------------------------------------------------------------------------------------------


def create_app(settings: Settings | None = None) -> FastAPI:
    settings = settings or get_settings()
    configure_logging(settings.log_level)

    @asynccontextmanager
    async def lifespan(app: FastAPI) -> AsyncIterator[None]:
        services = await run_in_threadpool(_open_services, settings)
        app.state.services = services
        log.info("startup", extra={"llm_provider": settings.llm_provider, "embedder": settings.embedder_id,
                                   "tracing": services.runner.tracer.enabled})  # fmt: skip
        try:
            yield
        finally:
            services.runner.tracer.shutdown()  # flush pending Langfuse spans
            if services.checkpoint_pool is not None:
                services.checkpoint_pool.close()
            close_pools()
            log.info("shutdown")

    app = FastAPI(
        title="FilingLens API",
        version=VERSION,
        description=(
            "Agentic research analyst for Indian listed companies: answers questions from annual reports "
            "with page-level citations and deterministically verified numbers. Research tool, not investment advice."
        ),
        lifespan=lifespan,
    )
    limiter = Limiter(key_func=lambda request: client_ip(request, settings.trusted_proxy_hops))
    app.state.limiter = limiter

    app.add_middleware(
        CORSMiddleware,
        allow_origins=settings.cors_origin_list,
        allow_methods=["GET", "POST"],
        allow_headers=["Content-Type", "X-Gemini-Key", "X-Request-ID", "Accept"],
        expose_headers=["X-Request-ID"],
        max_age=600,
    )
    app.add_middleware(RequestContextMiddleware, max_body_bytes=settings.max_request_bytes)

    @app.exception_handler(RateLimitExceeded)
    async def _rate_limited(request: Request, exc: RateLimitExceeded) -> JSONResponse:
        svc = getattr(request.app.state, "services", None)
        if svc is not None:
            svc.metrics.record("rate_limited")
        return JSONResponse(
            {"error": "rate_limited", "message": RATE_LIMIT_MESSAGE, "request_id": request_id_var.get()},
            status_code=429,
            headers={"Retry-After": "60"},
        )

    @app.exception_handler(Exception)
    async def _unhandled(request: Request, exc: Exception) -> JSONResponse:
        log.exception("unhandled error", extra={"path": request.url.path})
        return JSONResponse(
            {
                "error": "internal_error",
                "message": "Something went wrong.",
                "request_id": request_id_var.get(),
            },
            status_code=500,
        )

    def services(request: Request) -> AppServices:
        svc: AppServices = request.app.state.services
        return svc

    # ---- /ask -----------------------------------------------------------------------------------------------

    def _over_daily_cap(byo_key: str | None) -> bool:
        if byo_key:
            return False  # the user's own key pays for their questions
        usage = repo.usage_today(settings.database_url)
        if usage["requests"] >= settings.daily_request_cap:
            return True
        return settings.llm_provider != "fake" and usage["cost_usd"] >= settings.daily_budget_usd

    def _cache_model_id() -> str:
        if settings.llm_provider == "fake":
            return "fake"
        return f"{settings.llm_fallback_order}|{settings.gemini_model}|{settings.groq_model}"

    def _ask_events(svc: AppServices, body: AskRequest, byo_key: str | None) -> Iterator[dict[str, Any]]:
        """Synchronous generator of SSE-ready events for one question (run in a worker thread)."""
        runner = svc.runner
        request_id = request_id_var.get()
        filters = body.filters.as_dict() if body.filters else {}
        verdict = check_input(body.question, settings.max_question_chars)
        thread_id = body.thread_id or uuid.uuid4().hex
        yield {"type": "meta", "request_id": request_id, "thread_id": thread_id}

        # Answer cache: only for the first turn of a thread (follow-ups depend on conversation context).
        is_first_turn = body.thread_id is None or not runner.thread_history(thread_id)
        key = repo.cache_key(verdict.question, filters, settings.pipeline_version, _cache_model_id())
        if is_first_turn and verdict.ok:
            cached = repo.cache_get(settings.database_url, key)
            if cached is not None:
                runner.remember(thread_id, verdict.question, cached)
                cached.update(
                    {"cached": True, "thread_id": thread_id, "request_id": request_id, "trace_id": None}
                )
                svc.metrics.record_answer(cached, cached=True)
                yield {"type": "step", "node": "cache", "label": "Answered from cache",
                       "detail": "same question asked recently"}  # fmt: skip
                yield {"type": "final", "response": cached}
                return

        if verdict.ok and _over_daily_cap(byo_key):
            svc.metrics.record("demo_limit")
            yield {"type": "limit", "message": DEMO_LIMIT_MESSAGE}
            return

        llm: LLMProvider | None = None
        if byo_key:
            try:
                llm = build_llm(settings, user_gemini_key=byo_key)
            except LLMError:
                llm = None
        response: dict[str, Any] = {}
        for event in runner.stream(verdict.question if verdict.ok else body.question, thread_id=thread_id,
                                   filters=filters, llm=llm):  # fmt: skip
            if event["type"] == "final":
                response = event["response"]
                response.update({"cached": False, "request_id": request_id})
            yield event

        if response:
            svc.metrics.record_answer(response, cached=False)
        usage = response.get("usage") or {}
        if usage.get("llm_calls"):
            tokens = int(usage.get("input_tokens", 0)) + int(usage.get("output_tokens", 0))
            repo.record_usage(
                settings.database_url, tokens, 0.0 if byo_key else float(usage.get("cost_usd", 0.0))
            )
        if is_first_turn and verdict.ok and response and _is_cacheable(response):
            stored = {k: v for k, v in response.items() if k not in ("thread_id", "request_id", "cached")}
            repo.cache_put(settings.database_url, key, verdict.question, stored)
        log.info(
            "answer",
            extra={
                "thread_id": thread_id,
                "question_type": response.get("question_type"),
                "verification": (response.get("verification") or {}).get("status"),
                "refusal": (response.get("refusal") or {}).get("kind"),
                "latency_ms": response.get("latency_ms"),
                "llm_calls": usage.get("llm_calls"),
                "trace_id": response.get("trace_id"),
            },
        )

    async def _sse(svc: AppServices, body: AskRequest, byo_key: str | None) -> AsyncIterator[dict[str, str]]:
        try:
            async for event in iterate_in_threadpool(_ask_events(svc, body, byo_key)):
                yield {"event": event["type"], "data": json.dumps(event, ensure_ascii=False, default=str)}
        except asyncio.CancelledError:  # client went away; the worker stops at the next node boundary
            log.info("client disconnected")
            raise
        except Exception:
            log.exception("ask failed")
            payload = {"type": "error", "message": "Something went wrong. Please try again.",
                       "request_id": request_id_var.get()}  # fmt: skip
            yield {"event": "error", "data": json.dumps(payload)}

    @app.post(
        "/ask",
        summary="Ask a research question",
        description=(
            "Streams Server-Sent Events: `meta` (request/thread ids), `step` (agent timeline), then `final` "
            "(answer, claims, citations, verification, chart). `limit` is sent when the daily demo budget is used "
            "up. Pass `?stream=false` for a single JSON response. Optional `X-Gemini-Key` header: your own free "
            "Gemini key (never stored or logged)."
        ),
        responses={429: {"description": "Rate limited"}},
    )
    @limiter.limit(lambda: settings.rate_limit)
    async def ask(
        request: Request,
        body: AskRequest,
        stream: bool = Query(True, description="Server-Sent Events (default) or one JSON response"),
        x_gemini_key: str | None = Header(default=None, include_in_schema=True),
    ) -> Any:
        byo_key = x_gemini_key.strip() if x_gemini_key else None
        if byo_key and not _GEMINI_KEY_RE.match(byo_key):
            raise HTTPException(400, "That doesn't look like a Gemini API key.")
        svc = services(request)
        if stream:
            return EventSourceResponse(
                _sse(svc, body, byo_key), ping=10, headers={"Cache-Control": "no-store"}
            )

        def collect() -> dict[str, Any]:
            out: dict[str, Any] = {"steps": []}
            for event in _ask_events(svc, body, byo_key):
                if event["type"] == "final":
                    out.update(event["response"])
                elif event["type"] == "limit":
                    out["limit"] = event["message"]
                elif event["type"] == "step":
                    out["steps"].append(event)
            return out

        result = await run_in_threadpool(collect)
        if "limit" in result:
            return JSONResponse({"error": "demo_limit", "message": result["limit"]}, status_code=429)
        result.pop("steps", None)
        return result

    # ---- data endpoints -------------------------------------------------------------------------------------

    @app.get("/companies", response_model=list[CompanyOut], summary="Companies and ingested documents")
    async def companies(request: Request) -> list[CompanyOut]:
        svc = services(request)

        def load() -> list[CompanyOut]:
            docs = repo.list_documents(settings.database_url, svc.runner.corpora)
            by_ticker: dict[str, list[dict[str, Any]]] = {}
            for d in docs:
                by_ticker.setdefault(d["ticker"], []).append(d)
            return [
                CompanyOut(
                    ticker=c.ticker,
                    name=c.name,
                    sector=c.sector,
                    corpus=c.corpus,
                    years=c.years,
                    documents=by_ticker.get(c.ticker, []),
                )
                for c in svc.runner.directory.all()
                if c.years  # the manifest also registers companies whose reports aren't ingested yet
            ]

        return await run_in_threadpool(load)

    def _document_or_404(document_id: int) -> dict[str, Any]:
        doc = repo.get_document(settings.database_url, document_id)
        if doc is None:
            raise HTTPException(404, "Document not found.")
        return doc

    def _pdf_url(doc: dict[str, Any], page_no: int | None = None) -> str | None:
        anchor = f"#page={page_no}" if page_no else ""
        if settings.pdf_base_url and doc.get("file_name"):
            return f"{settings.pdf_base_url.rstrip('/')}/{doc['file_name']}{anchor}"
        if find_pdf(settings, doc.get("file_name")):
            return f"/documents/{doc['id']}/pdf{anchor}"
        source = doc.get("source_url") or ""
        return f"{source}{anchor}" if source.startswith("http") else None

    @app.get("/examples", summary="Example questions for the current corpus")
    async def examples(request: Request) -> list[dict[str, str]]:
        svc = services(request)
        return await run_in_threadpool(lambda: example_questions(svc.runner.directory.all()))

    @app.get("/documents/{document_id}", summary="Document metadata")
    async def document(document_id: int) -> dict[str, Any]:
        doc = await run_in_threadpool(_document_or_404, document_id)
        return {**doc, "pdf_url": _pdf_url(doc)}

    @app.get(
        "/documents/{document_id}/pages/{page_no}", response_model=PageOut, summary="Page text for the viewer"
    )
    async def page(request: Request, document_id: int, page_no: int) -> PageOut:
        svc = services(request)

        def load() -> PageOut:
            doc = _document_or_404(document_id)
            text = svc.runner.pages.get(document_id, page_no)
            if text is None:
                raise HTTPException(404, "Page not found.")
            return PageOut(document=doc, page_no=page_no, text=text, pdf_url=_pdf_url(doc, page_no))

        return await run_in_threadpool(load)

    @app.get(
        "/documents/{document_id}/pdf", summary="The source PDF (local file, or a redirect to PDF_BASE_URL)"
    )
    async def pdf(document_id: int) -> Response:
        doc = await run_in_threadpool(_document_or_404, document_id)
        file_name = doc.get("file_name")
        path = find_pdf(settings, file_name)
        if path is not None:
            return FileResponse(path, media_type="application/pdf", filename=path.name,
                                content_disposition_type="inline")  # fmt: skip
        if settings.pdf_base_url and file_name and Path(file_name).name == file_name:
            return RedirectResponse(
                f"{settings.pdf_base_url.rstrip('/')}/{quote(file_name)}", status_code=307
            )
        raise HTTPException(404, "PDF not available on this server.")

    @app.post("/feedback", status_code=201, summary="Rate an answer")
    @limiter.limit(lambda: settings.rate_limit)
    async def feedback(request: Request, body: FeedbackRequest) -> dict[str, Any]:
        fid = await run_in_threadpool(repo.save_feedback, settings.database_url, body.model_dump())
        return {"id": fid}

    @app.get("/usage", summary="Today's demo usage")
    async def usage() -> dict[str, Any]:
        today = await run_in_threadpool(repo.usage_today, settings.database_url)
        return {
            **today,
            "request_cap": settings.daily_request_cap,
            "budget_usd": settings.daily_budget_usd,
            "llm_provider": settings.llm_provider,
        }

    @app.get("/metrics", summary="Live service metrics (this instance, since start)")
    async def metrics(request: Request) -> dict[str, Any]:
        return services(request).metrics.snapshot()

    @app.get("/evals/latest", summary="Latest eval scorecard + live metrics")
    async def evals_latest(request: Request) -> Any:
        path = Path(settings.evals_results_dir) / "LATEST.json"
        live = services(request).metrics.snapshot()
        if not path.is_file():
            return JSONResponse(
                {"available": False, "message": "No eval results yet.", "live": live}, status_code=404
            )
        return {**json.loads(path.read_text(encoding="utf-8")), "available": True, "live": live}

    @app.get("/livez", summary="Liveness only (no database)")
    async def livez() -> dict[str, str]:
        """For platform health checks and keep-warm pings: never touches Postgres, so a serverless database
        (Neon) can still scale to zero while the API stays up. `/health` is the deep check."""
        return {"status": "ok"}

    @app.get("/health", response_model=HealthOut, summary="Liveness and database connectivity")
    async def health() -> JSONResponse:
        try:
            db_ok = await asyncio.wait_for(run_in_threadpool(repo.ping, settings.database_url), timeout=3)
        except Exception:
            db_ok = False
        body = HealthOut(
            status="ok" if db_ok else "degraded",
            database=db_ok,
            llm_provider=settings.llm_provider,
            embedder=settings.embedder_id,
            reranker=settings.reranker,
            pipeline_version=settings.pipeline_version,
            version=VERSION,
        )
        return JSONResponse(body.model_dump(), status_code=200 if db_ok else 503)

    return app


app = create_app()  # `uvicorn backend.app.main:app`; nothing connects to the database until startup
