# 1. Postgres + pgvector (+ full-text search) instead of FAISS

- **Status:** accepted · 2026-12-16

## Context
We need vector search, keyword search, metadata filters (company, year, doc type), structured financial tables
for a SQL tool, an answer cache, feedback, usage counters, and durable agent thread state. Reference projects
(ReportLens) use in-process FAISS + `rank_bm25`, which keeps everything in RAM, requires rebuilding/pickling indexes,
and can't be shared between API replicas.

## Decision
One PostgreSQL database: `pgvector` (HNSW, cosine) for dense search, `tsvector` + GIN for keyword search, Reciprocal
Rank Fusion in SQL, filters as `WHERE` clauses on denormalised chunk columns. The same database holds `financials`,
`answer_cache`, `feedback`, `usage_daily`, and the LangGraph checkpointer tables. Neon provides managed Postgres with
pgvector on a free tier for production.

## Consequences
- + One system to operate, back up and migrate (Alembic); transactional, idempotent ingestion; stateless API replicas.
- + Filters are exact and composable (`ticker = ANY(...) AND fiscal_year = ...`) instead of post-filtering a FAISS result.
- − Postgres FTS ranking (`ts_rank_cd`) is not true BM25. Acceptable: it is the keyword half of a hybrid, and the
  retrieval ablation measures it directly. ParadeDB `pg_search` (real BM25) is a drop-in upgrade path.
- − Embedding dimension is fixed in the schema (384). Changing to a model of another size needs a migration.
