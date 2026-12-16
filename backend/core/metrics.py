"""The financial vocabulary shared by ingestion (statement labels -> metric), the agent (question words -> metric)
and query rewriting (metric -> annual-report wording).

Base metrics are stored in the `financials` table. Derived metrics (margins, ratios, growth) are never stored or
estimated by the LLM: they are computed by the calculator from base metrics, so every derived number has a formula
and verified inputs.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field


@dataclass(frozen=True)
class BaseMetric:
    key: str
    name: str
    kind: str  # "amount" (currency, scaled) | "per_share" (currency per share)
    question_terms: tuple[str, ...]
    label_patterns: tuple[str, ...]  # regexes matched against statement row labels (lower-case)
    search_terms: str  # annual-report wording used to build retrieval queries
    exclude_patterns: tuple[str, ...] = ()


@dataclass(frozen=True)
class DerivedMetric:
    key: str
    name: str
    unit: str  # "%" or "x"
    question_terms: tuple[str, ...]
    inputs: tuple[str, ...]
    formula: str  # calculator expression over input names; growth uses `prev_` prefixed names
    needs_previous_year: bool = False
    extra: dict[str, str] = field(default_factory=dict)


BASE_METRICS: dict[str, BaseMetric] = {
    m.key: m
    for m in [
        BaseMetric(
            "revenue", "Revenue from operations", "amount",
            ("revenue", "sales", "turnover", "top line", "top-line", "revenues"),
            (r"^revenue from operations", r"^total revenue from operations", r"^revenue$", r"^net sales",
             r"^income from operations", r"^total revenues?$", r"^net revenues?$"),
            "revenue from operations statement of profit and loss",
            (r"other", r"growth"),
        ),
        BaseMetric(
            "total_income", "Total income", "amount", ("total income",), (r"^total income",),
            "total income statement of profit and loss",
        ),
        BaseMetric(
            "ebitda", "EBITDA", "amount", ("ebitda", "operating ebitda"), (r"^ebitda\b",),
            "EBITDA key financial highlights",
            (r"margin",),
        ),
        BaseMetric(
            "operating_profit", "Operating profit (EBIT)", "amount",
            ("operating profit", "ebit", "operating income", "profit from operations"),
            (r"^operating profit", r"^ebit\b", r"^profit from operations", r"^operating income"),
            "operating profit EBIT key financial highlights",
            (r"margin", r"ebitda", r"working capital"),
        ),
        BaseMetric(
            "pbt", "Profit before tax", "amount", ("profit before tax", "pbt", "pre-tax profit"),
            (r"^profit before (exceptional items and )?tax", r"^profit before tax"),
            "profit before tax statement of profit and loss",
            (r"exceptional items and tax$",),
        ),
        BaseMetric(
            "pat", "Profit after tax", "amount",
            ("net profit", "profit after tax", "pat", "net income", "profit for the year", "bottom line",
             "earnings", "profit"),
            (r"^profit for the (year|period)", r"^profit after tax", r"^net profit", r"^pat\b",
             r"^net income$"),
            "profit for the year profit after tax statement of profit and loss",
            (r"attributable to non", r"other comprehensive", r"before"),
        ),
        BaseMetric(
            "eps", "Basic EPS", "per_share", ("eps", "earnings per share"),
            (r"^basic (earnings per share|eps)", r"^earnings per share.*basic", r"^basic \("),
            "basic earnings per share",
            (r"diluted",),
        ),
        BaseMetric(
            "total_assets", "Total assets", "amount", ("total assets", "assets"), (r"^total assets$",),
            "total assets balance sheet",
        ),
        BaseMetric(
            "total_equity", "Total equity", "amount",
            ("total equity", "shareholders' equity", "shareholders equity", "net worth", "equity"),
            (r"^total equity$", r"^equity attributable to (owners|equity holders|shareholders)",
             r"^total shareholders'? equity", r"^net worth"),
            "total equity balance sheet",
            (r"liabilities",),
        ),
        BaseMetric(
            "total_debt", "Total borrowings", "amount",
            ("total debt", "debt", "borrowings", "total borrowings", "gross debt"),
            (r"^total borrowings", r"^total debt"),
            "borrowings non-current current balance sheet",
        ),
        BaseMetric(
            "non_current_borrowings", "Non-current borrowings", "amount", ("long-term borrowings", "long term debt"),
            (r"^non-?\s?current borrowings", r"^long[- ]term borrowings", r"^borrowings \(non-?current\)"),
            "non-current borrowings balance sheet",
        ),
        BaseMetric(
            "current_borrowings", "Current borrowings", "amount", ("short-term borrowings", "short term debt"),
            (r"^current borrowings", r"^short[- ]term borrowings", r"^borrowings \(current\)"),
            "current borrowings balance sheet",
            (r"non-?\s?current",),
        ),
        BaseMetric(
            "cash", "Cash and cash equivalents", "amount", ("cash", "cash and cash equivalents", "cash balance"),
            (r"^cash and cash equivalents",),
            "cash and cash equivalents balance sheet",
            (r"other bank", r"beginning", r"end of", r"acquired", r"opening", r"closing"),
        ),
        BaseMetric(
            "finance_costs", "Finance costs", "amount", ("finance costs", "interest cost", "interest expense"),
            (r"^finance costs?",), "finance costs statement of profit and loss",
        ),
        BaseMetric(
            "depreciation", "Depreciation and amortisation", "amount", ("depreciation", "d&a"),
            (r"^depreciation",), "depreciation and amortisation expense",
        ),
        # Banks
        BaseMetric(
            "interest_earned", "Interest earned", "amount", ("interest earned", "interest income"),
            (r"^interest earned", r"^total interest earned"), "interest earned",
        ),
        BaseMetric(
            "interest_expended", "Interest expended", "amount", ("interest expended", "interest expense of a bank"),
            (r"^interest expended",), "interest expended",
        ),
        BaseMetric(
            "net_interest_income", "Net interest income", "amount", ("net interest income", "nii"),
            (r"^net interest income",), "net interest income NII",
        ),
        BaseMetric("deposits", "Deposits", "amount", ("deposits",), (r"^deposits$",), "deposits balance sheet"),
        BaseMetric("advances", "Advances", "amount", ("advances", "loans"), (r"^advances$",), "advances balance sheet"),
    ]
}  # fmt: skip

DERIVED_METRICS: dict[str, DerivedMetric] = {
    m.key: m
    for m in [
        DerivedMetric(
            "operating_margin", "Operating margin", "%", ("operating margin", "ebit margin", "operating profit margin"),
            ("operating_profit", "revenue"), "operating_profit / revenue * 100",
        ),
        DerivedMetric(
            "ebitda_margin", "EBITDA margin", "%", ("ebitda margin",), ("ebitda", "revenue"), "ebitda / revenue * 100",
        ),
        DerivedMetric(
            "net_margin", "Net profit margin", "%",
            ("net margin", "net profit margin", "pat margin", "profit margin"),
            ("pat", "revenue"), "pat / revenue * 100",
        ),
        DerivedMetric(
            "debt_to_equity", "Debt-to-equity", "x", ("debt-to-equity", "debt to equity", "d/e", "leverage", "gearing"),
            ("total_debt", "total_equity"), "total_debt / total_equity",
        ),
        DerivedMetric(
            "roe", "Return on equity", "%", ("return on equity", "roe"), ("pat", "total_equity"),
            "pat / total_equity * 100",
        ),
        DerivedMetric(
            "revenue_growth", "Revenue growth (YoY)", "%",
            ("revenue growth", "sales growth", "growth in revenue", "top-line growth", "grow"),
            ("revenue",), "(revenue - prev_revenue) / prev_revenue * 100", needs_previous_year=True,
        ),
        DerivedMetric(
            "pat_growth", "Net profit growth (YoY)", "%", ("profit growth", "pat growth", "net profit growth"),
            ("pat",), "(pat - prev_pat) / prev_pat * 100", needs_previous_year=True,
        ),
    ]
}  # fmt: skip


def _term_regex(term: str) -> re.Pattern[str]:
    return re.compile(r"(?<![a-z])" + re.escape(term) + r"(?![a-z])", re.I)


def find_metrics(question: str) -> list[str]:
    """Metric keys mentioned in a question, longest matching phrase first (so "operating margin" beats "margin",
    and "net profit margin" beats "net profit")."""
    candidates: list[tuple[int, int, str]] = []  # (start, -len, key)
    for metric_key, terms in [(k, m.question_terms) for k, m in DERIVED_METRICS.items()] + [
        (k, m.question_terms) for k, m in BASE_METRICS.items()
    ]:
        for term in terms:
            for match in _term_regex(term).finditer(question):
                candidates.append((match.start(), -(match.end() - match.start()), metric_key))
    # Keep longest non-overlapping matches.
    chosen: list[str] = []
    taken: list[tuple[int, int]] = []
    for start, neg_len, key in sorted(candidates, key=lambda c: (c[1], c[0])):
        end = start - neg_len
        if any(s < end and start < e for s, e in taken):
            continue
        taken.append((start, end))
        if key not in chosen:
            chosen.append(key)
    # A derived metric implies its inputs: "revenue growth" should not also return "revenue".
    implied = {i for k in chosen if k in DERIVED_METRICS for i in DERIVED_METRICS[k].inputs}
    chosen = [k for k in chosen if k not in implied]
    order = {key: start for start, _, key in candidates}
    return sorted(chosen, key=lambda k: order[k])


def match_label(label: str) -> str | None:
    """Map a statement row label to a base metric key (or None)."""
    clean = re.sub(r"\s+", " ", re.sub(r"[^\w\s()'&/-]", " ", label.lower())).strip()
    clean = re.sub(r"^\(?[a-z0-9]{1,4}[).]\s+", "", clean)  # strip "(a) ", "iv. "
    clean = re.sub(
        r"^(?:i{1,3}|iv|vi{0,3}|ix|xi{0,3}|xiv)\s+(?=[a-z])", "", clean
    )  # strip "I ", "IV " (Ind AS rows)
    clean = re.sub(
        r"^(?:consolidated|standalone)\s+", "", clean
    )  # "Consolidated Net Profit for the year ..."
    for key, metric in BASE_METRICS.items():
        if any(re.search(p, clean) for p in metric.label_patterns) and not any(
            re.search(p, clean) for p in metric.exclude_patterns
        ):
            return key
    return None


def metric_name(key: str) -> str:
    if key in BASE_METRICS:
        return BASE_METRICS[key].name
    if key in DERIVED_METRICS:
        return DERIVED_METRICS[key].name
    return key.replace("_", " ")


def search_terms(key: str) -> str:
    if key in BASE_METRICS:
        return BASE_METRICS[key].search_terms
    if key in DERIVED_METRICS:
        return " ".join(BASE_METRICS[i].search_terms for i in DERIVED_METRICS[key].inputs)
    return key.replace("_", " ")
