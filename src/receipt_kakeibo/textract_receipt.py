"""Find the receipt-level values (total, tax, ...) in rows read by Textract."""

import re
from collections.abc import Sequence

from receipt_kakeibo.textract_items import parse_amount
from receipt_kakeibo.textract_rows import Row

# A tax amount per rate, such as "外税 8%" or "内税10%". "外税 8%対象額" is the
# taxable base, not the tax, so the label must end right after "%"
_TAX_LABEL = re.compile(r"(外税|内税|消費税)\d+%")


def find_total(rows: Sequence[Row]) -> int | None:
    for row in rows:
        if _label(row).startswith("合計") and len(row.texts) >= 2:
            return parse_amount(row.texts[-1])
    return None


def find_tax(rows: Sequence[Row]) -> int | None:
    """Sum of the tax amounts per rate. None when the receipt shows none."""
    amounts = [
        parse_amount(row.texts[-1])
        for row in rows
        if len(row.texts) >= 2 and _TAX_LABEL.fullmatch(_label(row))
    ]
    found = [a for a in amounts if a is not None]
    return sum(found) if found else None


def _label(row: Row) -> str:
    """The left text without spaces, so that "合 計" reads as "合計"."""
    return re.sub(r"\s", "", row.texts[0])
