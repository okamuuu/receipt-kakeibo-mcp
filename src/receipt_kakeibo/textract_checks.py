"""Cross-check the amounts printed on a receipt read by Textract.

If Textract misreads an amount, one of these sums stops adding up. The checks
only warn: the user decides what to fix before registering, as with
check_consistency in models.py.
"""

import re
from collections.abc import Iterable, Sequence
from dataclasses import dataclass
from typing import TYPE_CHECKING

from receipt_kakeibo.textract_items import extract_items, parse_amount
from receipt_kakeibo.textract_rows import Row, group_rows, to_lines

if TYPE_CHECKING:
    from mypy_boto3_textract.type_defs import BlockTypeDef

# "外税 8%" (tax) and "外税 8%対象額" (taxable base), with spaces removed
_TAX_ROW = re.compile(r"(外税|内税)(\d+)%(対象額)?")


@dataclass(frozen=True)
class _TaxRow:
    kind: str  # 外税 (added to the subtotal) or 内税 (included in it)
    rate: int  # percent
    is_base: bool  # True for the taxable base, False for the tax itself
    amount: int


def check_amounts(blocks: Iterable["BlockTypeDef"]) -> list[str]:
    """Warnings about amounts that do not add up. Empty when everything matches."""
    rows = group_rows(to_lines(blocks))
    items_total = sum(item.amount for item in extract_items(rows))
    subtotal = _find_amount(rows, "小計")
    total = _find_amount(rows, "合計")
    tax_rows = _find_tax_rows(rows)
    outside = [r for r in tax_rows if r.kind == "外税"]

    warnings: list[str] = []
    if subtotal is not None and items_total != subtotal:
        warnings.append(
            f"sum of items ({items_total:,} yen) does not match subtotal ({subtotal:,} yen)"
        )

    # 外税 bases exclude the tax and 内税 bases include it, as the subtotal does
    bases = [r for r in tax_rows if r.is_base]
    if subtotal is not None and bases:
        bases_total = sum(r.amount for r in bases)
        if bases_total != subtotal:
            warnings.append(
                f"sum of taxable bases ({bases_total:,} yen) does not match "
                f"subtotal ({subtotal:,} yen)"
            )

    for tax in (r for r in tax_rows if not r.is_base):
        base = next(
            (r for r in tax_rows if r.is_base and (r.kind, r.rate) == (tax.kind, tax.rate)),
            None,
        )
        if base is not None and not _tax_matches(tax, base.amount):
            warnings.append(
                f"{tax.kind} {tax.rate}% ({tax.amount:,} yen) does not match "
                f"the taxable base ({base.amount:,} yen)"
            )

    if subtotal is not None and total is not None:
        outside_tax = sum(r.amount for r in outside if not r.is_base)
        if subtotal + outside_tax != total:
            warnings.append(
                f"subtotal ({subtotal:,} yen) plus tax ({outside_tax:,} yen) "
                f"does not match total ({total:,} yen)"
            )
    return warnings


def _tax_matches(tax: _TaxRow, base: int) -> bool:
    """Whether the tax is the rate applied to the base, within 1 yen.

    外税: tax = base x rate / 100. 内税: the base includes the tax, so
    tax = base x rate / (100 + rate). Stores round down, round off or round up,
    so a difference under 1 yen is allowed. Both sides are multiplied by the
    divisor to stay in integers.
    """
    divisor = 100 if tax.kind == "外税" else 100 + tax.rate
    return abs(base * tax.rate - tax.amount * divisor) < divisor


def _find_amount(rows: Sequence[Row], label: str) -> int | None:
    for row in rows:
        if _label(row).startswith(label) and len(row.texts) >= 2:
            return parse_amount(row.texts[-1])
    return None


def _find_tax_rows(rows: Sequence[Row]) -> list[_TaxRow]:
    found = []
    for row in rows:
        match = _TAX_ROW.fullmatch(_label(row))
        amount = parse_amount(row.texts[-1]) if len(row.texts) >= 2 else None
        if match is None or amount is None:
            continue
        kind, rate, base = match.groups()
        found.append(_TaxRow(kind, int(rate), base is not None, amount))
    return found


def _label(row: Row) -> str:
    return re.sub(r"\s", "", row.texts[0])
