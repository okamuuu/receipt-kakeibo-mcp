from receipt_kakeibo.textract_receipt import find_tax, find_total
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
