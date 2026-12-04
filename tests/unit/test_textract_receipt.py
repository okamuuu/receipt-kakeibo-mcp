from datetime import date, time

import pytest

from receipt_kakeibo.textract_receipt import find_purchased_at, find_tax, find_total
from receipt_kakeibo.textract_rows import Row


def rows(*texts: tuple[str, ...]) -> list[Row]:
    return [Row(t) for t in texts]


AEON_FOOTER = rows(
    ("小 計", "¥2,490"),
    ("外税 8%対象額", "¥2,487"),
    ("外税 8%", "¥198"),
    ("外税10%対象額", "¥3"),
    ("外税10%", "¥0"),
    ("合 計", "¥2, 688"),
    ("クレジット", "¥2,688"),
)


def test_total_is_the_amount_of_the_total_row() -> None:
    assert find_total(AEON_FOOTER) == 2688


def test_no_total_row() -> None:
    assert find_total(rows(("小 計", "¥2,490"))) is None


def test_tax_is_the_sum_of_tax_per_rate_without_taxable_base() -> None:
    assert find_tax(AEON_FOOTER) == 198


def test_included_tax() -> None:
    assert find_tax(rows(("合 計", "¥1,080"), ("内税 8%", "¥80"))) == 80


def test_no_tax_row() -> None:
    assert find_tax(rows(("合 計", "¥1,080"))) is None


@pytest.mark.parametrize(
    "header",
    [
        # The masked image: date and time in one LINE
        rows(("レジ 0144 2026/12/ 4(金) 13:00",)),
        # The original image: the time is a separate LINE on the same row
        rows(("レジ 0144 2026/12/ 4(金)", "13:00")),
    ],
)
def test_date_and_time_on_the_same_row(header: list[Row]) -> None:
    assert find_purchased_at(header) == (date(2026, 12, 4), time(13, 0))


def test_phone_numbers_are_not_dates() -> None:
    result = find_purchased_at(rows(("TEL045-595-2500 FAX 045-595-2501",), ("2026年12月04日",)))
    assert result == (date(2026, 12, 4), None)


def test_no_date() -> None:
    assert find_purchased_at(rows(("領収証",), ("責: 14",))) == (None, None)
