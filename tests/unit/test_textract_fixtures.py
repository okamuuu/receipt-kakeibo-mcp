"""Read the saved Textract responses end to end and compare with the expected values."""

import json
from pathlib import Path
from typing import Any

from receipt_kakeibo.models import LineItem
from receipt_kakeibo.textract_items import extract_items
from receipt_kakeibo.textract_rows import group_rows, to_lines

FIXTURES = Path(__file__).parent.parent / "fixtures" / "receipts"


def load(name: str) -> Any:
    return json.loads((FIXTURES / name).read_text(encoding="utf-8"))


def test_aeon_style_20261204() -> None:
    response = load("aeon-style-20261204.textract.json")
    expected = load("aeon-style-20261204.expected.json")

    items = extract_items(group_rows(to_lines(response["Blocks"])))
    want = [LineItem(**item) for item in expected["items"]]

    # Amounts and quantities are read correctly
    assert [(i.amount, i.quantity) for i in items] == [(w.amount, w.quantity) for w in want]
    assert sum(i.amount for i in items) == 2490  # the subtotal on the receipt

    # Names differ only where Textract misreads them (pattern 8).
    # The user checks these before registering
    differences = {w.name: i.name for i, w in zip(items, want, strict=True) if i.name != w.name}
    assert differences == {
        "TVビタミンD入たまご": "TV ビタミンD入たまご",  # a space is added
        "タカノ 国産丸大豆納豆": "夕カノ 国産丸大豆納豆",  # タ is read as the kanji 夕
        "3種のレタス": "種のレタス",  # the leading 3 is dropped
    }
