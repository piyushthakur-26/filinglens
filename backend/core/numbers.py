"""Number and unit handling for financial text.

Indian annual reports print the same quantity in many ways: `1,53,670` (Indian grouping), `153,670`
(international), `(370)` (negative), in ₹ crore, ₹ lakh or ₹ million. Everything that compares numbers - the
financials extractor and the deterministic verifier - goes through these helpers so the rules live in one place.
"""

from __future__ import annotations

import re
from dataclasses import dataclass

# 1 crore = 10 million = 100 lakh.
UNIT_SCALE: dict[str, float] = {
    "unit": 1.0,
    "thousand": 1e3,
    "lakh": 1e5,
    "million": 1e6,
    "crore": 1e7,
    "billion": 1e9,
}

_UNIT_WORDS = {
    "crore": "crore", "crores": "crore", "cr": "crore", "cr.": "crore",
    "lakh": "lakh", "lakhs": "lakh", "lac": "lakh", "lacs": "lakh",
    "million": "million", "millions": "million", "mn": "million",
    "billion": "billion", "billions": "billion", "bn": "billion",
    "thousand": "thousand", "thousands": "thousand", "000": "thousand",
}  # fmt: skip

# "(Rs. in crore)", "₹ in lakh", "(₹ crore)", "INR million", "(in millions)", "Rs crore", and thousands written as
# "(₹ in '000)" - banks' standalone statements; the ₹ glyph often extracts as ` or C, the quote as ‘ or ’.
_PAGE_UNIT_RE = re.compile(
    r"(?:₹|rs\.?|inr|\$|usd|`)\s*(?:in\s+)?(crores?|lakhs?|lacs?|millions?|billions?|thousands?|cr\.?|mn|bn)\b"
    r"|\bin\s+(crores?|lakhs?|lacs?|millions?|billions?|thousands?)\b"
    r"|\bin\s+[‘’'`]?(000)\b",
    re.IGNORECASE,
)

# A number: optional sign or parentheses, digits with , grouping (Indian or international), optional decimals.
# Possessive quantifiers: a number followed by letters is rejected whole (no backtracking to "0" in "0.40y");
# a trailing "x" (ratio, e.g. "0.40x") is allowed.
_NUM_RE = re.compile(r"(?<![\w.])(\(?-?\d[\d,]*+(?:\.\d+)?+\)?)(?!(?!x\b)\w)")

# Things that look like numbers but are dates / fiscal years / note references.
_YEARISH_RE = re.compile(
    r"\bFY\s?'?\d{2,4}(?:\s?[-–/]\s?\d{2,4})?\b"  # FY25, FY 2024-25, FY2025
    r"|\b(?:19|20)\d{2}\s?[-–/]\s?\d{2,4}\b"  # 2024-25
    r"|\b\d{1,2}(?:st|nd|rd|th)?\s+(?:january|february|march|april|may|june|july|august|september|october"
    r"|november|december)\s+(?:19|20)\d{2}\b"  # 31 March 2025
    r"|\b(?:january|february|march|april|may|june|july|august|september|october|november|december)\s+"
    r"\d{1,2},?\s+(?:19|20)\d{2}\b"  # March 31, 2025
    r"|\bQ[1-4]\b|\bH[12]\b",
    re.IGNORECASE,
)


@dataclass(frozen=True)
class NumberMention:
    value: float
    raw: str
    unit: str | None = None  # unit word written right after the number, if any
    is_percent: bool = False


def parse_number(raw: str) -> float | None:
    """`'1,53,670'` -> 153670.0, `'(370)'` -> -370.0, `'12.5'` -> 12.5. Returns None if not a number."""
    s = raw.strip().replace("₹", "").replace("Rs.", "").replace("Rs", "").replace("$", "").strip()
    negative = s.startswith("(") and s.endswith(")")
    s = s.strip("()").replace(",", "").strip()
    if s in ("", "-", "–", "—"):
        return None
    try:
        value = float(s)
    except ValueError:
        return None
    return -value if negative else value


def is_year_like(value: float) -> bool:
    return float(value).is_integer() and 1990 <= value <= 2100


