"""Turn rows of a receipt read by Textract into LineItem values.

The item area starts at the first row that has a name on the left and an
amount on the right, and ends before the subtotal or total row.
"""

import re
from collections.abc import Sequence
from dataclasses import replace

from receipt_kakeibo.models import LineItem
from receipt_kakeibo.textract_rows import Row

# Characters around an amount that carry no value: yen signs, thousands
# separators, spaces Textract puts inside numbers, and the reduced tax rate mark
_AMOUNT_NOISE = re.compile(r"[¥￥,\s※]")
_AMOUNT = re.compile(r"-?\d+")


def parse_amount(text: str) -> int | None:
    """Read text such as "288", "¥2,490" or "¥2, 688" as yen. None if it is not an amount."""
    cleaned = _AMOUNT_NOISE.sub("", text)
    if not _AMOUNT.fullmatch(cleaned):
        return None
    return int(cleaned)


# Rows that end the item area. Spaces are removed before comparing ("小 計")
_END_WORDS = ("小計", "合計")
# A quantity and unit price row under an item, such as "(1個 X 単198)"
_QUANTITY = re.compile(r"\(?\s*(\d+)\s*個\s*[XxＸ×]\s*単\s*[\d,]+\s*\)?")
# A name and an amount that Textract joined into one LINE, such as "さつまいも 298"
_JOINED = re.compile(r"(.*\S)\s+([¥￥]?\s*-?[\d,]+※?)")


def extract_items(rows: Sequence[Row]) -> tuple[LineItem, ...]:
    items: list[LineItem] = []
    for row in _item_area(rows):
        quantity = _QUANTITY.fullmatch(row.texts[0]) if len(row.texts) == 1 else None
        if quantity:
            # Pattern 2: the row belongs to the item above it
            if items:
                items[-1] = replace(items[-1], quantity=int(quantity.group(1)))
            continue
        item = _to_item(row)
        if item is not None:
            items.append(item)
    return tuple(items)


def _item_area(rows: Sequence[Row]) -> Sequence[Row]:
    start = next((i for i, row in enumerate(rows) if _is_name_and_amount(row)), None)
    if start is None:
        return []
    end = start
    while end < len(rows) and not _is_end(rows[end]):
        end += 1
    return rows[start:end]


def _is_name_and_amount(row: Row) -> bool:
    return len(row.texts) >= 2 and parse_amount(row.texts[-1]) is not None


def _is_end(row: Row) -> bool:
    first = re.sub(r"\s", "", row.texts[0])
    return first.startswith(_END_WORDS)


def _to_item(row: Row) -> LineItem | None:
    # TODO: names are kept as Textract reads them, misreads included ("種のレタス"
    # for "3種のレタス"). Confidence does not catch a dropped character, so check
    # names against item names registered before and suggest close matches.
    if _is_name_and_amount(row):
        # Pattern 1 (and 3: digits inside the name are left as they are)
        amount = parse_amount(row.texts[-1])
        name = " ".join(row.texts[:-1])
    else:
        # Pattern 7: name and amount in one LINE
        joined = _JOINED.fullmatch(" ".join(row.texts))
        if joined is None:
            return None
        amount = parse_amount(joined.group(2))
        name = joined.group(1)
    if amount is None:
        return None
    return LineItem(name=name, amount=amount)
