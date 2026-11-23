from datetime import date, datetime

from receipt_kakeibo.clock import JST
from receipt_kakeibo.models import Receipt
from receipt_kakeibo.summary import summarize_by_month

NOW = datetime(2026, 11, 19, tzinfo=JST)


def receipt(rid: str, day: date, total: int) -> Receipt:
    return Receipt(
        receipt_id=rid,
        user_id="u1",
        store="店",
        purchased_on=day,
        total=total,
        created_at=NOW,
        updated_at=NOW,
    )


def test_totals_per_month_in_chronological_order() -> None:
    result = summarize_by_month(
        [
            receipt("b", date(2026, 11, 1), 3000),
            receipt("a", date(2026, 10, 5), 1000),
            receipt("c", date(2026, 11, 2), 500),
        ]
    )
    assert [(m.month, m.total, m.count) for m in result.months] == [
        ("2026-10", 1000, 1),
        ("2026-11", 3500, 2),
    ]
    assert (result.total, result.count) == (4500, 3)


def test_empty_input() -> None:
    result = summarize_by_month([])
    assert (result.months, result.total, result.count) == ((), 0, 0)