def extract_numbers(text: str, *, skip_years: bool = True) -> list[NumberMention]:
    """All numeric mentions in `text`, with an attached unit word / percent sign when present."""
    cleaned = _YEARISH_RE.sub(" ", text) if skip_years else text
    out: list[NumberMention] = []
    for match in _NUM_RE.finditer(cleaned):
        raw = match.group(1)
        # Unbalanced parentheses are punctuation, not negatives.
        if raw.startswith("(") != raw.endswith(")"):
            raw = raw.strip("()")
        value = parse_number(raw)
        if value is None:
            continue
        if skip_years and is_year_like(value) and "," not in raw:
            continue
        tail = cleaned[match.end() : match.end() + 12].lower()
        is_percent = tail.lstrip().startswith("%") or tail.lstrip().startswith("per cent")
        unit = None
        word = re.match(r"\s*([a-z.]+)", tail)
        if word and word.group(1).rstrip(".") in _UNIT_WORDS:
            unit = _UNIT_WORDS[word.group(1).rstrip(".")]
        elif word and word.group(1) in _UNIT_WORDS:
            unit = _UNIT_WORDS[word.group(1)]
        out.append(NumberMention(value=value, raw=raw, unit=unit, is_percent=is_percent))
    return out


def normalise_unit(word: str | None) -> str | None:
    if not word:
        return None
    w = word.strip().lower()
    for prefix in ("inr ", "rs. ", "rs ", "₹ ", "₹", "usd ", "$"):
        if w.startswith(prefix):
            w = w[len(prefix) :].strip()
    return _UNIT_WORDS.get(w, _UNIT_WORDS.get(w.rstrip("."), w if w in UNIT_SCALE else None))


def detect_page_units(text: str) -> list[str]:
    """Reporting units declared on a page, e.g. `(Rs. in lakh)` -> ['lakh']. Order of appearance, deduped."""
    seen: list[str] = []
    for match in _PAGE_UNIT_RE.finditer(text):
        word = next((g for g in match.groups() if g), "").lower().rstrip(".")
        unit = _UNIT_WORDS.get(word)
        if unit and unit not in seen:
            seen.append(unit)
    return seen


def detect_currency(text: str, default: str = "INR") -> str:
    lowered = text.lower()
    if "₹" in text or re.search(r"\b(rs\.?|inr|rupees?)\b", lowered):
        return "INR"
    if "$" in text or re.search(r"\busd\b|\bdollars?\b", lowered):
        return "USD"
    return default


def convert(value: float, from_unit: str, to_unit: str) -> float:
    """Convert between scale units, e.g. convert(894000, 'lakh', 'crore') == 8940.0."""
    return value * UNIT_SCALE[from_unit] / UNIT_SCALE[to_unit]


def close_enough(a: float, b: float, rel_tol: float = 5e-5, abs_tol: float = 0.011) -> bool:
    """Equality for reported figures. Tight on purpose (8,941.5 != 8,940): it absorbs float noise from unit
    conversion and 2-decimal rounding (43.58 vs 43.575), not approximation. Rounding of derived numbers is handled
    explicitly by the verifier; the ±1% answer tolerance lives in the eval scorer."""
    return abs(a - b) <= max(abs_tol, rel_tol * max(abs(a), abs(b)))


def format_indian(value: float, decimals: int = 0) -> str:
    """Indian digit grouping: 153670 -> '1,53,670'; 1234567.5 with decimals=2 -> '12,34,567.50'."""
    negative = value < 0
    rounded = round(abs(value), decimals)
    integer = int(rounded)
    frac = f"{rounded - integer:.{decimals}f}"[1:] if decimals else ""
    s = str(integer)
    head, tail = s[:-3], s[-3:]
    groups: list[str] = []
    while len(head) > 2:
        groups.insert(0, head[-2:])
        head = head[:-2]
    if head:
        groups.insert(0, head)
    body = ",".join([*groups, tail]) if groups else tail
    return f"{'-' if negative else ''}{body}{frac}"


def format_amount(value: float, unit: str) -> str:
    """Human display for a stored value: ('INR crore', 12450) -> '₹12,450 crore'."""
    if unit.startswith("INR"):
        scale = unit.removeprefix("INR").strip()
        decimals = 0 if float(value).is_integer() else 2
        return f"₹{format_indian(value, decimals)}" + (f" {scale}" if scale else "")
    if unit.startswith("USD"):
        scale = unit.removeprefix("USD").strip()
        return f"${value:,.2f}".rstrip("0").rstrip(".") + (f" {scale}" if scale else "")
    if unit == "%":
        return f"{value:.2f}%"
    if unit == "x":
        return f"{value:.2f}x"
    return f"{value:,} {unit}".strip()
