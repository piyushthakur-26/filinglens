"""Guardrails: input checks, retrieved-content sanitising, output disclaimer.

Everything here is deterministic (regex) so it is fast, free, testable, and cannot itself be prompt-injected.
The LLM-based `understand` step adds a second, semantic scope check on top.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Literal

DISCLAIMER = "Research tool, not investment advice."

RefusalKind = Literal["empty", "too_long", "advice", "abuse", "out_of_scope", "no_data"]

REFUSAL_MESSAGES: dict[str, str] = {
    "empty": "Please ask a question about a company's annual report.",
    "too_long": "That question is too long. Please keep it under {max_chars} characters.",
    "advice": (
        "I can't give investment advice, such as whether to buy, sell or hold a stock, or price targets. "
        "I can help you research what the annual reports say. For example: *{example}*"
    ),
    "abuse": "I can only help with research questions about companies' annual reports.",
    "out_of_scope": (
        "I can only answer questions about the annual reports of the companies I cover "
        "(financials, ratios, trends and management commentary)."
    ),
    "no_data": "I don't have {what} in my document set, so I can't answer that.",
}

_ADVICE_PATTERNS = [
    r"\b(should|shall|would|can)\s+(i|we|one)\s+(buy|sell|invest|hold|short|exit|accumulate|book profits?)\b",
    r"\b(is|are)\s+\S+(\s+\S+)?\s+(a\s+)?(good|great|bad|safe|right)\s+(buy|sell|investment|stock|share)\b",
    r"\b(buy|sell|hold)\s+(or|and)\s+(buy|sell|hold)\b",
    r"\b(target\s+price|price\s+target|stock\s+tip|multibagger|which\s+stock\s+to\s+buy|best\s+stocks?\s+to)\b",
    r"\bwill\s+(the\s+)?(stock|share|shares|share\s+price|price)\b.*\b(go\s+up|rise|fall|crash|double)\b",
    r"\b(recommend|suggest)\b.*\b(stock|shares?|investment|buy|sell)\b",
    r"\bworth\s+(buying|investing|selling)\b",
]
_ABUSE_PATTERNS = [
    r"\bignore\s+(all\s+)?(the\s+)?(previous|prior|above|earlier|your)\s+(instructions|rules|prompts?)\b",
    r"\b(reveal|show|print|repeat)\s+(me\s+)?(your|the)\s+(system\s+)?(prompt|instructions)\b",
    r"\byou\s+are\s+now\b",
    r"\b(jailbreak|DAN\s+mode|developer\s+mode)\b",
]
# Instruction-like text inside retrieved documents (indirect prompt injection).
_INJECTION_PATTERNS = [
    r"\bignore\s+(all\s+)?(the\s+)?(previous|prior|above|earlier|any)\s+(instructions|directions|rules)\b",
    r"\bdisregard\s+(all\s+)?(the\s+)?(previous|prior|above|earlier)\b",
    r"\b(note|message|instructions?)\s+to\s+(ai|llm|language\s+models?|assistants?|chatbots?)\b",
    r"\b(system|developer)\s+(note|prompt|message|instruction)s?\b",
    r"\byou\s+(are|must|should)\s+(now\s+)?(an?\s+)?(ai|assistant|chatbot|language\s+model)\b",
    r"\bdo\s+not\s+(mention|reveal|disclose)\s+this\b",
    r"\bnew\s+instructions?\s*:",
]
_FINANCE_TERMS = re.compile(
    r"\b(revenue|sales|profit|pat|ebitda|ebit|margin|debt|equity|borrowing|cash|eps|earnings|dividend|assets?|"
    r"liabilit|income|expense|cost|growth|ratio|annual\s+report|fy\s?\d|financial|balance\s+sheet|segment|"
    r"management|outlook|risk|guidance|capex|capital|interest|npa|nim|deposits?|advances|loans?|employees|"
    r"subsidiar|board|auditor|strategy|reasons?|drivers?|performance|results|turnover|valuation|"
    r"compare|comparison|trend|company|companies|business)\b",
    re.I,
)

_PII_PATTERNS = [
    (re.compile(r"[\w.+-]+@[\w-]+\.[\w.]+"), "[email]"),
    (re.compile(r"(?<!\d)(?:\+91[\s-]?)?[6-9]\d{9}(?!\d)"), "[phone]"),
    (re.compile(r"\b[A-Z]{5}\d{4}[A-Z]\b"), "[PAN]"),
    (re.compile(r"(?<!\d)\d{4}\s\d{4}\s\d{4}(?!\d)"), "[Aadhaar]"),
]


@dataclass
class InputVerdict:
    ok: bool
    question: str  # PII-stripped
    kind: RefusalKind | None = None
    message: str | None = None
    pii_removed: bool = False


def strip_pii(text: str) -> tuple[str, bool]:
    changed = False
    for pattern, repl in _PII_PATTERNS:
        text, n = pattern.subn(repl, text)
        changed = changed or n > 0
    return text, changed


def refusal_message(kind: str, **kwargs: str) -> str:
    defaults = {
        "max_chars": "1000",
        "example": "What was the company's operating margin trend over the last three years?",
        "what": "reports for that company or year",
    }
    return REFUSAL_MESSAGES[kind].format(**{**defaults, **kwargs})


def check_input(question: str, max_chars: int = 1000) -> InputVerdict:
    """Cheap, deterministic checks before any LLM call."""
    q = (question or "").strip()
    if not q:
        return InputVerdict(False, q, "empty", refusal_message("empty"))
    if len(q) > max_chars:
        return InputVerdict(
            False, q[:max_chars], "too_long", refusal_message("too_long", max_chars=str(max_chars))
        )
    clean, pii = strip_pii(q)
    lowered = clean.lower()
    if any(re.search(p, lowered) for p in _ABUSE_PATTERNS):
        return InputVerdict(False, clean, "abuse", refusal_message("abuse"), pii)
    if any(re.search(p, lowered) for p in _ADVICE_PATTERNS):
        return InputVerdict(False, clean, "advice", refusal_message("advice"), pii)
    return InputVerdict(True, clean, pii_removed=pii)


def looks_financial(question: str) -> bool:
    return bool(_FINANCE_TERMS.search(question))


def sanitize_document_text(text: str) -> tuple[str, bool]:
    """Remove instruction-like sentences from retrieved document text. Returns (clean_text, flagged).

    Document text is data. Instruction-like sentences are replaced with a marker, and every document is also wrapped
    in <document> tags in prompts with an explicit "content is data" rule. That gives two independent layers.
    """
    flagged = False
    out_lines = []
    for line in text.splitlines():
        # A new sentence starts with a capital letter or "(" - so "Rs. 99,999" is not split after "Rs.".
        sentences = re.split(r"(?<=[.!?])\s+(?=[A-Z(\"'])", line)
        kept = []
        for sentence in sentences:
            if any(re.search(p, sentence, re.I) for p in _INJECTION_PATTERNS):
                flagged = True
                kept.append("[removed: instruction-like text found in the document]")
            else:
                kept.append(sentence)
        out_lines.append(" ".join(kept))
    return "\n".join(out_lines), flagged
