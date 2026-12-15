"""Shared fixtures. Tests never need API keys: FakeLLM + hash embedder + generated fixture PDFs.

Integration tests use a separate database (`<DATABASE_URL db>_test`), created and migrated on demand, and are
skipped when Postgres is unreachable.
"""

from __future__ import annotations

import os
import subprocess
import sys
from collections.abc import Iterator
from pathlib import Path

import psycopg
import pytest

ROOT = Path(__file__).resolve().parents[2]
FIXTURE_DIR = ROOT / "data" / "fixtures"

# Offline defaults for every test run (set before settings are first read).
os.environ.setdefault("LLM_PROVIDER", "fake")
os.environ["EMBEDDER"] = "hash"
os.environ["RERANKER"] = "overlap"
os.environ.setdefault("LANGFUSE_PUBLIC_KEY", "")


def _base_dsn() -> str:
    from backend.app.settings import Settings

    return os.environ.get("DATABASE_URL") or Settings().database_url


def _test_dsn() -> str:
    if os.environ.get("TEST_DATABASE_URL"):
        return os.environ["TEST_DATABASE_URL"]
    base = _base_dsn()
    head, _, db = base.rpartition("/")
    db = db.split("?")[0]
    return f"{head}/{db}_test" if not db.endswith("_test") else base


def _reader_dsn(test_dsn: str) -> str:
    # same host/db as the test DB, but the read-only role created by the migration
    from urllib.parse import urlsplit, urlunsplit

    parts = urlsplit(test_dsn)
    host = parts.hostname or "localhost"
    port = f":{parts.port}" if parts.port else ""
    return urlunsplit((parts.scheme, f"filinglens_reader:reader_password@{host}{port}", parts.path, "", ""))


@pytest.fixture(scope="session")
def fixture_pdfs() -> Path:
    """Generate the fake annual reports once per session."""
    if not (FIXTURE_DIR / "manifest.yaml").exists() or not (FIXTURE_DIR / "acme_fy25.pdf").exists():
        subprocess.run([sys.executable, str(ROOT / "scripts/make_fixture_pdfs.py"), "--out", str(FIXTURE_DIR)],
                       check=True, capture_output=True)  # fmt: skip
    return FIXTURE_DIR


@pytest.fixture(scope="session")
def test_db(fixture_pdfs: Path) -> Iterator[str]:
    """A migrated test database with the fixture reports ingested. Yields its DSN."""
    dsn = _test_dsn()
    admin = dsn.rsplit("/", 1)[0] + "/postgres"
    db_name = dsn.rsplit("/", 1)[1].split("?")[0]
    try:
        with psycopg.connect(admin, autocommit=True, connect_timeout=3) as conn:
            conn.execute(f'DROP DATABASE IF EXISTS "{db_name}" WITH (FORCE)')
            conn.execute(f'CREATE DATABASE "{db_name}"')
    except psycopg.OperationalError as err:
        pytest.skip(f"Postgres not reachable for integration tests: {err}")

    os.environ["DATABASE_URL"] = dsn
    os.environ["READER_DATABASE_URL"] = _reader_dsn(dsn)
    from backend.app.settings import get_settings

    get_settings.cache_clear()
    subprocess.run(
        [sys.executable, "-m", "alembic", "-c", str(ROOT / "backend/db/alembic.ini"), "upgrade", "head"],
        check=True, cwd=ROOT, env={**os.environ},
    )  # fmt: skip
    from backend.ingestion.cli import main as ingest_main

    assert (
        ingest_main(["--manifest", str(fixture_pdfs / "manifest.yaml"), "--pdf-dir", str(fixture_pdfs)]) == 0
    )
    yield dsn
    from backend.db.conn import close_pools

    close_pools()


@pytest.fixture
def settings(test_db: str):  # type: ignore[no-untyped-def]
    from backend.app.settings import get_settings

    get_settings.cache_clear()
    return get_settings()
