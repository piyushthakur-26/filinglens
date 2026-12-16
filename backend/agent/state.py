"""Agent state and the structured objects that flow through the graph.

The LangGraph state holds only JSON-native values (dicts/lists/str/numbers) so checkpoints in Postgres are portable
and human-readable. The Pydantic models below document and validate the shape of those dicts; nodes convert with
`Model.model_validate(d)` / `model.model_dump()`.

Source IDs: every piece of evidence the answer may cite has a short ID - `F1` (a row from the financials table),
`C1` (a calculator result), `E1` (a retrieved document chunk). The LLM cites IDs; code maps IDs to pages. The LLM
therefore cannot invent a page number.
"""

from __future__ import annotations

import re
from typing import Annotated, Any, Literal, TypedDict

from pydantic import BaseModel, Field, field_validator

QuestionType = Literal["lookup", "calculation", "comparison", "explanation", "out_of_scope"]


class Entities(BaseModel):
    tickers: list[str] = Field(default_factory=list)
    companies: list[str] = Field(default_factory=list)  # display names, aligned with tickers
    unknown_companies: list[str] = Field(default_factory=list)  # named in the question but not in our corpus
    years: list[int] = Field(default_factory=list)
    metrics: list[str] = Field(default_factory=list)
    scope: Literal["consolidated", "standalone"] = "consolidated"
    years_defaulted: bool = False


class SubQuestion(BaseModel):
    id: str
    kind: Literal["metric", "text"]
    ticker: str | None = None
    company: str | None = None
    fiscal_year: int | None = None
    metric: str | None = None
    queries: list[str] = Field(default_factory=list)  # search queries tried / to try
    status: Literal["pending", "done", "insufficient"] = "pending"


class Evidence(BaseModel):
    id: str  # E1, E2 ...
    chunk_id: int
    document_id: int
    ticker: str
    company: str
    fiscal_year: int
    doc_type: str
    page: int
    section: str | None = None
    is_table: bool = False
    content: str
    doc_title: str = ""
    source_url: str | None = None
    score: float = 0.0
    sub_question_id: str | None = None
    injection_flagged: bool = False


class Fact(BaseModel):
    id: str  # F1, F2 ...
    ticker: str
    company: str
    fiscal_year: int
    scope: str
    metric: str
    value: float
    unit: str
    document_id: int
    doc_year: (
        int  # fiscal year of the *report* the figure was read from (FY23 figures sit in the FY24 report)
    )
    source_page: int
    raw_value: str = ""  # as printed; "2,900 + 820" when summed from statement lines
    doc_title: str = ""
    source_url: str | None = None
    confidence: str = "high"


class Calculation(BaseModel):
    id: str  # C1, C2 ...
    ticker: str
    company: str
    fiscal_year: int
    metric: str
    expression: str
    inputs: dict[str, str]  # variable name -> fact id
    values: dict[str, float]
    result: float
    unit: str  # "%" or "x"


class Claim(BaseModel):
    text: str = Field(description="One factual statement")
    value: float | None = Field(default=None, description="The key number in the claim, if any, in `unit`")
    unit: str | None = Field(default=None, description="e.g. 'INR crore', 'INR', '%', 'x'")
    sources: list[str] = Field(
        default_factory=list, description="Source IDs supporting the claim: F#, C#, E#"
    )


class AnswerDraft(BaseModel):
    """What the answer prompt must return."""

    narrative: str = Field(description="Short markdown answer citing sources inline like [F1] or [E2]")
    claims: list[Claim] = Field(default_factory=list)
    insufficient: bool = Field(default=False, description="True if the sources do not answer the question")

    @field_validator("narrative")
    @classmethod
    def _ascii_markers(cls, narrative: str) -> str:
        """Models sometimes cite with fullwidth brackets (【F1】); make them ordinary markers ([F1])."""
        return _ODD_MARKER.sub(lambda m: f"[{m.group(1)}]", narrative)


_ODD_MARKER = re.compile(r"[【［〔〖]\s*([FCE]\d+(?:\s*[,;]\s*[FCE]\d+)*)\s*[】］〕〗]")


class Citation(BaseModel):
    n: int
    source_ids: list[str]
    document_id: int
    ticker: str
    company: str
    fiscal_year: int
    doc_type: str = "annual_report"
    page: int
    label: str
    source_url: str | None = None
    snippet: str = ""
    highlights: list[str] = Field(default_factory=list)  # exact strings to mark on the page in the viewer


class ClaimCheck(BaseModel):
    claim_index: int
    status: Literal["verified", "unverified", "cited"]  # cited = text claim with a valid citation, no number
    reason: str = ""


class VerificationReport(BaseModel):
    status: Literal["verified", "partial", "unverified", "not_applicable"]
    checks: list[ClaimCheck] = Field(default_factory=list)
    issues: list[str] = Field(default_factory=list)
    numbers_checked: int = 0
    numbers_verified: int = 0


class Turn(BaseModel):
    question: str
    tickers: list[str] = Field(default_factory=list)
    years: list[int] = Field(default_factory=list)
    metrics: list[str] = Field(default_factory=list)
    question_type: str = "lookup"
    answer_summary: str = ""


def _keep_last_turns(left: list[dict[str, Any]], right: list[dict[str, Any]]) -> list[dict[str, Any]]:
    return (left + right)[-6:]


class AgentState(TypedDict, total=False):
    # input
    question: str
    filters: dict[str, Any]  # optional UI filters: tickers, years
    # per-turn working state
    blocked: dict[str, Any] | None  # guardrail verdict when the question is refused
    question_type: str
    entities: dict[str, Any]
    sub_questions: list[dict[str, Any]]
    evidence: list[dict[str, Any]]
    facts: list[dict[str, Any]]
    calculations: list[dict[str, Any]]
    tool_calls: list[dict[str, Any]]
    rewrites: int
    grade: dict[str, Any]
    draft: dict[str, Any] | None
    verification: dict[str, Any] | None
    repairs: int
    step_count: int
    error: str | None
    response: dict[str, Any] | None
    # across turns (thread memory)
    history: Annotated[list[dict[str, Any]], _keep_last_turns]


def new_turn(question: str, filters: dict[str, Any] | None = None) -> dict[str, Any]:
    """Input for one turn: resets every per-turn field (the checkpointer would otherwise carry them over)."""
    return {
        "question": question,
        "filters": filters or {},
        "blocked": None,
        "question_type": "lookup",
        "entities": {},
        "sub_questions": [],
        "evidence": [],
        "facts": [],
        "calculations": [],
        "tool_calls": [],
        "rewrites": 0,
        "grade": {},
        "draft": None,
        "verification": None,
        "repairs": 0,
        "step_count": 0,
        "error": None,
        "response": None,
    }
