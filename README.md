<p align="center">
  <img src="frontend/src/app/icon.svg" width="56" height="56" alt="" />
</p>

<h1 align="center">FilingLens</h1>

<p align="center">
  <b>Ask Indian annual reports in plain English. Get answers with page-level citations, where every number has been checked against its source. When the reports don't say, it says it doesn't know.</b>
</p>

<p align="center">
  <a href="https://github.com/piyushthakur-26/filinglens/actions/workflows/ci.yml"><img alt="CI" src="https://github.com/piyushthakur-26/filinglens/actions/workflows/ci.yml/badge.svg" /></a>
  <a href="https://github.com/piyushthakur-26/filinglens/actions/workflows/evals.yml"><img alt="Evals" src="https://github.com/piyushthakur-26/filinglens/actions/workflows/evals.yml/badge.svg" /></a>
  <img alt="License: MIT" src="https://img.shields.io/badge/license-MIT-green" />
  <img alt="Python 3.12" src="https://img.shields.io/badge/python-3.12-3776AB?logo=python&logoColor=white" />
  <img alt="Next.js 16" src="https://img.shields.io/badge/Next.js-16-000?logo=nextdotjs" />
  <img alt="LangGraph" src="https://img.shields.io/badge/agent-LangGraph-1C3C3C" />
  <img alt="Tests" src="https://img.shields.io/badge/tests-212%20passed-brightgreen" />
  <img alt="Coverage" src="https://img.shields.io/badge/coverage-92%25-brightgreen" />
  <img alt="Lighthouse" src="https://img.shields.io/badge/Lighthouse-98%E2%80%93100-brightgreen" />
</p>

<p align="center">
  <a href="https://filinglens-gamma.vercel.app"><b>Live demo</b></a> ·
  <a href="docs/screenshots/filinglens-walkthrough.mp4"><b>Video walkthrough</b></a> ·
  <a href="https://filinglens-api-3qxn.onrender.com/docs">API docs</a> ·
  <a href="evals/results/LATEST.md">Eval results</a> ·
  <a href="docs/adr/">Design decisions</a> ·
  <a href="docs/lessons.md">Engineering log</a>
</p>

<p align="center"><sub>Runs on free tiers: the example questions are cached and answer instantly; a new question takes
~30–80 s on the free 0.1-CPU API host.</sub></p>

<p align="center">
  <img src="docs/screenshots/demo.gif" alt="Asking FilingLens to compare Infosys and Maruti Suzuki net profit margin for FY25: the answer arrives with a verified-numbers badge, citation chips and a chart, and a citation opens the annual-report page with the figures highlighted" width="900" />
</p>

> **Research tool, not investment advice.** FilingLens answers only from companies' published annual reports and
> refuses buy/sell questions.

---

## Why FilingLens

Retail investors, students and analysts read Indian annual reports: 200–400 page PDFs, figures in ₹ crore *or*
lakh *or* million, and the same metric labelled five different ways. General chatbots answer quickly, but they
make up figures, do arithmetic wrong and cite pages that don't exist. In finance, **a confident wrong number is
worse than no answer.**

FilingLens is built around that one rule:

- **The LLM never produces a number on its own.** Figures come from a structured `financials` table (queried
  through a read-only, allow-listed SQL tool) or from retrieved report text. All maths runs in a calculator tool.
- **Every number is verified in code** against the page it cites, with crore/lakh/million normalisation and
  Indian digit grouping (`1,78,650`). Anything that can't be verified is fixed or removed, or the answer says so.
- **Every claim has a page-level citation** that opens the report at that page, with the figures highlighted.
- **It says "I don't know"** when a company, year or metric isn't in the reports, instead of guessing.

## Features

