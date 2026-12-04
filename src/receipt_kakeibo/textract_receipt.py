"""Find the receipt-level values (total, tax, ...) in rows read by Textract."""

import re
from collections.abc import Sequence
from datetime import date, time

from receipt_kakeibo.textract_items import parse_amount
from receipt_kakeibo.textract_rows import Row

# A tax amount per rate, such as "外税 8%" or "内税10%". "外税 8%対象額" is the
# taxable base, not the tax, so the label must end right after "%"
_TAX_LABEL = re.compile(r"(外税|内税|消費税)\d+%")
# "2026/12/ 4(金)" or "2026年12月04日". "-" is left out so that phone numbers
# such as "045-595-2500" are never read as dates
_DATE = re.compile(r"(\d{4})\s*[/年.]\s*(\d{1,2})\s*[/月.]\s*(\d{1,2})")
_TIME = re.compile(r"(\d{1,2})\s*:\s*(\d{2})")


def find_purchased_at(rows: Sequence[Row]) -> tuple[date | None, time | None]:
    """The first date on the receipt, and a time printed after it on the same row."""
    for row in rows:
        text = " ".join(row.texts)
        found = _DATE.search(text)
        if found is None:
            continue
        try:
            day = date(*(int(g) for g in found.groups()))
        except ValueError:
            continue
        return day, _find_time(text[found.end() :])
    return None, None


def _find_time(text: str) -> time | None:
    found = _TIME.search(text)
    if found is None:
        return None
    try:
        return time(int(found.group(1)), int(found.group(2)))
    except ValueError:
        return None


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
