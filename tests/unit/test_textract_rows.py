import json
from pathlib import Path

from receipt_kakeibo.textract_rows import Line, Row, group_rows, to_lines

FIXTURES = Path(__file__).parent.parent / "fixtures" / "receipts"


def aeon_rows() -> list[Row]:
    response = json.loads(
        (FIXTURES / "aeon-style-20261204.textract.json").read_text(encoding="utf-8")
    )
    return group_rows(to_lines(response["Blocks"]))


def test_left_and_right_at_the_same_height_become_one_row() -> None:
    lines = [
        Line("288", top=0.297, left=0.551, height=0.017),
        Line("TV ビタミンD入たまご", top=0.295, left=0.327, height=0.017),
        Line("あさりの炊き込みご飯", top=0.312, left=0.326, height=0.017),
    ]
    assert group_rows(lines) == [
        Row(("TV ビタミンD入たまご", "288")),
        Row(("あさりの炊き込みご飯",)),
    ]


def test_item_rows_of_the_aeon_receipt() -> None:
    rows = aeon_rows()
    start = rows.index(Row(("有料 レジ袋 3円", "3")))
    assert rows[start : start + 12] == [
        Row(("有料 レジ袋 3円", "3")),
        Row(("TV ビタミンD入たまご", "288")),
        Row(("あさりの炊き込みご飯", "358")),
        Row(("さつまいも", "298")),
        Row(("唐揚げ唐王 中", "483")),
        Row(("夕カノ 国産丸大豆納豆", "158")),  # Textract misreads タ as 夕
        Row(("アボカド", "198")),
        Row(("(1個 X 単198)",)),
        Row(("ミニトマト", "178")),
        Row(("石窯全粒粉カンパーニュ", "328")),
        Row(("種のレタス", "198")),  # Textract drops the leading 3
        Row(("小 計", "¥2,490")),
    ]