| | |
|---|---|
| **Hybrid retrieval** | pgvector (HNSW) + Postgres full-text search, fused with RRF in **one SQL statement**, then a cross-encoder reranker. Metadata filters (company, year) are `WHERE` clauses. |
| **Agentic loop** | LangGraph state machine: plan → tools → grade evidence → rewrite the query if evidence is thin (bounded) → answer → verify → repair. |
| **Tools, not guesses** | `query_financials` (parameterised, read-only DB role, 3 s timeout), `search_documents`, and an AST-safe `calculator`. |
| **Deterministic verifier** | Checks every figure against the cited page's sanitised text; summed totals must have every part printed; derived numbers count only if their inputs verified. |
| **Guardrails** | Refuses investment advice; strips prompt-injection text inside reports; input limits, per-IP rate limits, a daily request/cost budget and an answer cache. |
| **Multi-turn** | "And what about FY24?" keeps context (LangGraph Postgres checkpointer). |
| **Evals in CI** | Golden questions scored by code (numeric accuracy, citation precision, Hit@5, refusals, *confidently wrong*), plus an LLM judge for faithfulness. A pull request fails if a key metric drops > 5 points. |
| **Observability** | Langfuse traces of every node, tool call and LLM generation (tokens, cost, latency); JSON logs with request IDs. |
| **MCP server** | `ask_filings` and `list_companies` tools, so any MCP client (Cursor, VS Code, desktop assistants) can query the reports. |
| **Research UI** | Next.js app with a live step timeline, citation chips, a PDF/page viewer with highlights, charts, history, dark/light and mobile layouts. Lighthouse 98–100 on every page (mobile and desktop). |

## Architecture

```mermaid
flowchart LR
  subgraph Offline["Ingestion (offline, once per report)"]
    PDF["Annual-report PDFs<br/>(downloaded by hand)"] --> Parse["Parse<br/>pdfplumber · Docling optional"]
    Parse --> Chunk["Chunk + embed<br/>tables kept whole"]
    Parse --> Fin["Extract financials<br/>line-based, no guessing"]
  end
  Chunk --> DB[("Postgres + pgvector<br/>pages · chunks · financials")]
  Fin --> DB

  User(["User"]) --> Web["Next.js<br/>(Vercel)"]
  Web -- "SSE" --> API["FastAPI<br/>(Render, Docker)"]
  API --> Agent["LangGraph agent"]
  Agent --> SQL["query_financials<br/>read-only role"]
  Agent --> Search["search_documents<br/>vector + FTS → RRF → rerank"]
  Agent --> Calc["calculator"]
  SQL --> DB
  Search --> DB
  Agent --> LLM["LLMProvider<br/>Gemini → Groq · FakeLLM offline"]
  Agent -. traces .-> LF["Langfuse"]
```

## How the agent works

```mermaid
flowchart LR
  S((start)) --> G[input_guard] --> U[understand] --> P[plan] --> A[act] --> E[grade_evidence]
  E -- thin evidence --> R[rewrite_query] --> A
  E -- enough --> N[answer] --> V[verify]
  V -- unverified claims --> F[repair] --> V
  V -- ok --> Z[finalize] --> X((end))
  G -- advice / abuse --> Z
  U -- no reports for it --> Z
```

1. **input_guard**: refuses advice ("should I buy…?"), empty or oversized input, and abuse.
2. **understand**: a rule-based pre-pass finds companies, fiscal years (`FY25`, `2024-25`) and metrics. The LLM
   refines it. Unknown companies or years end here with "I don't have that report".
3. **plan / act**: sub-questions are run with the right tool: SQL for reported figures, document search for
   explanations, the calculator for margins, growth and ratios.
4. **grade_evidence → rewrite_query**: if the evidence is thin, the query is rewritten into annual-report wording
   (at most 2 times).
5. **answer**: the LLM writes claims that reference **source IDs** (`F1` fact, `C1` calculation, `E1` passage),
   never page numbers. The system maps IDs to pages, so a citation can't be invented.
6. **verify → repair**: each number must appear on its cited page. Unverified claims are repaired or dropped. If
   nothing verifies, the figures are withheld and the user is told why.

## Results

**Real annual reports.** 25 hand-checked questions on the FY25 annual reports of Infosys, HDFC Bank and Maruti
Suzuki (1,195 pages), answered live by Gemini 3.5 Flash-Lite (Groq fallback) on free tiers
([`evals/datasets/india_golden.jsonl`](evals/datasets/india_golden.jsonl),
[run](evals/results/2026-12-17_india_agent_full.json)):

