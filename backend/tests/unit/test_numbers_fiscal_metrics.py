import pytest

from backend.core.fiscal import fy_label, parse_fiscal_years, parse_question_years
from backend.core.metrics import find_metrics, match_label, metric_name, search_terms
from backend.core.numbers import (
    close_enough,
    convert,
    detect_currency,
    detect_page_units,
    extract_numbers,
    format_amount,
    format_indian,
    normalise_unit,
    parse_number,
)


@pytest.mark.parametrize(
    ("raw", "expected"),
    [("1,53,670", 153670), ("153,670", 153670), ("(370)", -370), ("-12.5", -12.5), ("₹43.58", 43.58),
     ("$ 1,320", 1320), ("—", None), ("abc", None)],
)  # fmt: skip
def test_parse_number(raw, expected):
    assert parse_number(raw) == expected


def test_extract_numbers_skips_years_and_reads_units():
    found = extract_numbers(
        "In FY25 (FY 2024-25) revenue grew 11.2% to Rs. 12,450 crore; 8,94,000 lakh on 31 March 2025"
    )
    assert [(n.value, n.unit, n.is_percent) for n in found] == [
        (11.2, None, True), (12450, "crore", False), (894000, "lakh", False),
    ]  # fmt: skip


def test_units_and_conversion():
    assert detect_page_units("(Rs. in lakh, unless otherwise stated)") == ["lakh"]
    assert detect_page_units("(₹ crore)") == ["crore"]
    # real-report spellings: HDFC Bank's standalone statements, with the ₹ glyph extracted as ` or C
    assert detect_page_units("(` in ‘000)") == ["thousand"]
    assert detect_page_units("(₹ in '000)") == ["thousand"]
    assert detect_page_units("C C in crore") == ["crore"]
    assert detect_page_units("(in ` million, unless otherwise stated)") == ["million"]
    assert detect_page_units("Employees 2000 in 2025") == []
    assert detect_page_units("(In millions, except per share amounts)") == ["million"]
    assert convert(894000, "lakh", "crore") == pytest.approx(8940)
    assert convert(1519001, "million", "crore") == pytest.approx(151900.1)
    assert normalise_unit("₹ crore") == "crore"
    assert normalise_unit("Cr.") == "crore"
    assert detect_currency("Rs. in crore") == "INR"
    assert detect_currency("$ in millions") == "USD"


def test_close_enough_and_formatting():
    assert close_enough(43.575, 43.58)
    assert close_enough(12450, 12449.6)
    assert not close_enough(8940, 8941.5)
    assert not close_enough(12450, 12600)
    assert format_indian(153670) == "1,53,670"
    assert format_indian(1234567.5, 2) == "12,34,567.50"
    assert format_amount(12450, "INR crore") == "₹12,450 crore"
    assert format_amount(20.0, "%") == "20.00%"


@pytest.mark.parametrize(
    ("text", "years"),
    [("FY 2024-25 FY 2023-24", [2025, 2024]), ("trend FY23-FY25", [2023, 2024, 2025]),
     ("FY23 to FY25", [2023, 2024, 2025]), ("FY24-25", [2025]), ("31 March 2025", [2025]),
     ("December 31, 2022", [2022]), ("fiscal 2024", [2024]), ("no years here", [])],
)  # fmt: skip
def test_parse_fiscal_years(text, years):
    assert parse_fiscal_years(text) == years


def test_question_years_and_label():
    assert parse_question_years("revenue in 2025") == [2025]
    assert fy_label(2025) == "FY25"


@pytest.mark.parametrize(
    ("question", "metrics"),
    [("What is TCS's operating margin trend FY23–FY25?", ["operating_margin"]),
     ("Compare Maruti and M&M debt-to-equity for FY25.", ["debt_to_equity"]),
     ("How much did revenue grow?", ["revenue_growth"]),
     ("net profit margin of Globex", ["net_margin"]),
     ("revenue and PAT for FY25", ["revenue", "pat"])],
)  # fmt: skip
def test_find_metrics(question, metrics):
    assert find_metrics(question) == metrics


@pytest.mark.parametrize(
    ("label", "metric"),
    [("Revenue from operations", "revenue"), ("Profit for the year", "pat"), ("Net income", "pat"),
     ("Basic earnings per share (Rs.)", "eps"), ("Total equity and liabilities", None), ("Other income", None),
     ("Non-current borrowings", "non_current_borrowings"), ("Current borrowings", "current_borrowings"),
     ("Basic", None), ("(a) Revenue from operations", "revenue")],
)  # fmt: skip
def test_match_label(label, metric):
    assert match_label(label) == metric


def test_metric_helpers():
    assert metric_name("operating_margin") == "Operating margin"
    assert "revenue from operations" in search_terms("operating_margin")


def test_extract_numbers_handles_ratio_suffix_without_partial_matches():
    from backend.core.numbers import extract_numbers

    assert [n.value for n in extract_numbers("D/E 0.40x vs 0.75x")] == [0.40, 0.75]
    assert [n.value for n in extract_numbers("model 12abc, value 3.5")] == [3.5]
