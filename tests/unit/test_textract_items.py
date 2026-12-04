import pytest

from receipt_kakeibo.models import LineItem
from receipt_kakeibo.textract_items import extract_items, parse_amount
from receipt_kakeibo.textract_rows import Row


def rows(*texts: tuple[str, ...]) -> list[Row]:
    return [Row(t) for t in texts]


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("288", 288),
        ("¥2,490", 2490),
        ("¥2, 688", 2688),  # Textract puts a space inside the number
        ("￥198", 198),
        ("288※", 288),
        ("-50", -50),
    ],
)
def test_parse_amount(text: str, expected: int) -> None:
    assert parse_amount(text) == expected


@pytest.mark.parametrize("text", ["13:00", "(1個 X 単198)", "額", "", "¥"])
def test_parse_amount_returns_none_for_other_text(text: str) -> None:
    assert parse_amount(text) is None


def test_items_are_rows_between_the_header_and_the_subtotal() -> None:
    result = extract_items(
        rows(
            ("レジ 0144 2026/12/ 4(金) 13:00",),
            ("取0184 責: 14",),
            ("さつまいも", "298"),
            ("ミニトマト", "178"),
            ("小 計", "¥476"),
            ("外税 8%", "¥38"),
            ("合 計", "¥514"),
        )
    )
    assert result == (LineItem("さつまいも", 298), LineItem("ミニトマト", 178))


def test_total_ends_the_items_when_there_is_no_subtotal() -> None:
    result = extract_items(rows(("さつまいも", "298"), ("合 計", "¥298"), ("お釣り", "¥0")))
    assert result == (LineItem("さつまいも", 298),)


def test_quantity_row_sets_the_quantity_of_the_item_above() -> None:
    result = extract_items(
        rows(("アボカド", "396"), ("(2個 X 単198)",), ("ミニトマト", "178"), ("小 計", "¥574"))
    )
    assert result == (LineItem("アボカド", 396, quantity=2), LineItem("ミニトマト", 178))


def test_digits_in_the_name_are_not_the_amount() -> None:
    result = extract_items(rows(("有料 レジ袋 3円", "3"), ("小 計", "¥3")))
    assert result == (LineItem("有料 レジ袋 3円", 3),)


def test_name_and_amount_joined_in_one_line() -> None:
    result = extract_items(rows(("さつまいも", "298"), ("ミニトマト 178",), ("小 計", "¥476")))
    assert result == (LineItem("さつまいも", 298), LineItem("ミニトマト", 178))


def test_discount_row_is_a_negative_item() -> None:
    result = extract_items(rows(("さつまいも", "298"), ("値引", "-50"), ("小 計", "¥248")))
    assert result == (LineItem("さつまいも", 298), LineItem("値引", -50))


def test_no_items_when_no_row_has_an_amount() -> None:
    assert extract_items(rows(("領収証",), ("小 計", "¥0"))) == ()