| Accuracy | Confidently wrong ↓ | Numeric ±1% | Citation precision | Hit@5 | Faithfulness (judge) | p50 / p95 latency |
|---:|---:|---:|---:|---:|---:|---:|
| **92%** (23/25) | **0%** | 95% | 94% | 91% | 95% | 7.7 s / 20.1 s (laptop) |

By type: lookups 13/14, calculations 4/4, comparisons 2/2, explanations 2/3, refusals 2/2. Every answer it gave
was verified against its cited pages. The two misses were honest non-answers, not wrong ones. One was an LLM
outage (every free-tier provider was rate-limited at that moment). In the other, retrieval missed Infosys's
large-deal TCV, which is printed only in an infographic whose extracted text is jumbled.

An earlier run scored 25/25 and was **wrong**. One answer gave Maruti's FY24 profit as FY25's: the number was
"on the cited page" (in the prior-year column), so the verifier passed it, and only the LLM judge noticed. Fixing
that (see below) is worth more than the extra two points.

> The tables below are from the **fixture corpus** (two fictional companies, 17 questions) with the offline
> FakeLLM: what CI runs on every push. They isolate what each *component* adds, not model quality.

**Pipeline ablation: one component added at a time** (`make ablation`; full tables in [`evals/results/`](evals/results/))

| Configuration | Accuracy | Confidently wrong ↓ | Citation precision | Hit@5 |
|---|---:|---:|---:|---:|
| Naive RAG (vector top-6, one LLM call) | 17.6% | 73.3% | 28.6% | 73.3% |
| + hybrid search (vector + FTS, RRF) | 11.8% | 80.0% | 28.6% | 93.3% |
| + reranker | 35.3% | 60.0% | 78.6% | 100% |
| + agent loop (plan, filters, grade, rewrite) | 47.1% | 53.3% | 78.6% | 100% |
| + SQL tool + calculator | 100% | 0.0% | 100% | 100% |
| **+ verifier & repair (FilingLens)** | **100%** | **0.0%** | **100%** | **100%** |

**Same ablation with 40% of drafted answers corrupted** (a figure inflated by 8%, as an LLM might do). This is the
failure the verifier exists to catch:

| Configuration | Accuracy | Confidently wrong ↓ | Faithfulness |
|---|---:|---:|---:|
| + SQL tool + calculator | 88.2% | **13.3%** | 86.7% |
| **+ verifier & repair (FilingLens)** | 88.2% | **0.0%** | **100%** |

The verifier turns every corrupted answer from *confidently wrong* into an honest "I couldn't verify these
figures".

**Retrieval** on the same corpus with the real ONNX models (bge-small + MiniLM cross-encoder): hybrid RRF reaches
Hit@5 0.93 / MRR 0.81, and the reranker *lowered* MRR to 0.69 on financial tables (see below). The production
default will be chosen on the real India golden set.

## What broke and how I fixed it

The full log is in [`docs/lessons.md`](docs/lessons.md). Highlights:

- **The extractor put numbers in the wrong years on a real 10-K.** Fixtures I designed were too clean. On AMD's
  10-K, pdfplumber detected year headers *outside* tables, and `$` signs shifted columns. I rewrote the extractor to
  parse page text line by line and skip pages without a year header. A missing value (the agent falls back to
  search) beats a wrong one.
- **The verifier looked useless in the first ablation (+0 points).** The offline model never makes up numbers, so
  there was nothing to catch. I added deterministic hallucination injection and a *confidently wrong* metric.
  Then I found the injection was keyed on the prompt text, so each config corrupted *different* questions. Keyed on
  the question, the comparison is fair: 13.3% → 0% confidently wrong.
- **A prompt injection survived because of "Rs."** The sanitiser split sentences at "Rs.", removed the
  instruction but kept "99,999 crore", which the verifier could then have "found on the page". Sentence boundaries
  are now currency-aware, and numbers are verified against the *sanitised* page.
- **Correct debt-to-equity answers failed verification.** Total debt is a sum (2,900 + 820), so 3,720 never
  appears on the page. Facts now carry their parts, and the verifier accepts a sum only when every part is printed
  and they add up.
