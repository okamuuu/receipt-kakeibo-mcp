import pytest

from receipt_kakeibo.textract_items import parse_amount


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
