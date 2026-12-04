from typing import Any

from receipt_kakeibo.textract_checks import check_amounts


def receipt_blocks(*rows: tuple[str, ...]) -> list[Any]:
    """LINE blocks laid out like a receipt: one row per tuple, left to right."""
    blocks = []
    for i, texts in enumerate(rows):
        for j, text in enumerate(texts):
            box = {"Top": 0.1 + i * 0.02, "Left": 0.3 + j * 0.25, "Height": 0.017, "Width": 0.1}
            blocks.append({"BlockType": "LINE", "Text": text, "Geometry": {"BoundingBox": box}})
    return blocks


def aeon(**replace: str) -> list[Any]:
    """The rows of the AEON receipt, with some amounts replaced to simulate misreads."""
    amounts = {"tomato": "178", "base8": "¥2,487", "tax8": "¥198", "total": "¥2, 688"}
    amounts.update(replace)
    return receipt_blocks(
        ("レジ 0144 2026/12/ 4(金) 13:00",),
        ("有料 レジ袋 3円", "3"),
        ("TV ビタミンD入たまご", "288"),
        ("あさりの炊き込みご飯", "358"),
        ("さつまいも", "298"),
        ("唐揚げ唐王 中", "483"),
        ("夕カノ 国産丸大豆納豆", "158"),
        ("アボカド", "198"),
        ("(1個 X 単198)",),
        ("ミニトマト", amounts["tomato"]),
        ("石窯全粒粉カンパーニュ", "328"),
        ("種のレタス", "198"),
        ("小 計", "¥2,490"),
        ("外税 8%対象額", amounts["base8"]),
        ("外税 8%", amounts["tax8"]),
        ("外税10%対象額", "¥3"),
        ("外税10%", "¥0"),
        ("合 計", amounts["total"]),
    )


def test_aeon_receipt_adds_up() -> None:
    assert check_amounts(aeon()) == []


def test_misread_item_amount() -> None:
    assert check_amounts(aeon(tomato="173")) == [
        "sum of items (2,485 yen) does not match subtotal (2,490 yen)"
    ]


def test_misread_taxable_base() -> None:
    assert check_amounts(aeon(base8="¥2,437")) == [
        "sum of taxable bases (2,440 yen) does not match subtotal (2,490 yen)",
        "外税 8% (198 yen) does not match the taxable base (2,437 yen)",
    ]


def test_misread_tax() -> None:
    assert check_amounts(aeon(tax8="¥196")) == [
        "外税 8% (196 yen) does not match the taxable base (2,487 yen)",
        "subtotal (2,490 yen) plus tax (196 yen) does not match total (2,688 yen)",
    ]


def test_misread_total() -> None:
    assert check_amounts(aeon(total="¥2,638")) == [
        "subtotal (2,490 yen) plus tax (198 yen) does not match total (2,638 yen)"
    ]


def test_rounding_up_the_tax_is_allowed() -> None:
    # 2,487 x 8% = 198.96: 198 (round down) and 199 (round off, round up) both pass
    assert check_amounts(aeon(tax8="¥199", total="¥2, 689")) == []


def test_tax_included_receipt() -> None:
    blocks = receipt_blocks(
        ("さつまいも", "540"),
        ("ミニトマト", "540"),
        ("小 計", "¥1,080"),
        ("内税 8%対象額", "¥1,080"),
        ("内税 8%", "¥80"),  # 1,080 x 8 / 108 = 80
        ("合 計", "¥1,080"),
    )
    assert check_amounts(blocks) == []


def test_receipt_without_subtotal_or_tax_rows() -> None:
    blocks = receipt_blocks(("さつまいも", "298"), ("合 計", "¥298"))
    assert check_amounts(blocks) == []
