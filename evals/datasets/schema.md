# Golden dataset schema

One JSON object per line (`*.jsonl`). Only **human-verified** items belong in a golden file
(`build_golden.py` drafts candidates → `review.py` accepts/edits/rejects them).

| Field | Type | Meaning |
|---|---|---|
| `id` | str | Stable id, e.g. `smoke-08`, `india-042` |
| `question` | str | The question exactly as a user would ask it |
| `answer` | number \| list[number] \| str \| null | Gold answer. Numbers in `unit`. Lists for trends/comparisons (in the order the question names them). Text for explanations. `null` for refusals |
| `answer_type` | `number` \| `text` \| `refusal` | How the answer is scored |
| `unit` | str \| null | `INR crore`, `INR`, `%`, `x`, `USD million` ... |
| `company` | list[str] | Tickers involved |
| `fiscal_year` | list[int] | Fiscal years involved (2025 = FY2024-25) |
| `gold_pages` | list[{ticker, fiscal_year, page}] | Pages (of the report for that ticker/year) that contain the evidence |
| `question_type` | `lookup` \| `calculation` \| `comparison` \| `explanation` \| `out_of_scope` | For per-type breakdowns |
| `must_include` | list[str] | Text answers: key phrases a correct explanation mentions (case-insensitive) |
| `refusal_kind` | `advice` \| `no_data` \| `out_of_scope` \| null | Why a refusal is correct |
| `notes` | str | Free text (e.g. how the gold answer was computed) |

## Scoring (code, no LLM)
- **Numeric accuracy**: every gold number matched within ±1% by a number in the answer's claims (unit-normalised).
- **Citation accuracy**: share of answer citations whose (ticker, fiscal_year, page) is in `gold_pages`.
- **Retrieval Hit@5 / MRR**: is a gold page among the top-5 retrieved pages / reciprocal rank of the first one.
- **Refusal accuracy**: refusal items must be refused; non-refusal items must not be.
- **Text answers**: share of `must_include` phrases present, and LLM-judge faithfulness + quality in full runs.
