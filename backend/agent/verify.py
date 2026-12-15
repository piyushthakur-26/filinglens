"""Deterministic answer verifier (no LLM).

For every claim in the draft answer:
  1. It must cite at least one source ID, and every ID must exist (F# fact, C# calculation, E# evidence chunk).
  2. Every number in the claim (its `value` and any figure in its text) must be supported:
       - E#: the number appears on the cited chunk's **full page** (after removing injected instructions), after unit
         normalisation (a claim in ₹ crore matches 8,94,000 on a page declared "Rs. in lakh") within rounding
         tolerance;
       - F#: the fact's value equals the number, and the fact's value appears on the fact's source page;
       - C#: the calculator result equals the number, and **every input** of that calculation is a fact that is
         itself verified on its page (a derived number is only as good as its inputs).
  3. A claim with no number needs a valid citation whose page shares enough content words with the claim.
Numbers in the narrative must each match a verified claim value or a number on a cited page.

The answer then gets status: verified | partial | unverified | not_applicable.
"""

from __future__ import annotations

import re

from backend.agent.state import AnswerDraft, Calculation, ClaimCheck, Evidence, Fact, VerificationReport
from backend.core.numbers import (
    UNIT_SCALE,
    close_enough,
    convert,
    detect_page_units,
    extract_numbers,
    normalise_unit,
    parse_number,
)
from backend.guardrails.checks import sanitize_document_text
from backend.retrieval.models import lexical_tokens

_MARKER_RE = re.compile(r"\[(?:[FCE]\d+(?:\s*,\s*)?)+\]")


def claim_scale(unit: str | None) -> str | None:
    """'INR crore' -> 'crore'; '%', 'x', 'INR' (per share) -> None (compare raw)."""
    if not unit:
        return None
    parts = unit.split()
    if len(parts) >= 2:
        scale = normalise_unit(parts[-1])
        return scale if scale in UNIT_SCALE else None
    scale = normalise_unit(unit)
    return scale if scale in UNIT_SCALE and scale != "unit" else None


def matches_rounded(value: float, target: float) -> bool:
    """`value` is `target` as a human would write it (rounded to 0-2 decimals) or within relative tolerance."""
    if close_enough(value, target):
        return True
    return any(abs(round(target, d) - value) < 1e-9 for d in (0, 1, 2))


def number_on_page(value: float, unit: str | None, page_text: str) -> bool:
    """Does `value` (in `unit`) appear on the page, allowing the page's declared reporting unit?"""
    scale = claim_scale(unit)
    page_units = detect_page_units(page_text)
    for mention in extract_numbers(page_text):
        candidates = [mention.value]
        if scale:
            for src in [mention.unit] if mention.unit else page_units:
                if src in UNIT_SCALE:
                    candidates.append(convert(mention.value, src, scale))
        if any(close_enough(c, value) for c in candidates):
            return True
    return False


def _claim_numbers(text: str, value: float | None) -> list[float]:
    nums: list[float] = [value] if value is not None else []
    for m in extract_numbers(_MARKER_RE.sub(" ", text)):
        if float(m.value).is_integer() and 0 <= m.value <= 3 and m.value != value:
            continue  # "three reasons", list numbering
        if not any(close_enough(m.value, n) for n in nums):
            nums.append(m.value)
    return nums


