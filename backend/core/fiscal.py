"""Fiscal-year parsing. Indian companies report April-March years: FY25 = FY2024-25 = year ended 31 March 2025.

We store a fiscal year as the calendar year in which it ends (2025 for FY25).
"""

from __future__ import annotations

import re

_MONTHS = "january|february|march|april|may|june|july|august|september|october|november|december"

_PATTERNS: list[tuple[re.Pattern[str], str]] = [
    # FY 2024-25 / FY2024-2025 / 2024-25
    (re.compile(r"\b(?:FY\s?)?((?:19|20)\d{2})\s?[-–/]\s?(\d{2}|\d{4})\b", re.I), "range"),
    # FY24-25 (short form of FY 2024-25)
    (re.compile(r"\bFY\s?'?(\d{2})\s?[-–/]\s?(\d{2})\b", re.I), "short_range"),
    # FY25, FY'25, FY 2025, fiscal 2025
    (re.compile(r"\b(?:FY|fiscal(?:\s+year)?)\s?'?(\d{4}|\d{2})\b", re.I), "fy"),
    # 31 March 2025 / March 31, 2025
    (re.compile(rf"\b\d{{1,2}}(?:st|nd|rd|th)?\s+(?:{_MONTHS})\s*,?\s+((?:19|20)\d{{2}})\b", re.I), "date"),
    (re.compile(rf"\b(?:{_MONTHS})\s+\d{{1,2}},?\s+((?:19|20)\d{{2}})\b", re.I), "date"),
]
_RANGE_RE = re.compile(
    r"\bFY\s?'?(\d{2}|\d{4})\s*(?:-|–|—|to|through|until)\s*(?:FY\s?)?'?(\d{2}|\d{4})\b", re.I
)
_BARE_YEAR_RE = re.compile(r"\b(20[0-4]\d)\b")


def _to_year(token: str) -> int:
    year = int(token)
    return 2000 + year if year < 100 else year


def parse_fiscal_years(text: str) -> list[int]:
    """Every fiscal year mentioned in `text`, in order, deduplicated.

    >>> parse_fiscal_years("FY 2024-25 vs FY 2023-24")
    [2025, 2024]
    >>> parse_fiscal_years("operating margin trend FY23-FY25")
    [2023, 2024, 2025]
    """
    years: list[int] = []

    def add(y: int) -> None:
        if 1990 <= y <= 2100 and y not in years:
            years.append(y)

    spans: list[tuple[int, int, list[int]]] = []
    for m in _RANGE_RE.finditer(text):
        start, end = _to_year(m.group(1)), _to_year(m.group(2))
        second_has_fy = "fy" in m.group(0)[m.group(0).find(m.group(1)) + len(m.group(1)) :].lower()
        if end == start + 1 and not second_has_fy:
            continue  # "FY 2024-25" / "FY24-25" is one fiscal year (handled below), not a range
        if start <= end and end - start <= 15:
            spans.append((m.start(), m.end(), list(range(start, end + 1))))
    for pattern, kind in _PATTERNS:
        for m in pattern.finditer(text):
            if any(s <= m.start() < e for s, e, _ in spans):
                continue
            if kind == "short_range":
                first2, second2 = int(m.group(1)), int(m.group(2))
                if second2 != first2 + 1:
                    continue
                spans.append((m.start(), m.end(), [2000 + second2]))
            elif kind == "range":
                first, second = int(m.group(1)), m.group(2)
                end_year = _to_year(second) if len(second) == 4 else (first // 100) * 100 + int(second)
                if end_year != first + 1:
                    continue
                spans.append((m.start(), m.end(), [end_year]))
            else:
                spans.append((m.start(), m.end(), [_to_year(m.group(1))]))
    for _, _, ys in sorted(spans, key=lambda s: s[0]):
        for y in ys:
            add(y)
    return years


def parse_question_years(text: str) -> list[int]:
    """Like parse_fiscal_years, but also accepts bare years in questions ("revenue in 2025")."""
    years = parse_fiscal_years(text)
    if years:
        return years
    return [int(y) for y in dict.fromkeys(_BARE_YEAR_RE.findall(text))]


def fy_label(year: int) -> str:
    """2025 -> 'FY25'."""
    return f"FY{str(year)[-2:]}"
