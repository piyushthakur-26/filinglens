"""Ingestion CLI.

    python -m backend.ingestion.cli --manifest data/manifest.yaml --pdf-dir data/raw
    python -m backend.ingestion.cli --manifest data/fixtures/manifest.yaml --pdf-dir data/fixtures --only ACME

Reads PDFs placed in data/raw/ by hand; it never downloads or scrapes NSE/BSE.
"""

from __future__ import annotations

import argparse
import logging
import sys
from pathlib import Path

import yaml
from tqdm import tqdm

from backend.app.settings import get_settings
from backend.db.conn import connection
from backend.ingestion import store
from backend.ingestion.parse import get_parser
from backend.ingestion.pipeline import IngestResult, ingest_report
from backend.llm.factory import build_llm
from backend.retrieval.models import get_embedder


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Ingest annual-report PDFs into Postgres.")
    parser.add_argument("--manifest", required=True, type=Path)
    parser.add_argument("--pdf-dir", required=True, type=Path)
    parser.add_argument("--only", nargs="*", help="Tickers to ingest (default: all in manifest)")
    parser.add_argument("--parser", default="pdfplumber", choices=["auto", "pdfplumber", "docling"])
    parser.add_argument("--no-llm", action="store_true", help="Rules-only financials extraction")
    parser.add_argument("--force", action="store_true", help="Re-ingest documents already marked done")
    args = parser.parse_args(argv)
    logging.basicConfig(level=logging.WARNING, format="%(levelname)s %(name)s: %(message)s")

    settings = get_settings()
    manifest = yaml.safe_load(args.manifest.read_text(encoding="utf-8"))
    corpus = manifest.get("corpus", "india")
    companies = {c["ticker"]: c for c in manifest.get("companies", [])}
    reports = [r for r in manifest.get("reports", []) if not args.only or r["ticker"] in args.only]

    with connection(settings.database_url) as conn:
        for ticker in {r["ticker"] for r in reports}:
            info = companies.get(ticker, {})
            store.upsert_company(
                conn, ticker, info.get("name", ticker), info.get("aliases", []), info.get("sector"), corpus
            )

    pdf_parser = get_parser(args.parser)
    embedder = get_embedder(settings)
    llm = None if args.no_llm else build_llm(settings)
    results: list[IngestResult] = []
    for entry in tqdm(reports, desc="ingest", unit="report"):
        try:
            result = ingest_report(
                entry, args.pdf_dir, corpus=corpus, settings=settings, parser=pdf_parser, embedder=embedder,
                llm=llm, force=args.force,
            )  # fmt: skip
        except store.EmbedderMismatchError as err:
            print(f"ERROR: {err}", file=sys.stderr)
            return 2
        except Exception as err:  # keep going; report at the end
            result = IngestResult(file=entry["file"], status="failed", error=str(err)[:300])
        results.append(result)

    counts: dict[str, int] = {}
    for r in results:
        counts[r.status] = counts.get(r.status, 0) + 1
        if r.status in ("ingested", "failed"):
            detail = (
                f"{r.pages} pages, {r.chunks} chunks, {r.financial_rows} financial rows"
                if r.status == "ingested"
                else r.error
            )
            print(f"  {r.status:9} {r.file}: {detail}")
    print("summary:", ", ".join(f"{k}={v}" for k, v in sorted(counts.items())))
    if counts.get("missing"):
        print(
            f"  ({counts['missing']} manifest entries have no PDF in {args.pdf_dir} yet - see docs/adding-reports.md)"
        )
    return 1 if counts.get("failed") else 0


if __name__ == "__main__":
    sys.exit(main())