- **Real reports broke the extractor seven ways.** Infosys's profit came out as a US$ highlights figure, HDFC
  Bank's figures were 10,000× too big (its statements are in ₹ '000), Maruti's side-by-side statements were
  interleaved, and a regex backtracked for minutes on one long line. Figures now come only from the primary
  statements, found by title, with scope and unit per statement (ADR 0009). Every stored value now matches the
  published one.
- **A wrong-year answer passed verification.** On side-by-side pages, table detection took the FY25 column as a
  "table" and left FY24 in the prose, so a chunk read "For the Year Ended March 31, 2025 … Profit 134,882". That
  is the FY24 figure, and it was printed on the cited page. Those pages are now chunked per statement. The
  verifier also rejects any number from a fetched fact's row that isn't the fact (the other column), and tells
  the repair step which fact to use.
- **The reranker made retrieval worse** on financial tables: it prefers prose *about* revenue over the table
  *containing* it. It's now pluggable and will be chosen by measurement.

<table>
  <tr>
    <td><img src="docs/screenshots/citation-desktop.png" alt="Source viewer: the cited page of Infosys's FY25 annual report with the figures used in the answer highlighted" /></td>
    <td><img src="docs/screenshots/evals-desktop.png" alt="Evals page: ablation chart of accuracy and confidently-wrong rate as each component is added" /></td>
  </tr>
  <tr>
    <td align="center"><sub>Every citation opens the page, with the figures used highlighted</sub></td>
    <td align="center"><sub>The evals page: what each component adds</sub></td>
  </tr>
</table>

<p align="center">
  <img src="docs/screenshots/home-mobile.png" width="240" alt="Home page on a phone: the question box and example questions" />
  &nbsp;
  <img src="docs/screenshots/research-mobile.png" width="240" alt="A verified comparison answer on a phone, with citation chips and a chart" />
  &nbsp;
  <img src="docs/screenshots/citation-mobile.png" width="240" alt="The cited annual-report page on a phone, with the figures highlighted" />
</p>

## Quickstart

