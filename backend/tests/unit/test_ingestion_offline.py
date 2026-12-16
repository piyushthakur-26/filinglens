"""Parsing, chunking and financials extraction on the fixture PDFs - no database needed."""

import pytest

from backend.ingestion.chunk import chunk_document
from backend.ingestion.financials import (
    FinancialRow,
    PageContext,
    extract_document,
    extract_rules,
    looks_like_statement,
    statement_lines,
    validate,
)
from backend.ingestion.parse import ParsedPage, PdfPlumberParser, get_parser
from backend.llm.fake import FakeLLM
from scripts.make_fixture_pdfs import GROUND_TRUTH, INJECTION, STANDALONE


@pytest.fixture(scope="module")
def acme25(fixture_pdfs):
    return PdfPlumberParser().parse(fixture_pdfs / "acme_fy25.pdf")


@pytest.fixture(scope="module")
def globex25(fixture_pdfs):
    return PdfPlumberParser().parse(fixture_pdfs / "globex_fy25.pdf")


def test_parse_pages_and_tables(acme25):
    assert len(acme25.pages) == 7
    assert acme25.pages[3].tables, "P&L page should have a table"
    assert "12,450" in acme25.pages[3].text
    assert INJECTION[:30] in acme25.pages[6].text  # hidden text is extracted, so guardrails must handle it


def test_chunks_are_page_aware_and_tables_intact(acme25):
    chunks = chunk_document(acme25)
    tables = [c for c in chunks if c.is_table]
    assert tables and all("|" in c.content for c in tables)
    pl = next(c for c in tables if c.page_no == 4)
    assert "Revenue from operations" in pl.content and "Profit for the year" in pl.content
    assert "(Rs. in crore" in pl.content  # unit line travels with the table
    assert len({c.content_hash for c in chunks}) == len(chunks)


def test_statement_lines_align_years():
    text = "Particulars FY 2024-25 FY 2023-24\nRevenue from operations 24 12,450 11,200\nOther income 210 180"
    lines = statement_lines(text)
    assert lines[0].label == "Revenue from operations"
    assert lines[0].values == ["12,450", "11,200"] and lines[0].years == [2025, 2024]


def test_statement_lines_us_style_header():
    text = "Year Ended\nDecember 31, December 25,\n2022 2021\n(In millions)\nNet revenue $ 23,601 $ 16,434\nNet income $ 1,320 $ 3,162"
    lines = statement_lines(text)
    assert [(ln.label, ln.values, ln.years) for ln in lines] == [
        ("Net revenue", ["23,601", "16,434"], [2022, 2021]), ("Net income", ["1,320", "3,162"], [2022, 2021])
    ]  # fmt: skip


def test_no_year_header_means_no_rows():
    page = ParsedPage(page_no=1, text="Revenue from operations 12,450 11,200", prose="", tables=[])
    assert extract_rules(PageContext("X", 2025, page)) == []


def _by_key(rows):
    return {(r.fiscal_year, r.scope, r.metric): r for r in rows}


def test_extract_acme_matches_ground_truth(acme25):
    rows = _by_key(extract_document(acme25, "ACME", 2025, llm=FakeLLM()))
    for year in (2024, 2025):
        truth = GROUND_TRUTH["ACME"][year]
        for metric in ("revenue", "ebitda", "operating_profit", "pat", "eps", "total_assets", "total_equity",
                       "total_debt", "cash"):  # fmt: skip
            assert rows[(year, "consolidated", metric)].value == pytest.approx(truth[metric]), metric
    assert rows[(2025, "standalone", "revenue")].value == STANDALONE["ACME"][2025]["revenue"]
    # cited from the consolidated P&L (p4), the primary statement, not the highlights page (p3)
    assert rows[(2025, "consolidated", "revenue")].source_page == 4
    assert rows[(2025, "consolidated", "pat")].confidence == "high"
    assert rows[(2025, "consolidated", "total_debt")].method.startswith("rules+sum")


def test_extract_globex_normalises_lakh_to_crore(globex25):
    rows = _by_key(extract_document(globex25, "GLOBEX", 2025))
    revenue = rows[(2025, "consolidated", "revenue")]
    assert revenue.value == pytest.approx(8940) and revenue.unit == "INR crore"
    assert revenue.raw_value == "8,94,000"
    assert rows[(2025, "consolidated", "eps")].value == pytest.approx(24.0)
    assert rows[(2025, "consolidated", "eps")].unit == "INR"


def test_llm_disagreement_lowers_confidence(acme25):
    page = acme25.pages[3]  # P&L
    wrong = {"items": [{"metric": "revenue", "fiscal_year": 2025, "value": 99999, "raw_label": "Revenue"}]}
    rows = _by_key(extract_document(type(acme25)(acme25.path, [page], "x"), "ACME", 2025,
                                    llm=FakeLLM(scripted={"extract_financials": [wrong]})))  # fmt: skip
    assert rows[(2025, "consolidated", "revenue")].confidence == "low"


