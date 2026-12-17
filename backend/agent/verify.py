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


_TERM_SEP = re.compile(r"\s+([+-])\s+")


def _signed_terms(raw_value: str) -> list[tuple[int, float]]:
    """Split a combined raw value ("a + b", "a - b") into signed numbers; [] if any part isn't a number."""
    pieces = _TERM_SEP.split(raw_value.strip())
    terms: list[tuple[int, float]] = []
    sign = 1
    for i, piece in enumerate(pieces):
        if i % 2:
            sign = -1 if piece == "-" else 1
            continue
        value = parse_number(piece)
        if value is None:
            return []
        terms.append((sign, value))
    return terms


def _wrong_column_hint(number: float, fact: Fact) -> str:
    """Tell the repair step what the number really is and what to state instead."""
    return (
        f"{number:g} is another column (another year) of the row printed for {fact.id}, not its "
        f"FY{fact.fiscal_year % 100} figure; state {fact.id} = {fact.value:g} {fact.unit} instead"
    )


def _same_figure(number: float, unit: str | None, value: float, scale: str | None) -> bool:
    """`number` (as written, e.g. 134,882 'million') is `value` (in `scale`, e.g. crore).

    When both units are known and differ, only the converted number counts: "152,913 million" is not
    ₹152,913 crore, even though the digits match.
    """
    if unit and scale and unit in UNIT_SCALE and scale in UNIT_SCALE and unit != scale:
        return matches_rounded(convert(number, unit, scale), value)
    return matches_rounded(number, value) or close_enough(number, value)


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
        """The fact's value is printed on its page - or, for a figure the extractor combined from statement lines
        (raw_value "2,900 + 820", or a bank's "interest earned - interest expended"), every part is printed on
        the page and the signed parts add up to the value."""
        if fact_id not in self._fact_ok:
            fact = self.facts[fact_id]
            page = self.pages.get((fact.document_id, fact.source_page), "")
            ok = bool(page) and number_on_page(fact.value, fact.unit, page)
            terms = _signed_terms(fact.raw_value or "")
            if not ok and page and len(terms) > 1:
                page_units = detect_page_units(page)
                scale, src = claim_scale(fact.unit), (page_units[0] if page_units else None)
                values = [(sign, convert(v, src, scale) if scale and src else v) for sign, v in terms]
                ok = all(number_on_page(v, fact.unit, page) for _, v in values) and close_enough(
                    sum(sign * v for sign, v in values), fact.value
                )
            self._fact_ok[fact_id] = ok
        return self._fact_ok[fact_id]

    def _supported(self, number: float, unit: str | None, source_id: str) -> bool:
        if source_id in self.facts:
            fact = self.facts[source_id]
            same = _same_figure(number, claim_scale(unit), fact.value, claim_scale(fact.unit))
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

    def _other_column_of_a_fact_row(self, number: float, unit: str | None) -> Fact | None:
        """`number` sits in the printed row of a fact the agent fetched but is none of the fetched facts: it is
        that row's other column (usually the prior year). Statement pages print both years, so such a number is
        never backed by "it's on the page", whichever source (fact or text chunk of that page) the claim cites."""
        facts = list(self.facts.values())
        for f in facts:
            printed = parse_number(f.raw_value or "")
            if _same_figure(number, claim_scale(unit), f.value, claim_scale(f.unit)) or (
                printed is not None and close_enough(number, printed)
            ):
                return None
        for fact in facts:
            raw = (fact.raw_value or "").strip()
            page = self.pages.get((fact.document_id, fact.source_page), "")
            if not raw or not page or _TERM_SEP.search(raw):
                continue
            lines = page.splitlines()
            rows = [ln for ln in lines if raw in ln]
            units = [ln for ln in lines if detect_page_units(ln)]
            if rows and number_on_page(number, unit, "\n".join(units + rows)):
                return fact
        return None

    def _cited_values(self, source_ids: list[str]) -> list[tuple[float, str | None]]:
        """(value, scale unit) of each verified cited fact, and each cited calculation's result and inputs."""
        out: list[tuple[float, str | None]] = []
        for sid in source_ids:
            if sid in self.facts and self.fact_verified(sid):
                fact = self.facts[sid]
                out.append((fact.value, claim_scale(fact.unit)))
            elif sid in self.calcs:
                calc = self.calcs[sid]
                if all(fid in self.facts and self.fact_verified(fid) for fid in calc.inputs.values()):
                    out.append((calc.result, None))
                    for name, fid in calc.inputs.items():
                        if name in calc.values:
                            out.append((calc.values[name], claim_scale(self.facts[fid].unit)))
        return out

    def _source_pages_text(self, source_ids: list[str]) -> str:
        texts = []
        for sid in source_ids:
            if sid in self.evidence:
                ev = self.evidence[sid]
                texts.append(self.pages.get((ev.document_id, ev.page), ev.content))
            elif sid in self.facts:
                f = self.facts[sid]
                texts.append(self.pages.get((f.document_id, f.source_page), ""))
            elif sid in self.calcs:
                # A calculation has no page: its text is what it computed and the pages of its inputs, so a
                # comparison like "Infosys's margin is higher than Maruti's" [C1][C2] can be checked.
                calc = self.calcs[sid]
                texts.append(f"{calc.company} {calc.metric.replace('_', ' ')}")
                texts.append(self._source_pages_text([f for f in calc.inputs.values() if f in self.facts]))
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
        verified_values: list[tuple[float, str | None]] = []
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
            wrong_column: list[str] = []
            for number in numbers:
                n_checked += 1
                if clash := self._other_column_of_a_fact_row(number, claim.unit):
                    missing.append(number)
                    wrong_column.append(_wrong_column_hint(number, clash))
                elif any(self._supported(number, claim.unit, s) for s in claim.sources):
                    n_ok += 1
                    verified_values.append((number, claim_scale(claim.unit)))
                else:
                    missing.append(number)
            if missing:
                reason = "numbers not found in cited sources: " + ", ".join(f"{m:g}" for m in missing)
                if wrong_column:
                    reason += " (" + "; ".join(wrong_column) + ")"
                checks.append(ClaimCheck(claim_index=i, status="unverified", reason=reason))
                issues.append(f"claim {i + 1}: {reason}")
            else:
                checks.append(ClaimCheck(claim_index=i, status="verified"))

        # Narrative numbers must be backed by a verified claim, by a cited fact or calculation (its value, result
        # or inputs), or appear on a cited *evidence* page. A statement page cited for a fact also prints the
        # prior year and dozens of other lines, so "somewhere on that page" is not evidence for a number.
        cited_ids = sorted({s for c in draft.claims for s in c.sources if s in known})
        cited_text = self._source_pages_text([s for s in cited_ids if s in self.evidence])
        backing = self._cited_values(cited_ids)
        for m in extract_numbers(_MARKER_RE.sub(" ", draft.narrative)):
            if float(m.value).is_integer() and 0 <= m.value <= 3:
                continue
            if any(_same_figure(m.value, m.unit, value, scale) for value, scale in verified_values + backing):
                continue
            unit = m.unit and f"INR {m.unit}"
            if clash := self._other_column_of_a_fact_row(m.value, unit):
                issues.append(f"narrative: number {m.raw} is wrong: {_wrong_column_hint(m.value, clash)}")
                continue
            if cited_text and number_on_page(m.value, unit, cited_text):
                continue
            issues.append(f"narrative: number {m.raw} is not supported by any verified claim or cited source")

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