Runs fully offline with no API keys (deterministic FakeLLM + fixture reports). Requires
[uv](https://docs.astral.sh/uv/), Node 20+, and Docker *or* Homebrew `postgresql@18` + `pgvector`.

```bash
make setup             # uv sync, .env from .env.example, pre-commit, frontend npm install
make db                # Postgres + pgvector (Docker, or a project-local cluster on :5433) + migrations
make ingest-fixtures   # generate + ingest the fixture reports
make dev               # API on :8000 + web on :3000  →  http://localhost:3000
```

For real answers, put a free Gemini key in `.env` (`LLM_PROVIDER=gemini`, `GEMINI_API_KEY=…`) and add annual-report
PDFs to `data/raw/` (see [`docs/adding-reports.md`](docs/adding-reports.md)), then run `make ingest`.

| Command | What it does |
|---|---|
| `make test` · `make cov` | 212 backend tests (unit + integration against real Postgres), 92% coverage |
| `make lint` · `make typecheck` | ruff, mypy `--strict` |
| `make eval-smoke` | the CI eval gate |
| `make ablation` | retrieval + pipeline ablations (clean and with injected hallucinations) |
| `make e2e` | Playwright against the local stack (API + production web build) |
| `make screenshots` · `make walkthrough` | README screenshots, GIF and video, recorded from the live site |
| `make mcp` | the MCP server over stdio |
| `docker compose up --build` | the full stack in containers |

## Tech stack

| Layer | Choice | Why |
|---|---|---|
| Agent | LangGraph (explicit graph, Postgres checkpointer) | Inspectable control flow and bounded loops; prompts are versioned files in `backend/agent/prompts/` |
| LLM | Gemini Flash → Groq fallback, behind one `LLMProvider` | Free tiers; FakeLLM makes tests and CI deterministic ([ADR 0004](docs/adr/0004-llm-provider-abstraction.md)) |
| Retrieval | Postgres + pgvector + FTS, RRF in SQL, FastEmbed ONNX models | One database for vectors, text, financials and checkpoints ([ADR 0001](docs/adr/0001-postgres-pgvector-over-faiss.md)) |
| Ingestion | pdfplumber, optional Docling, offline | Heavy parsing never ships in the serving image ([ADR 0002](docs/adr/0002-offline-ingestion.md)) |
| Verification | Pure Python, deterministic | An LLM shouldn't grade its own numbers ([ADR 0003](docs/adr/0003-deterministic-verifier.md)) |
| API | FastAPI, SSE, slowapi | Streams agent steps; rate limits and daily budget ([ADR 0005](docs/adr/0005-sse-api-and-cost-guardrails.md)) |
| Evals | Custom harness + LLM judge, CI gate | Code-scored where possible ([ADR 0006](docs/adr/0006-evals-as-ci-gate.md)) |
| Frontend | Next.js 16, React 19, TypeScript, Tailwind 4, Radix, Recharts, react-pdf | |
| Ops | Docker, GitHub Actions, Langfuse, Render + Neon + Vercel (all free tiers) | Models baked into the image, 335 MB peak RSS ([ADR 0007](docs/adr/0007-container-images.md), [0008](docs/adr/0008-free-api-hosting.md)) |

## Project structure

```
backend/
  agent/        LangGraph graph, tools, understanding pre-pass, verifier, prompts/*.md
  retrieval/    hybrid search (SQL RRF), embedders, rerankers
  ingestion/    PDF parsing, chunking, financials extraction, CLI
  llm/          LLMProvider, Gemini/Groq/Fake providers, fallback chain, disk cache
  guardrails/   advice/abuse/injection checks
  app/          FastAPI app, schemas, metrics, logging
  mcp_server/   MCP tools
  db/           Alembic migrations, repositories
  core/         numbers (Indian formats), fiscal years, metrics, tracing
evals/          harness, metrics, judges, datasets/, results/
frontend/       Next.js app + Playwright e2e
infra/          Dockerfile.api, entrypoint
scripts/        fixtures, FinanceBench download, e2e runner, cache warm-up
docs/           ADRs, engineering log, deployment, adding reports, MCP guide, screenshots
```

## Use it from an MCP client

```json
{
  "mcpServers": {
    "filinglens": {
      "command": "uv",
      "args": ["--directory", "/ABSOLUTE/PATH/TO/filinglens", "run", "python", "-m", "backend.mcp_server"]
    }
  }
}
```

Then ask *"Use FilingLens to compare Infosys and Maruti Suzuki net profit margin for FY25."* See [`docs/mcp.md`](docs/mcp.md).

## Limitations

- Covers only the reports that have been ingested; it doesn't fetch filings (NSE/BSE are never scraped).
- Figures are as published; later restatements are not reconciled.
- PDF table extraction is imperfect. Unusual layouts can be missed, and then the agent searches text or declines.
  Figures printed only in infographics are often unreadable as text.
- A number backed only by a text chunk is checked for *presence* on the page, not for meaning.
- Three companies, one year each (FY24 only as the comparative column), so far.
- Explanations summarise what management wrote; they are not independent analysis.
- The public demo runs on free LLM tiers with a daily budget. You can add your own free Gemini key in the UI.
- **Not investment advice.** It will not tell you to buy or sell anything.

## Roadmap

- Grow from 3 to 30 reports (Nifty 50 constituents across sectors) and the India golden set to 100 items; FinanceBench numbers
- Quarterly results and investor presentations as additional document types
- Segment-level financials and peer-comparison tables
- Human-in-the-loop review queue for low-confidence extractions

## Prior art and credits

Before building, I studied how existing open-source financial-RAG projects handle verification, retrieval and
evaluation (ReportLens, SEC Insights, annual-report-analyst and others), and designed FilingLens around the gaps
I found: page-level, unit-aware verification, structured figures behind a read-only SQL tool, and evals that
measure *confidently wrong* answers.

- **[FinanceBench](https://github.com/patronus-ai/financebench)** (CC-BY-NC-4.0): the public benchmark.
- **[Docling](https://github.com/docling-project/docling)**: optional high-fidelity PDF parsing.
- **Neon's hybrid-search guide**: RRF of keyword and vector search in SQL.

## Author

Built by **[Piyush Thakur](https://github.com/piyushthakur-26)**. Questions and feedback are welcome in
[issues](https://github.com/piyushthakur-26/filinglens/issues).

## License

[MIT](LICENSE). Annual reports belong to their respective companies; FinanceBench data is CC-BY-NC-4.0 and is
downloaded, not redistributed.
