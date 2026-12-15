import psycopg
import pytest

from backend.db.conn import connection
from backend.ingestion import store
from backend.ingestion.cli import main as ingest_main

pytestmark = pytest.mark.integration


def test_fixture_corpus_ingested(settings):
    with connection(settings.database_url) as conn:
        docs = conn.execute(
            "SELECT ticker, fiscal_year, status, num_pages FROM documents ORDER BY 1, 2"
        ).fetchall()
        assert [(d["ticker"], d["fiscal_year"], d["status"]) for d in docs] == [
            ("ACME", 2024, "done"), ("ACME", 2025, "done"), ("GLOBEX", 2025, "done"),
        ]  # fmt: skip
        n_chunks = conn.execute("SELECT count(*) AS n FROM chunks").fetchone()["n"]
        assert n_chunks >= 15
        page = conn.execute(
            "SELECT p.text FROM pages p JOIN documents d ON d.id = p.document_id "
            "WHERE d.ticker = 'GLOBEX' AND p.page_no = 4"
        ).fetchone()
        assert "8,94,000" in page["text"]
        fin = conn.execute(
            "SELECT value, unit, source_page FROM financials WHERE ticker='GLOBEX' AND fiscal_year=2025 "
            "AND metric='revenue' AND scope='consolidated'"
        ).fetchone()
        assert float(fin["value"]) == 8940 and fin["unit"] == "INR crore" and fin["source_page"] == 4
        assert (
            conn.execute("SELECT value FROM app_meta WHERE key='embedder'").fetchone()["value"]
            == "hash-v1-384"
        )


def test_reingest_is_idempotent(settings, fixture_pdfs, capsys):
    assert (
        ingest_main(["--manifest", str(fixture_pdfs / "manifest.yaml"), "--pdf-dir", str(fixture_pdfs)]) == 0
    )
    assert "skipped=3" in capsys.readouterr().out


def test_missing_pdfs_are_reported(settings, fixture_pdfs, tmp_path, capsys):
    manifest = tmp_path / "m.yaml"
    manifest.write_text(
        "corpus: india\ncompanies: [{ticker: NOPE, name: Nope Ltd}]\n"
        "reports: [{ticker: NOPE, fiscal_year: 2025, file: nope.pdf}]\n"
    )
    assert ingest_main(["--manifest", str(manifest), "--pdf-dir", str(tmp_path)]) == 0
    assert "missing=1" in capsys.readouterr().out


def test_embedder_mismatch_fails_fast(settings):
    with connection(settings.database_url) as conn, pytest.raises(store.EmbedderMismatchError):
        store.ensure_embedder(conn, "fastembed:some-other-model")


def test_reader_role_is_read_only(settings):
    with psycopg.connect(settings.effective_reader_url) as conn:
        assert conn.execute("SELECT count(*) FROM financials").fetchone()[0] > 0
        with pytest.raises(psycopg.errors.InsufficientPrivilege):
            conn.execute("SELECT count(*) FROM chunks")
    with (
        psycopg.connect(settings.effective_reader_url) as conn,
        pytest.raises(psycopg.errors.ReadOnlySqlTransaction),
    ):
        conn.execute("DELETE FROM financials")
