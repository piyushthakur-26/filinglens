"""Request/response models for the HTTP API (they also drive the OpenAPI docs)."""

from __future__ import annotations

from typing import Any, Literal

from pydantic import BaseModel, Field

THREAD_ID_PATTERN = r"^[A-Za-z0-9_-]{8,64}$"


class AskFilters(BaseModel):
    """Optional UI filters that narrow which companies/years the agent searches."""

    tickers: list[str] = Field(default_factory=list, max_length=10)
    fiscal_years: list[int] = Field(default_factory=list, max_length=10)

    def as_dict(self) -> dict[str, Any]:
        out: dict[str, Any] = {}
        if self.tickers:
            out["tickers"] = sorted({t.strip().upper() for t in self.tickers if t.strip()})
        if self.fiscal_years:
            out["years"] = sorted({y for y in self.fiscal_years if 1990 <= y <= 2100})
        return out


class AskRequest(BaseModel):
    question: str = Field(
        ..., max_length=8000, examples=["What was Infosys's revenue growth over the last 3 years?"]
    )
    thread_id: str | None = Field(
        default=None,
        pattern=THREAD_ID_PATTERN,
        description="Conversation thread. Omit to start a new one; send back the returned id for follow-ups.",
    )
    filters: AskFilters | None = None


class FeedbackRequest(BaseModel):
    rating: Literal[-1, 1]
    request_id: str | None = Field(default=None, max_length=64)
    thread_id: str | None = Field(default=None, pattern=THREAD_ID_PATTERN)
    question: str | None = Field(default=None, max_length=8000)
    answer: str | None = Field(default=None, max_length=20000)
    comment: str | None = Field(default=None, max_length=2000)


class CompanyOut(BaseModel):
    ticker: str
    name: str
    sector: str | None
    corpus: str
    years: list[int]
    documents: list[dict[str, Any]]


class HealthOut(BaseModel):
    status: Literal["ok", "degraded"]
    database: bool
    llm_provider: str
    embedder: str
    reranker: str
    pipeline_version: str
    version: str


class PageOut(BaseModel):
    document: dict[str, Any]
    page_no: int
    text: str
    pdf_url: str | None
