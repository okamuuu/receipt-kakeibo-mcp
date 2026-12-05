"""Read the saved Textract responses end to end and compare with the expected values."""

import json
from datetime import date, time
from pathlib import Path
from typing import Any

from receipt_kakeibo.models import LineItem, check_consistency
from receipt_kakeibo.textract_checks import check_amounts
from receipt_kakeibo.textract_receipt import extract_receipt

FIXTURES = Path(__file__).parent.parent / "fixtures" / "receipts"


def load(name: str) -> Any:
    return json.loads((FIXTURES / name).read_text(encoding="utf-8"))


def test_aeon_style_20261204() -> None:
    response = load("aeon-style-20261204.textract.json")
    expected = load("aeon-style-20261204.expected.json")

    receipt = extract_receipt(response["Blocks"])

    # Receipt-level values are read correctly
    assert receipt.store == expected["store"]
    assert receipt.purchased_on == date.fromisoformat(expected["purchased_on"])
    assert receipt.purchased_at_time == time.fromisoformat(expected["purchased_at_time"])
    assert receipt.total == expected["total"]
    assert receipt.tax == expected["tax"]

    # Amounts and quantities of the items are read correctly
    items = receipt.items
    want = [LineItem(**item) for item in expected["items"]]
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

    # Tax is added outside the items (2,490 + 198 = 2,688), and create_receipt accepts that
    assert check_consistency(receipt) == []

    # Every amount on the receipt adds up: items, subtotal, taxable bases, tax and total
    assert check_amounts(response["Blocks"]) == []


def test_aeon_style_20261205() -> None:
    response = load("aeon-style-20261205.textract.json")
    expected = load("aeon-style-20261205.expected.json")

    receipt = extract_receipt(response["Blocks"])

    assert receipt.store == expected["store"]
    assert receipt.purchased_on == date.fromisoformat(expected["purchased_on"])
    assert receipt.purchased_at_time == time.fromisoformat(expected["purchased_at_time"])
    assert receipt.total == expected["total"]
    assert receipt.tax == expected["tax"]

    # All four items are read without misreadings
    assert list(receipt.items) == [LineItem(**item) for item in expected["items"]]

    # Tax is added outside the items (1,057 + 84 = 1,141)
    assert check_consistency(receipt) == []
    assert check_amounts(response["Blocks"]) == []
