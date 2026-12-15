"""Initial schema: companies, documents, pages, chunks (pgvector + FTS), financials, cache, feedback, usage.

Revision ID: 0001
Revises:
Create Date: 2026-12-16
"""

import os

from alembic import op

revision = "0001"
down_revision = None
branch_labels = None
depends_on = None

EMBEDDING_DIM = 384  # bge-small-en-v1.5 and the hash test embedder; changing models of another size needs a migration


def upgrade() -> None:
    op.execute("CREATE EXTENSION IF NOT EXISTS vector")

    op.execute(
        """
        CREATE TABLE app_meta (
            key   text PRIMARY KEY,
            value text NOT NULL
        );

        CREATE TABLE companies (
            ticker  text PRIMARY KEY,
            name    text NOT NULL,
            aliases text[] NOT NULL DEFAULT '{}',
            sector  text,
            corpus  text NOT NULL DEFAULT 'india'
        );

        CREATE TABLE documents (
            id           serial PRIMARY KEY,
            ticker       text NOT NULL REFERENCES companies(ticker),
            fiscal_year  int  NOT NULL,              -- 2025 means FY2024-25 ("FY25")
            doc_type     text NOT NULL,              -- annual_report | 10k | 10q | ...
            title        text,
            source_url   text,
            file_name    text NOT NULL,
            file_hash    text NOT NULL UNIQUE,       -- idempotent re-ingestion
            num_pages    int,
            corpus       text NOT NULL DEFAULT 'india',
            unit_hint    text,                       -- default reporting unit detected in the report
            status       text NOT NULL DEFAULT 'pending',
            ingested_at  timestamptz NOT NULL DEFAULT now()
        );
        CREATE INDEX documents_ticker_year ON documents (ticker, fiscal_year);

        -- Full page text: used by the deterministic verifier and the citation viewer.
        CREATE TABLE pages (
            document_id int NOT NULL REFERENCES documents(id) ON DELETE CASCADE,
            page_no     int NOT NULL,
            text        text NOT NULL,
            PRIMARY KEY (document_id, page_no)
        );
        """
    )

    op.execute(
        f"""
        CREATE TABLE chunks (
            id           bigserial PRIMARY KEY,
            document_id  int  NOT NULL REFERENCES documents(id) ON DELETE CASCADE,
            chunk_index  int  NOT NULL,
            page_start   int  NOT NULL,
            page_end     int  NOT NULL,
            header       text NOT NULL DEFAULT '',  -- "ACME Ltd (ACME) annual report FY25": context for search
            section      text,
            is_table     boolean NOT NULL DEFAULT false,
            content      text NOT NULL,
            content_hash text NOT NULL,
            token_count  int  NOT NULL,
            -- denormalised filters so retrieval is a single-table query
            ticker       text NOT NULL,
            fiscal_year  int  NOT NULL,
            doc_type     text NOT NULL,
            corpus       text NOT NULL,
            embedding    vector({EMBEDDING_DIM}) NOT NULL,
            tsv          tsvector GENERATED ALWAYS AS (
                             to_tsvector('english', header || ' ' || coalesce(section, '') || ' ' || content)
                         ) STORED,
            UNIQUE (document_id, content_hash)
        );
        CREATE INDEX chunks_embedding_hnsw ON chunks USING hnsw (embedding vector_cosine_ops);
        CREATE INDEX chunks_tsv_gin ON chunks USING gin (tsv);
        CREATE INDEX chunks_filters ON chunks (corpus, ticker, fiscal_year);
        """
    )

    op.execute(
        """
        CREATE TABLE financials (
            id            serial PRIMARY KEY,
            document_id   int  NOT NULL REFERENCES documents(id) ON DELETE CASCADE,
            ticker        text NOT NULL,
            fiscal_year   int  NOT NULL,
            scope         text NOT NULL CHECK (scope IN ('consolidated', 'standalone')),
            metric        text NOT NULL,
            value         numeric NOT NULL,
            unit          text NOT NULL,              -- 'INR crore' for amounts, 'INR' for EPS, 'USD million' ...
            source_page   int  NOT NULL,
            raw_label     text,
            raw_value     text,
            confidence    text NOT NULL CHECK (confidence IN ('high', 'medium', 'low')),
            method        text NOT NULL,              -- rules | llm | rules+llm
            notes         text,
            UNIQUE (document_id, ticker, fiscal_year, scope, metric)
        );
        CREATE INDEX financials_lookup ON financials (ticker, fiscal_year, metric, scope);

        CREATE TABLE answer_cache (
            cache_key   text PRIMARY KEY,
            question    text NOT NULL,
            response    jsonb NOT NULL,
            hits        int NOT NULL DEFAULT 0,
            created_at  timestamptz NOT NULL DEFAULT now()
        );

        CREATE TABLE feedback (
            id          serial PRIMARY KEY,
            request_id  text,
            thread_id   text,
            question    text,
            answer      text,
            rating      smallint NOT NULL CHECK (rating IN (-1, 1)),
            comment     text,
            created_at  timestamptz NOT NULL DEFAULT now()
        );

        CREATE TABLE usage_daily (
            day       date PRIMARY KEY,
            requests  int NOT NULL DEFAULT 0,
            tokens    bigint NOT NULL DEFAULT 0,
            cost_usd  numeric NOT NULL DEFAULT 0
        );
        """
    )

    # Read-only role for the agent's SQL tool: SELECT on allow-listed tables only.
    password = os.environ.get("READER_DB_PASSWORD", "reader_password").replace("'", "''")
    op.execute(
        f"""
        DO $$
        BEGIN
            IF NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'filinglens_reader') THEN
                CREATE ROLE filinglens_reader LOGIN PASSWORD '{password}';
            END IF;
            EXECUTE format('GRANT CONNECT ON DATABASE %I TO filinglens_reader', current_database());
        END
        $$;
        GRANT USAGE ON SCHEMA public TO filinglens_reader;
        GRANT SELECT ON financials, companies, documents TO filinglens_reader;
        ALTER ROLE filinglens_reader SET statement_timeout = '3s';
        ALTER ROLE filinglens_reader SET default_transaction_read_only = on;
        """
    )


def downgrade() -> None:
    op.execute(
        """
        REVOKE ALL ON financials, companies, documents FROM filinglens_reader;
        DROP TABLE IF EXISTS usage_daily, feedback, answer_cache, financials, chunks, pages, documents,
            companies, app_meta CASCADE;
        """
    )
