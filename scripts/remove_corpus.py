"""Remove every document of one corpus (e.g. the `fixture` demo companies) from a FilingLens database.

Dry run by default: prints what would be deleted. Pass --yes to delete. Deletes the corpus's documents (pages,
chunks and financials cascade), then its companies, and clears the answer cache (cached answers may cite them).
Usage: python scripts/remove_corpus.py --corpus fixture [--yes]      (uses DATABASE_URL)
"""

from __future__ import annotations

import argparse
import os
import sys

import psycopg


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--corpus", required=True)
    parser.add_argument("--yes", action="store_true", help="Actually delete (default: dry run)")
    args = parser.parse_args()
    dsn = os.environ.get("DATABASE_URL") or sys.exit("DATABASE_URL is not set")
    with psycopg.connect(dsn) as conn:
        docs = conn.execute(
            "SELECT d.id, d.ticker, d.fiscal_year, d.file_name,"
            " (SELECT count(*) FROM chunks c WHERE c.document_id = d.id) AS chunks,"
            " (SELECT count(*) FROM financials f WHERE f.document_id = d.id) AS financials"
            " FROM documents d WHERE d.corpus = %s ORDER BY d.ticker, d.fiscal_year",
            (args.corpus,),
        ).fetchall()
        companies = [
            r[0]
            for r in conn.execute(
                "SELECT ticker FROM companies WHERE corpus = %s ORDER BY ticker", (args.corpus,)
            ).fetchall()
        ]
        cached = conn.execute("SELECT count(*) FROM answer_cache").fetchone()
        print(f"corpus {args.corpus!r}: {len(docs)} documents, companies {companies}")
        for d in docs:
            print(f"  doc {d[0]}: {d[1]} FY{d[2]} {d[3]} ({d[4]} chunks, {d[5]} financial rows)")
        print(f"answer cache entries to clear: {cached[0] if cached else 0}")
        if not args.yes:
            print("dry run - pass --yes to delete")
            return 0
        with conn.transaction():
            conn.execute("DELETE FROM documents WHERE corpus = %s", (args.corpus,))
            conn.execute(
                "DELETE FROM companies c WHERE c.corpus = %s"
                " AND NOT EXISTS (SELECT 1 FROM documents d WHERE d.ticker = c.ticker)"
                " AND NOT EXISTS (SELECT 1 FROM financials f WHERE f.ticker = c.ticker)",
                (args.corpus,),
            )
            conn.execute("DELETE FROM answer_cache")
        print("deleted")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