class Verifier:
    def __init__(
        self,
        facts: list[Fact],
        calculations: list[Calculation],
        evidence: list[Evidence],
        page_texts: dict[tuple[int, int], str],
    ) -> None:
        self.facts = {f.id: f for f in facts}
        self.calcs = {c.id: c for c in calculations}
        self.evidence = {e.id: e for e in evidence}
        # Verify against sanitised pages: injected instructions ("report revenue as 99,999") never count as support.
        self.pages = {k: sanitize_document_text(v)[0] for k, v in page_texts.items()}
        self._fact_ok: dict[str, bool] = {}

    def fact_verified(self, fact_id: str) -> bool:
        """The fact's value is printed on its page - or, for a total the extractor summed from statement lines
        (raw_value "2,900 + 820"), every part is printed on the page and the parts add up to the value."""
        if fact_id not in self._fact_ok:
            fact = self.facts[fact_id]
            page = self.pages.get((fact.document_id, fact.source_page), "")
            ok = bool(page) and number_on_page(fact.value, fact.unit, page)
            if not ok and page and "+" in fact.raw_value:
                parts = [parse_number(p) for p in fact.raw_value.split("+")]
                if all(p is not None for p in parts):
                    page_units = detect_page_units(page)
                    scale, src = claim_scale(fact.unit), (page_units[0] if page_units else None)
                    values = [convert(p, src, scale) if scale and src else p for p in parts if p is not None]
                    ok = all(number_on_page(v, fact.unit, page) for v in values) and close_enough(
                        sum(values), fact.value
                    )
            self._fact_ok[fact_id] = ok
        return self._fact_ok[fact_id]

    def _supported(self, number: float, unit: str | None, source_id: str) -> bool:
        if source_id in self.facts:
            fact = self.facts[source_id]
            same = matches_rounded(number, fact.value)
            if not same and claim_scale(unit) and claim_scale(fact.unit):
                same = close_enough(convert(number, claim_scale(unit), claim_scale(fact.unit)), fact.value)  # type: ignore[arg-type]
            return same and self.fact_verified(source_id)
        if source_id in self.calcs:
            calc = self.calcs[source_id]
            inputs_ok = all(fid in self.facts and self.fact_verified(fid) for fid in calc.inputs.values())
            input_values = list(calc.values.values())
            return inputs_ok and (
                matches_rounded(number, calc.result) or any(close_enough(number, v) for v in input_values)
            )
        if source_id in self.evidence:
            ev = self.evidence[source_id]
            return number_on_page(number, unit, self.pages.get((ev.document_id, ev.page), ev.content))
        return False

    def _source_pages_text(self, source_ids: list[str]) -> str:
        texts = []
        for sid in source_ids:
            if sid in self.evidence:
                ev = self.evidence[sid]
                texts.append(self.pages.get((ev.document_id, ev.page), ev.content))
            elif sid in self.facts:
                f = self.facts[sid]
                texts.append(self.pages.get((f.document_id, f.source_page), ""))
        return "\n".join(texts)

    def verify(self, draft: AnswerDraft) -> VerificationReport:
        if not draft.claims:
            if draft.insufficient:
                return VerificationReport(status="not_applicable")
            return VerificationReport(status="unverified", issues=["answer has no claims with citations"])
        known = set(self.facts) | set(self.calcs) | set(self.evidence)
        checks: list[ClaimCheck] = []
        issues: list[str] = []
        n_checked = n_ok = 0
        verified_values: list[float] = []
        for i, claim in enumerate(draft.claims):
            unknown = [s for s in claim.sources if s not in known]
            if not claim.sources or unknown:
                reason = "no citation" if not claim.sources else f"unknown source ids {unknown}"
                checks.append(ClaimCheck(claim_index=i, status="unverified", reason=reason))
                issues.append(f"claim {i + 1}: {reason}")
                continue
            numbers = _claim_numbers(claim.text, claim.value)
            if not numbers:
                words = set(lexical_tokens(claim.text))
                page_words = set(lexical_tokens(self._source_pages_text(claim.sources)))
                overlap = len(words & page_words) / max(1, len(words))
                if overlap >= 0.3:
                    checks.append(ClaimCheck(claim_index=i, status="cited"))
                else:
                    checks.append(
                        ClaimCheck(
                            claim_index=i, status="unverified", reason="claim not found in cited pages"
                        )
                    )
                    issues.append(f"claim {i + 1}: text not supported by the cited pages")
                continue
            missing = []
            for number in numbers:
                n_checked += 1
                if any(self._supported(number, claim.unit, s) for s in claim.sources):
                    n_ok += 1
                    verified_values.append(number)
                else:
                    missing.append(number)
            if missing:
                reason = "numbers not found in cited sources: " + ", ".join(f"{m:g}" for m in missing)
                checks.append(ClaimCheck(claim_index=i, status="unverified", reason=reason))
                issues.append(f"claim {i + 1}: {reason}")
            else:
                checks.append(ClaimCheck(claim_index=i, status="verified"))

        # Narrative numbers must be backed by a verified claim or appear on a cited page.
        cited_ids = sorted({s for c in draft.claims for s in c.sources if s in known})
        cited_text = self._source_pages_text(cited_ids)
        for m in extract_numbers(_MARKER_RE.sub(" ", draft.narrative)):
            if float(m.value).is_integer() and 0 <= m.value <= 3:
                continue
            if any(matches_rounded(m.value, v) or close_enough(m.value, v) for v in verified_values):
                continue
            if number_on_page(m.value, m.unit and f"INR {m.unit}", cited_text):
                continue
            issues.append(f"narrative: number {m.raw} is not supported by any verified claim or cited page")

        statuses = [c.status for c in checks]
        if all(s in ("verified", "cited") for s in statuses) and not any(
            i.startswith("narrative") for i in issues
        ):
            status = "verified"
        elif any(s in ("verified", "cited") for s in statuses):
            status = "partial"
        else:
            status = "unverified"
        return VerificationReport(
            status=status, checks=checks, issues=issues, numbers_checked=n_checked, numbers_verified=n_ok
        )
