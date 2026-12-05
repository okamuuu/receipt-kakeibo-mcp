from datetime import UTC, date, time

import pytest

from receipt_kakeibo.errors import InvalidInput
from receipt_kakeibo.models import (
    MAX_AMOUNT,
    MAX_STORE_LENGTH,
    LineItem,
    ReceiptInput,
    check_consistency,
)


def make_input(**overrides) -> ReceiptInput:
    values = {"store": "スーパーA", "purchased_on": date(2026, 11, 3), "total": 1080}
    values.update(overrides)
    return ReceiptInput(**values)


class TestReceiptInput:
    @pytest.mark.parametrize("store", ["", "   "])
    def test_rejects_blank_store(self, store: str) -> None:
        with pytest.raises(InvalidInput, match="store"):
            make_input(store=store)

    def test_store_length_boundary(self) -> None:
        make_input(store="あ" * MAX_STORE_LENGTH)
        with pytest.raises(InvalidInput, match="store"):
            make_input(store="あ" * (MAX_STORE_LENGTH + 1))

    @pytest.mark.parametrize("total", [0, MAX_AMOUNT])
    def test_accepts_total_at_boundaries(self, total: int) -> None:
        assert make_input(total=total).total == total

    @pytest.mark.parametrize("total", [-1, MAX_AMOUNT + 1])
    def test_rejects_total_out_of_range(self, total: int) -> None:
        with pytest.raises(InvalidInput, match="total"):
            make_input(total=total)

    @pytest.mark.parametrize("total", [100.5, "100", True])
    def test_rejects_non_integer_total(self, total: object) -> None:
        with pytest.raises(InvalidInput, match="integer"):
            make_input(total=total)

    def test_rejects_tax_above_total(self) -> None:
        with pytest.raises(InvalidInput, match="tax"):
            make_input(total=100, tax=101)

    def test_purchased_at_time_is_optional(self) -> None:
        assert make_input().purchased_at_time is None
        assert make_input(purchased_at_time=time(18, 5)).purchased_at_time == time(18, 5)

    @pytest.mark.parametrize("t", [time(18, 5, 30), time(18, 5, 0, 1), time(18, 5, tzinfo=UTC)])
    def test_rejects_purchased_at_time_finer_than_minutes(self, t: time) -> None:
        with pytest.raises(InvalidInput, match="purchased_at_time"):
            make_input(purchased_at_time=t)


class TestLineItem:
    def test_allows_negative_amount_for_discounts(self) -> None:
        assert LineItem(name="値引き", amount=-50).amount == -50

    @pytest.mark.parametrize("quantity", [0, 10000])
    def test_rejects_quantity_out_of_range(self, quantity: int) -> None:
        with pytest.raises(InvalidInput, match="quantity"):
            LineItem(name="牛乳", amount=200, quantity=quantity)


class TestCheckConsistency:
    def test_no_warning_without_items(self) -> None:
        assert check_consistency(make_input()) == []

    def test_no_warning_when_items_match_total(self) -> None:
        items = (LineItem("牛乳", 280), LineItem("パン", 850))
        assert check_consistency(make_input(total=1130, items=items)) == []

    def test_no_warning_when_items_plus_tax_match_total(self) -> None:
        # Tax-exclusive prices: the receipt from 2026-12-05 (1,057 + 84 = 1,141)
        items = (
            LineItem("レジ袋", 3),
            LineItem("鶏の黒酢あん弁当", 398),
            LineItem("五ツ星トンカツ", 398),
            LineItem("さば塩焼き", 258),
        )
        assert check_consistency(make_input(total=1141, tax=84, items=items)) == []

    def test_no_warning_when_tax_is_included_in_items(self) -> None:
        items = (LineItem("牛乳", 280), LineItem("パン", 850))
        assert check_consistency(make_input(total=1130, tax=83, items=items)) == []

    def test_warns_when_items_plus_tax_do_not_match_total(self) -> None:
        items = (LineItem("牛乳", 280), LineItem("パン", 850))
        [warning] = check_consistency(make_input(total=1300, tax=90, items=items))
        assert "1,130 yen" in warning
        assert "1,300 yen" in warning

    def test_warns_when_items_do_not_match_total(self) -> None:
        items = (LineItem("牛乳", 280), LineItem("パン", 850))
        [warning] = check_consistency(make_input(total=1200, items=items))
        assert "1,130 yen" in warning
        assert "1,200 yen" in warning
