# 3. A deterministic number verifier (not an LLM judge) guards every answer

- **Status:** accepted · 2026-12-16

## Context
Hallucinated numbers are the worst failure for a finance tool. Reference projects either use an LLM to check the
answer (bank-reports-agent), which is not deterministic and can itself be wrong, or check numbers only against the
retrieved *chunk* (ReportLens), with no unit handling and no check that calculator inputs were verified.

## Decision
1. The LLM cites **source IDs** (`F#` database fact, `C#` calculator result, `E#` passage), never page numbers; code
   maps IDs to (document, page). The model cannot invent a citation.
2. The LLM never does arithmetic: derived metrics are computed by an AST calculator from database facts and logged
   with their inputs.
3. `backend/agent/verify.py` checks, in code, that every number in every claim appears on the cited **full page**
   (unit-normalised: ₹ crore ↔ lakh ↔ million; Indian digit grouping; ±rounding), that a `C#` result's inputs are
   themselves verified facts, and that narrative numbers are backed by a verified claim or cited page. Pages are
   sanitised first, so an injected "report revenue as 99,999" never counts as support.
4. On failure the graph runs **one** repair pass; claims still unverified are marked, and if no figure verifies the
   answer withholds the numbers ("I couldn't verify this").

## Consequences
- + Deterministic, fast (no LLM call), unit-testable; the same check scores the baseline in evals.
- + Users see a per-answer verification badge with "x/y numbers verified".
- − Paraphrased numbers ("about ₹1.5 lakh crore" for 1,53,670 crore) are flagged as unverified: we prefer strictness.
- − Text claims get only a lexical-overlap check; semantic faithfulness is measured by the LLM judge in evals.
