"""Primary-statement detection and statement-aware extraction, on page shapes taken from real Indian annual reports
(Infosys, HDFC Bank, Maruti Suzuki FY25) - no PDFs needed."""

from pathlib import Path

from backend.core.metrics import match_label
from backend.ingestion.financials import extract_document
from backend.ingestion.parse import ParsedDocument, ParsedPage
from backend.ingestion.statements import StatementTitle, statement_title, titles_in_header


def _doc(*pages: ParsedPage) -> ParsedDocument:
    return ParsedDocument(path=Path("x.pdf"), pages=list(pages), parser="test")


def _page(no: int, text: str, columns: list[str] | None = None) -> ParsedPage:
    return ParsedPage(page_no=no, text=text, prose=text, tables=[], columns=columns or [])


def _rows(doc: ParsedDocument) -> dict[tuple[int, str, str], float]:
    return {(r.fiscal_year, r.scope, r.metric): r.value for r in extract_document(doc, "X", 2025)}


def test_statement_titles_survive_pdf_text_quirks():
    assert statement_title(
        "Statutory Reports\nSTANDALONE BAL ANCE SHEET\nAs at March 31, 2025"
    ) == StatementTitle("balance_sheet", "standalone")
    assert statement_title("Consolidated Statement of Profit and Loss\n(In ₹ crore)").scope == "consolidated"
    assert statement_title("Balance Sheet (contd.)") == StatementTitle("balance_sheet", None)
    # notes / schedules *about* a statement are not the statement
    assert statement_title("SCHEDULES TO THE STANDLONE BALANCE SHEET") is None
    assert statement_title("2.28 Function-wise classification of Statement of Profit and Loss") is None
    assert titles_in_header("Overview\nStandalone Balance Sheet Standalone Statement of Profit and Loss") == 2


def test_scope_word_and_roman_numerals_are_stripped_from_labels():
    assert match_label("Consolidated Net Profit for the year attributable to the group") == "pat"
    assert match_label("Consolidated Net Profit for the year before Minority Interest") is None
    assert match_label("I Revenue from operations 22 431-432") == "revenue"
    assert match_label("III Total Income (I+II)") == "total_income"
    assert match_label("Operating Profit before Working Capital changes") is None


HIGHLIGHTS = """Key highlights
(In ₹ crore)
FY 2024-25 FY 2023-24
Net profit 3,158 3,167
Revenue from operations 19,277 18,562"""  # US$ figures printed next to ₹ ones - must not win

CONS_PL = """Consolidated Statement of Profit and Loss
(In ₹ crore)
Note 2025 2024
Revenue from operations 2.16 1,62,990 1,53,670
Total income 1,66,590 1,58,381
Profit before tax 37,608 35,988
Profit for the year 26,750 26,248
Earnings per equity share
Basic (₹) 64.50 63.39"""

STANDALONE_BS = """Balance Sheet
(In ₹ crore)
Note March 31, 2025 March 31, 2024
Total assets 1,24,936 1,14,950
Total equity 87,332 81,176"""

BOARD_REPORT = """Board's report - standalone
(In ₹ crore)
FY 2024-25 FY 2023-24
Net profit margin (%) 17.1 16.4
Revenue growth 6.1 4.7"""


def test_primary_statements_win_over_highlights_and_board_report():
    rows = _rows(_doc(_page(15, HIGHLIGHTS), _page(76, BOARD_REPORT), _page(194, STANDALONE_BS),
                      _page(276, CONS_PL)))  # fmt: skip
    assert rows[(2025, "consolidated", "pat")] == 26750  # not 3,158 from the highlights page
    assert rows[(2025, "consolidated", "revenue")] == 162990
    assert rows[(2025, "consolidated", "eps")] == 64.50
    # an unscoped "Balance Sheet" is standalone when the report also has consolidated statements
    assert rows[(2025, "standalone", "total_assets")] == 124936
    # the board's report is never a source when statements exist for that scope
    assert (2025, "standalone", "pat") not in rows


BANK_BS = """STANDALONE BAL ANCE SHEET
As at March 31, 2025
(` in ‘000)
As at As at
Schedule
March 31, 2025 March 31, 2024
Deposits 3 27,147,148,959 23,797,862,764
Total 39,101,989,446 36,176,230,869
Advances 9 26,196,086,171 24,848,615,188
Total 39,101,989,446 36,176,230,869"""

BANK_PL = """STANDALONE PROFIT AND LOSS ACCOUNT
For the year ended March 31, 2025
(` in ‘000)
Year ended Year ended
March 31, 2025 March 31, 2024
Interest earned 13 3,005,170,417 2,583,405,755
Other income 14 455,322,818 492,410,004
Total 3,461,493,235 3,075,815,749
Interest expended 15 1,778,469,527 1,498,081,008
Net profit for the year 673,473,581 608,122,785
Basic 88.29 85.83"""

BANK_CASH_FLOW = """STANDALONE CASH FLOW STATEMENT
(` in ‘000)
Year ended Year ended
March 31, 2025 March 31, 2024
Deposits 3,349,286,195 4,883,512,145"""


def test_bank_statements_in_thousands():
    rows = _rows(_doc(_page(315, BANK_BS), _page(316, BANK_PL), _page(317, BANK_CASH_FLOW)))
    scope = "standalone"  # the titles say STANDALONE explicitly
    assert rows[(2025, scope, "deposits")] == 2714714.8959  # ‘000 -> crore, from the balance sheet
    assert rows[(2025, scope, "total_assets")] == 3910198.9446  # bare "Total" on a balance sheet
    assert rows[(2025, scope, "total_income")] == 346149.3235  # first bare "Total" on a P&L
    assert rows[(2025, scope, "pat")] == 67347.3581
    assert rows[(2025, scope, "eps")] == 88.29  # bare "Basic" on a P&L
    assert rows[(2025, scope, "net_interest_income")] == 122670.089  # earned - expended
    assert rows[(2024, scope, "deposits")] == 2379786.2764  # not the cash-flow "Deposits" line


SIDE_BY_SIDE_LEFT = """Standalone Balance Sheet
As at March 31, 2025
(in ` million, unless otherwise stated)
Notes Page As at As at
No. No. March 31, 2025 March 31, 2024
Cash and cash equivalents 11.1 341 780 4,557
Total assets 1,256,202 1,102,848"""

SIDE_BY_SIDE_RIGHT = """Standalone Statement of Profit and Loss
For the year ended March 31, 2025
(in ` million, unless otherwise stated)
Notes Page Year ended Year ended
Particulars No. No. March 31, 2025 March 31, 2024
I Revenue from operations 22 350 1,519,001 1,409,326
VII Profit for the year (V - VI) 139,552 132,094"""


def test_side_by_side_statements_are_read_per_column():
    merged = "Standalone Balance Sheet Standalone Statement of Profit and Loss\nnoise 1 2 3"
    rows = _rows(_doc(_page(157, merged, columns=[SIDE_BY_SIDE_LEFT, SIDE_BY_SIDE_RIGHT])))
    assert rows[(2025, "standalone", "revenue")] == 151900.1  # ₹ million -> crore
    assert rows[(2025, "standalone", "pat")] == 13955.2
    assert rows[(2025, "standalone", "cash")] == 78.0
    assert rows[(2025, "standalone", "total_assets")] == 125620.2
