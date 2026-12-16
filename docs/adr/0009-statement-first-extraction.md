# 0009: Read figures from the primary statements, and check them row by row

**Status:** accepted · 2026-12-17 (refines [ADR 0002](0002-offline-ingestion.md) and
[ADR 0003](0003-deterministic-verifier.md))

## Context
The first real reports (Infosys, HDFC Bank and Maruti Suzuki FY25: 1,195 pages in all) broke assumptions that
the fixture PDFs never tested:

- The same metric appears many times: highlights pages, the board's report, notes, five-year summaries and the
  statements. Infosys's "Net profit" on a highlights page was a US$ million figure (3,158), and a board's-report
  "Net profit margin (%)" row was read as profit.
- Units differ by statement and company: ₹ crore (Infosys), ₹ million (Maruti), ₹ '000 (HDFC Bank).
- Maruti prints two statements side by side on one page; HDFC Bank's P&L has no "net interest income" line.
- Every statement prints the prior year next to the current one, so a wrong-year figure is always "on the page".

The extractor took the first plausible line anywhere in the document, and the verifier accepted any number
printed anywhere on a cited page.

## Decision
- **Statement first.** Pages are classified by their title (balance sheet, statement of profit and loss, cash
  flows, with scope: standalone or consolidated). Each base metric has a home statement, and figures come only
  from statement pages of that kind. A bare "Balance Sheet" is standalone when the report also has consolidated
  statements, and consolidated otherwise. The unit is inherited per (statement, scope).
- **Highlights only fill gaps.** Pages outside the statements may add only off-statement metrics (EBITDA,
  operating profit) or a scope the statements don't cover, and only when they state both unit and scope. Such rows
  are stored at medium confidence with a note.
- **Derived rows carry their parts.** Bank NII is stored as `interest earned - interest expended` with both raw
  values. The verifier accepts it only when each part is printed on the page and the signed parts give the value.
- **Same row, other column = contradiction.** When a claim cites a fact, a number that sits in that fact's
  printed row but isn't the fact's value is the other column (usually the prior year). It fails, even if a cited
  text chunk of the same page contains it. Narrative numbers on fact pages must equal a cited fact, a calculation
  result or one of its inputs. Free page-text matching remains only for evidence chunks.
- Documents with no recognised statement pages (fixtures, US 10-Ks) keep the old whole-document extraction.

## Consequences
- On the three reports, every stored raw value appears on its cited page, and PAT, EPS and revenue match the
  published figures for both scopes. Extraction takes under a second per report.
- Fewer rows than before (118): a missing figure sends the agent to text search, which beats a wrong one.
- The verifier rejected a real wrong-year answer (Maruti PAT stated as ₹134,882 million, the FY24 column) that
  it had previously passed. The cost is that an answer citing the right fact but writing the comparative-year
  figure from the same row is marked partial, which is the intended outcome.
- Remaining limit: a number matched only through an evidence chunk (no fact cited) is still checked only for
  presence on the page, not for its meaning.
