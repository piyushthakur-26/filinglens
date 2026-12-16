"""Application settings, loaded from environment variables (and `.env` in local development).

Everything that differs between laptop, CI and the host (Render) lives here, so models, limits and
providers are configuration changes rather than code changes.
"""

from __future__ import annotations

from functools import lru_cache
from typing import Literal

from pydantic import Field, SecretStr
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", env_file_encoding="utf-8", extra="ignore")

    # Database
    database_url: str = "postgresql://postgres:postgres@localhost:5432/filinglens"
    reader_database_url: str | None = None
    sql_statement_timeout_ms: int = 3000

    # LLM
    llm_provider: Literal["gemini", "groq", "fake", "auto"] = "fake"
    llm_fallback_order: str = "gemini,groq"
    gemini_api_key: SecretStr | None = None
    # Comma-separated: tried in order, so an overloaded model falls through to the next one quickly.
    gemini_model: str = "gemini-3.5-flash-lite,gemini-3.6-flash,gemini-3.5-flash"
    groq_api_key: SecretStr | None = None
    groq_model: str = "openai/gpt-oss-120b"
    llm_timeout_s: float = 45.0
    llm_max_retries: int = 2

    # Retrieval
    embedder: Literal["fastembed", "hash"] = "hash"
    embedding_model: str = "BAAI/bge-small-en-v1.5"
    embedding_dim: int = 384
    reranker: Literal["fastembed", "overlap", "none"] = "overlap"
    reranker_model: str = "Xenova/ms-marco-MiniLM-L-6-v2"
    model_cache_dir: str | None = None
    # ONNX Runtime intra-op threads for the embedder/reranker (None = all cores). 1 keeps RAM low on small hosts.
    onnx_threads: int | None = None
    retrieval_candidates: int = 30
    # Corpora the agent searches by default (FinanceBench evals pass their own).
    search_corpora: str = "india,fixture"
    rrf_k: int = 60

    # Agent
    agent_max_steps: int = 12
    agent_max_rewrites: int = 2
    agent_token_budget: int = 60_000
    agent_timeout_s: float = 90.0
    # Ablation switches (evals): turn off the structured SQL tool / the deterministic verifier + repair loop.
    agent_use_sql: bool = True
    agent_verify: bool = True

    # API
    port: int = 8000
    cors_origins: str = "http://localhost:3000"
    rate_limit: str = "10/minute"
    daily_budget_usd: float = 1.0
    daily_request_cap: int = 500
    max_question_chars: int = 1000
    max_request_bytes: int = 16_384
    # Proxies in front of the API that append to X-Forwarded-For (Cloud Run: 1, Render: 3). 0 = use the socket peer.
    trusted_proxy_hops: int = 0
    log_level: str = "INFO"
    # Where PDFs live when they aren't on this server (e.g. a public GCS bucket); /documents/{id}/pdf redirects there.
    pdf_base_url: str = ""
    raw_pdf_dir: str = "data/raw"
    # Extra folders the PDF viewer may serve from (fixtures in dev/CI).
    extra_pdf_dirs: str = "data/fixtures,data/financebench/pdfs"
    evals_results_dir: str = "evals/results"

    # Observability
    langfuse_public_key: str | None = None
    langfuse_secret_key: SecretStr | None = None
    langfuse_host: str = "https://cloud.langfuse.com"

    pipeline_version: str = Field(
        default="2026.12.2", description="Bumped when answers would change; keys the cache."
    )

    @property
    def corpus_list(self) -> tuple[str, ...]:
        return tuple(c.strip() for c in self.search_corpora.split(",") if c.strip())

    @property
    def cors_origin_list(self) -> list[str]:
        return [o.strip() for o in self.cors_origins.split(",") if o.strip()]

    @property
    def effective_reader_url(self) -> str:
        """The read-only DSN for the SQL tool. Falls back to the main DSN in tests/local dev."""
        return self.reader_database_url or self.database_url

    @property
    def embedder_id(self) -> str:
        """Identity stored in the DB so ingestion and serving can never use different embedders."""
        if self.embedder == "hash":
            return f"hash-v1-{self.embedding_dim}"
        return f"fastembed:{self.embedding_model}"


@lru_cache
def get_settings() -> Settings:
    return Settings()