def test_validate_flags_impossible_values():
    def row(metric, value):
        return FinancialRow(
            "X", 2025, "consolidated", metric, value, "INR crore", 1, metric, str(value), "high", "rules"
        )

    rows = validate([row("total_equity", 500), row("total_assets", 100), row("revenue", -5)])
    flagged = {r.metric for r in rows if r.confidence == "low"}
    assert flagged == {"total_equity", "revenue"}


def test_looks_like_statement(acme25):
    assert looks_like_statement(acme25.pages[3])
    assert not looks_like_statement(acme25.pages[0])


def test_get_parser():
    assert get_parser("pdfplumber").name == "pdfplumber"
    with pytest.raises(ValueError):
        get_parser("nope")


def test_default_title_is_human_readable() -> None:
    from backend.ingestion.pipeline import default_title

    assert (
        default_title({"ticker": "ACME", "company": "ACME Ltd", "fiscal_year": 2025})
        == "ACME Ltd Annual Report FY25"
    )
    assert default_title({"ticker": "AMD", "fiscal_year": 2022, "doc_type": "10k"}) == "AMD 10-K FY22"
    assert (
        default_title({"ticker": "X", "fiscal_year": 2024, "doc_type": "investor_deck"})
        == "X Investor Deck FY24"
    )


class _FakePage:
    """Just enough of a pdfplumber page for `_title_above`."""

    bbox = (0.0, 0.0, 594.0, 842.0)

    def crop(self, bbox):
        self.cropped = bbox
        return self

    def extract_text(self):
        return "(₹ in crore)"


def test_table_title_band_is_clamped_to_the_page():
    from backend.ingestion.parse import _title_above

    page = _FakePage()
    # a table flush with the top edge (seen in a real annual report: top = -0.00003): no band, no crash
    assert _title_above(page, (0, -2.8e-05, 594, 300)) == ""
    # a normal table gets the 70 pt band above it, never above the page top
    assert _title_above(page, (0, 40, 594, 300)) == "(₹ in crore)"
    assert page.cropped == (0.0, 0.0, 594.0, 40)


def test_statement_rows_have_no_catastrophic_backtracking():
    import time

    # infographic lines from a real annual report: numbers followed by prose (no match, but must fail fast)
    nasty = "Net profit*# 26,713 26,233 24,095 22,110 19,351 " * 3 + "Digital skilling and more words"
    start = time.perf_counter()
    lines = statement_lines("FY 2024-25 FY 2023-24\n" + "\n".join([nasty] * 50))
    assert lines == []
    assert time.perf_counter() - start < 0.5
    # the ordinary shape still parses
    rows = statement_lines("FY 2024-25 FY 2023-24\nRevenue from operations 24 1,62,990 1,53,670")
    assert [(r.label, r.values) for r in rows] == [("Revenue from operations", ["1,62,990", "1,53,670"])]


def test_rupee_glyph_extracted_as_backtick_is_restored():
    from backend.ingestion.parse import _clean

    assert _clean("Net Interest Income grew to ` 1,22,670.1 crore (` in ‘000)") == (
        "Net Interest Income grew to ₹ 1,22,670.1 crore (₹ in ‘000)"
    )


def test_side_by_side_statements_are_chunked_per_column():
    """Real case (Maruti FY25 p198): table detection took the FY25 column as a 'table', so the prose chunk paired
    'For the Year Ended March 31, 2025' with the FY24 figures and the model read FY24 profit as FY25's."""
    from pathlib import Path

    from backend.ingestion.parse import ParsedDocument, ParsedTable

    pl = ("Consolidated Statement of Profit And Loss\nFor the Year Ended March 31, 2025\n(in ₹ million)\n"
          "Year ended Year ended\nMarch 31, 2025 March 31, 2024\nIX Profit for the year 145,002 134,882")  # fmt: skip
    bs = "Consolidated Balance Sheet\nAs at March 31, 2025\n(in ₹ million)\nTotal assets 1,319,718 1,153,508"
    page = ParsedPage(
        page_no=198, text=bs + "\n" + pl, prose="For the Year Ended March 31, 2025\nIX Profit for the year 134,882",
        tables=[ParsedTable(page_no=198, rows=[["2025"], ["145,002"]], title="")], columns=[bs, pl],
    )  # fmt: skip
    chunks = chunk_document(ParsedDocument(path=Path("x.pdf"), pages=[page], parser="test"))
    assert [c.content for c in chunks] == [bs, pl]
    assert all(c.is_table and c.page_no == 198 for c in chunks)
