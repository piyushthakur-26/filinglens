# Adding annual reports

FilingLens answers only from reports that have been ingested. Ingestion is offline: PDFs are downloaded by hand,
parsed once, and stored in Postgres (pages, chunks, embeddings and a `financials` table). It never scrapes NSE or BSE.

## 1. Download the PDF

NSE → *Corporate filings → Annual reports*:
https://www.nseindia.com/companies-listing/corporate-filings-annual-reports

Search the company symbol, pick the financial year and download the PDF.

## 2. Register it in the manifest

Save the file in `data/raw/` with exactly the name given in [`data/manifest.yaml`](../data/manifest.yaml)
(`<symbol>_fy<yy>.pdf`, e.g. `infy_fy25.pdf`; M&M is `mm_fy25.pdf`), and paste the PDF's URL into that entry's
`source_url`. It powers the "Open original" link in the source viewer. Only `https://` URLs are kept.

The live demo serves:

| File | Company (NSE symbol) | Year |
|---|---|---|
| `infy_fy25.pdf` | Infosys (INFY) | 2024-25 |
| `hdfcbank_fy25.pdf` | HDFC Bank (HDFCBANK) | 2024-25 |
| `maruti_fy25.pdf` | Maruti Suzuki (MARUTI) | 2024-25 |

## 3. Ingest

```bash
# Real reports use the bge-small embedder and the MiniLM reranker; the database records which embedder
# built it and refuses to mix them, so use a separate database from the fixture corpus.
createdb filinglens_real
DATABASE_URL=postgresql://…/filinglens_real EMBEDDER=fastembed RERANKER=fastembed make ingest
```

Point `READER_DATABASE_URL` (the read-only role used by the SQL tool) at the same database.

Each report takes a few minutes on a laptop. Ingestion prints, per report, the number of pages, chunks and
extracted financial rows. Check a few extracted figures against the published statements before relying on them
(see [ADR 0009](adr/0009-statement-first-extraction.md)).

## 4. Publish (production)

1. Ingest against the production database (Neon).
2. Mirror the PDFs to the public Hugging Face dataset used by the source viewer: `HF_TOKEN=… uv run --with huggingface_hub python infra/hf/upload_pdfs.py`.
3. Redeploy (`git tag vX.Y.Z && git push --tags`). The deploy re-warms the cached example questions, which are
   generated from the figures the corpus actually has.

To retire a corpus: `scripts/remove_corpus.py --corpus <name>` (dry run unless `--yes`).
