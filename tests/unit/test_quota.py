from datetime import UTC, date, datetime

import pytest

from receipt_kakeibo.clock import JST
from receipt_kakeibo.quota import month_key, reset_date


@pytest.mark.parametrize(
    ("now", "expected"),
    [
        (datetime(2026, 11, 19, 12, 0, tzinfo=JST), date(2026, 12, 1)),
        (datetime(2026, 12, 31, 23, 59, tzinfo=JST), date(2027, 1, 1)),
    ],
)
def test_reset_date_is_first_of_next_month(now: datetime, expected: date) -> None:
    assert reset_date(now) == expected


def test_month_uses_japan_time() -> None:
    # UTC では 10月31日だが、日本時間では 11月1日
    now = datetime(2026, 10, 31, 15, 30, tzinfo=UTC)
    assert month_key(now) == "2026-11"
    assert reset_date(now) == date(2026, 12, 1)
