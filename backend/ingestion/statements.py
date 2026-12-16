"""Recognise primary financial-statement pages (balance sheet, P&L, cash flows) and their scope.

Real annual reports print the same figure in many places: highlights pages (often in US$ as well as ₹), the
directors' report, MD&A, notes. Only the primary statements are authoritative and say unambiguously which entity
(standalone / consolidated) and unit they are in, so the `financials` table is built from them alone - the verifier
trusts these rows, so a wrong row would let a wrong answer "verify".

Titles are matched on a normalised line (lowercase, no spaces or punctuation) because PDF text extraction splits
and mangles them: "STANDALONE BAL ANCE SHEET", "SCHEDULES TO THE STANDLONE BALANCE SHEET".
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Literal

Kind = Literal["balance_sheet", "profit_and_loss", "cash_flow"]

_KINDS: list[tuple[str, Kind]] = [
    ("balancesheet", "balance_sheet"),
    ("statementofprofitandloss", "profit_and_loss"),
    ("profitandlossaccount", "profit_and_loss"),
    ("profitandlossstatement", "profit_and_loss"),
    ("incomestatement", "profit_and_loss"),
    ("statementofcashflows", "cash_flow"),
    ("statementofcashflow", "cash_flow"),
    ("cashflowstatement", "cash_flow"),
]
# A statement title, optionally scoped, at the start of a normalised line. Notes and schedules *about* a statement
# ("Schedules to the balance sheet", "Function-wise classification of statement of profit and loss") don't match
# because the line must start with the title.
_TITLE_RE = re.compile(
    r"^(?P<scope>standalone|standlone|consolidated)?(?:abridged)?(?P<kind>"
    + "|".join(k for k, _ in _KINDS)
    + ")"
)
_TITLE_ANYWHERE_RE = re.compile("|".join(k for k, _ in _KINDS))
TITLE_LINES = 8  # titles sit at the top; running headers / nav bars can take the first line or two


def normalise(line: str) -> str:
    return re.sub(r"[^a-z]", "", line.lower())


@dataclass(frozen=True)
class StatementTitle:
    kind: Kind
    scope: Literal["standalone", "consolidated"] | None  # None = not stated in the title


def statement_title(text: str) -> StatementTitle | None:
    """The primary-statement title at the top of a page (or column), if any."""
    for line in text.splitlines()[:TITLE_LINES]:
        match = _TITLE_RE.match(normalise(line))
        if match:
            kind = dict(_KINDS)[match.group("kind")]
            scope = match.group("scope")
            return StatementTitle(kind, None if scope is None else ("consolidated" if scope.startswith("c")
                                                                     else "standalone"))  # fmt: skip
    return None


def titles_in_header(text: str) -> int:
    """How many statement titles appear in a page's first lines (2+ on one line = side-by-side statements)."""
    return max(
        (len(_TITLE_ANYWHERE_RE.findall(normalise(line))) for line in text.splitlines()[:TITLE_LINES]),
        default=0,
    )
