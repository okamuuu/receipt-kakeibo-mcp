from datetime import date, datetime, time, timedelta

import pytest

from receipt_kakeibo.clock import JST, FixedClock
from receipt_kakeibo.errors import InvalidInput, QuotaExceeded, ReceiptNotFound
from receipt_kakeibo.models import LineItem, ReceiptInput
from receipt_kakeibo.quota import Limits
from receipt_kakeibo.repository import (
    InMemoryReceiptRepository,
    InMemoryUsageRepository,
    ReceiptQuery,
)
from receipt_kakeibo.service import Caller, ReceiptService


class SequentialIds:
    def __init__(self) -> None:
        self._n = 0

    def __call__(self) -> str:
        self._n += 1
        return f"r{self._n:04d}"


ALICE = Caller("alice")
BOB = Caller("bob")
ADMIN = Caller("admin", is_admin=True)


@pytest.fixture
def clock() -> FixedClock:
    return FixedClock(datetime(2026, 11, 19, 10, 0, tzinfo=JST))


@pytest.fixture
def service(clock: FixedClock) -> ReceiptService:
    return ReceiptService(
        receipts=InMemoryReceiptRepository(),
        usage=InMemoryUsageRepository(),
        clock=clock,
        new_id=SequentialIds(),
        limits=Limits(monthly_calls=3, max_receipts=2),
    )


def data(day: int = 3, total: int = 1000, **kw) -> ReceiptInput:
    return ReceiptInput(store="スーパーA", purchased_on=date(2026, 11, day), total=total, **kw)


class TestRegister:
    def test_create_and_get(self, service: ReceiptService) -> None:
        saved = service.create(ALICE, data(tax=80))
        assert saved.warnings == []
        got = service.get(ALICE, saved.receipt.receipt_id)
        assert got.tax == 80
        assert got.user_id == "alice"

    def test_returns_warning_but_still_saves(self, service: ReceiptService) -> None:
        saved = service.create(ALICE, data(total=1000, items=(LineItem("牛乳", 900),)))
        assert len(saved.warnings) == 1
        assert service.get(ALICE, saved.receipt.receipt_id)

    def test_warns_on_possible_duplicate_but_still_saves(self, service: ReceiptService) -> None:
        first = service.create(ADMIN, data())
        second = service.create(ADMIN, data())
        [warning] = second.warnings
        assert "same store, date and total" in warning
        assert first.receipt.receipt_id in warning
        assert service.get(ADMIN, second.receipt.receipt_id)

    @pytest.mark.parametrize(
        "second",
        [
            data(day=4),
            data(total=1001),
            ReceiptInput(store="スーパーB", purchased_on=date(2026, 11, 3), total=1000),
        ],
        ids=["other day", "other total", "other store"],
    )
    def test_no_duplicate_warning_when_store_date_or_total_differs(
        self, service: ReceiptService, second: ReceiptInput
    ) -> None:
        service.create(ADMIN, data())
        assert service.create(ADMIN, second).warnings == []

    def test_no_duplicate_warning_when_both_times_differ(self, service: ReceiptService) -> None:
        service.create(ADMIN, data(purchased_at_time=time(10, 0)))
        saved = service.create(ADMIN, data(purchased_at_time=time(18, 30)))
        assert saved.warnings == []

    def test_duplicate_warning_when_one_time_is_missing(self, service: ReceiptService) -> None:
        # Without a time on one side, the two may still be the same receipt
        service.create(ADMIN, data(purchased_at_time=time(10, 0)))
        saved = service.create(ADMIN, data())
        assert len(saved.warnings) == 1

    def test_no_duplicate_warning_across_users(self, service: ReceiptService) -> None:
        service.create(ALICE, data())
        assert service.create(BOB, data()).warnings == []

    def test_receipt_limit_boundary(self, service: ReceiptService) -> None:
        service.create(ALICE, data())
        service.create(ALICE, data())  # 上限2件ちょうどは保存できる
        with pytest.raises(QuotaExceeded, match="stored receipts"):
            service.create(ALICE, data())

    def test_receipt_limit_is_per_user(self, service: ReceiptService) -> None:
        service.create(ALICE, data())
        service.create(ALICE, data())
        service.create(BOB, data())

    def test_admin_has_no_receipt_limit(self, service: ReceiptService) -> None:
        for _ in range(5):
            service.create(ADMIN, data())


class TestIsolation:
    """他の利用者のレシートは「存在しない」として扱う（FR-02）。"""

    def test_cannot_get_others_receipt(self, service: ReceiptService) -> None:
        rid = service.create(ALICE, data()).receipt.receipt_id
        with pytest.raises(ReceiptNotFound):
            service.get(BOB, rid)

    def test_cannot_update_others_receipt(self, service: ReceiptService) -> None:
        rid = service.create(ALICE, data()).receipt.receipt_id
        with pytest.raises(ReceiptNotFound):
            service.update(BOB, rid, {"total": 1})
        assert service.get(ALICE, rid).total == 1000

    def test_cannot_delete_others_receipt(self, service: ReceiptService) -> None:
        rid = service.create(ALICE, data()).receipt.receipt_id
        with pytest.raises(ReceiptNotFound):
            service.delete(BOB, rid)
        assert service.get(ALICE, rid)

    def test_search_only_returns_own(self, service: ReceiptService) -> None:
        service.create(ALICE, data())
        service.create(BOB, data())
        page = service.search(BOB, ReceiptQuery())
        assert [r.user_id for r in page.receipts] == ["bob"]


class TestUpdate:
    def test_partial_update_keeps_other_fields(
        self, service: ReceiptService, clock: FixedClock
    ) -> None:
        saved = service.create(ALICE, data(total=1000, tax=80))
        clock.advance(timedelta(minutes=5))
        updated = service.update(ALICE, saved.receipt.receipt_id, {"total": 1200}).receipt
        assert updated.total == 1200
        assert updated.tax == 80
        assert updated.created_at == saved.receipt.created_at
        assert updated.updated_at == saved.receipt.created_at + timedelta(minutes=5)

    def test_partial_update_keeps_purchased_at_time(self, service: ReceiptService) -> None:
        rid = service.create(ALICE, data(purchased_at_time=time(18, 5))).receipt.receipt_id
        updated = service.update(ALICE, rid, {"total": 1200}).receipt
        assert updated.purchased_at_time == time(18, 5)

    def test_moving_purchase_date_keeps_it_searchable(self, service: ReceiptService) -> None:
        rid = service.create(ALICE, data(day=3)).receipt.receipt_id
        service.update(ALICE, rid, {"purchased_on": date(2026, 11, 20)})
        page = service.search(ALICE, ReceiptQuery(date_from=date(2026, 11, 20)))
        assert [r.receipt_id for r in page.receipts] == [rid]

    def test_rejects_unknown_field(self, service: ReceiptService) -> None:
        rid = service.create(ALICE, data()).receipt.receipt_id
        with pytest.raises(InvalidInput, match="user_id"):
            service.update(ALICE, rid, {"user_id": "bob"})

    def test_rejects_empty_changes(self, service: ReceiptService) -> None:
        rid = service.create(ALICE, data()).receipt.receipt_id
        with pytest.raises(InvalidInput):
            service.update(ALICE, rid, {})

    def test_validates_merged_result(self, service: ReceiptService) -> None:
        rid = service.create(ALICE, data(total=1000, tax=80)).receipt.receipt_id
        with pytest.raises(InvalidInput, match="tax"):
            service.update(ALICE, rid, {"total": 50})


class TestDelete:
    def test_delete_frees_quota(self, service: ReceiptService) -> None:
        rid = service.create(ALICE, data()).receipt.receipt_id
        service.create(ALICE, data())
        service.delete(ALICE, rid)
        service.create(ALICE, data())
        with pytest.raises(ReceiptNotFound):
            service.get(ALICE, rid)


class TestSearch:
    def test_newest_first_with_paging(self, service: ReceiptService) -> None:
        for day in (1, 2, 3):
            service.create(ADMIN, data(day=day))
        first = service.search(ADMIN, ReceiptQuery(limit=2))
        assert [r.purchased_on.day for r in first.receipts] == [3, 2]
        second = service.search(ADMIN, ReceiptQuery(limit=2, cursor=first.next_cursor))
        assert [r.purchased_on.day for r in second.receipts] == [1]
        assert second.next_cursor is None

    def test_rejects_reversed_period(self, service: ReceiptService) -> None:
        with pytest.raises(InvalidInput, match="date_from"):
            service.search(
                ALICE, ReceiptQuery(date_from=date(2026, 11, 2), date_to=date(2026, 11, 1))
            )

    @pytest.mark.parametrize("limit", [0, 101])
    def test_rejects_page_size_out_of_range(self, service: ReceiptService, limit: int) -> None:
        with pytest.raises(InvalidInput, match="limit"):
            service.search(ALICE, ReceiptQuery(limit=limit))


class TestSummarize:
    def test_reads_all_pages_within_period(self, service: ReceiptService) -> None:
        for day in range(1, 30):
            service.create(ADMIN, data(day=day, total=100))
        result = service.summarize(ADMIN, date(2026, 11, 1), date(2026, 11, 28))
        assert (result.total, result.count) == (2800, 28)


class TestCallQuota:
    def test_monthly_call_limit_boundary(self, service: ReceiptService) -> None:
        for _ in range(3):  # 上限3回ちょうどまでは通る
            service.increment_usage(ALICE)
        with pytest.raises(QuotaExceeded) as exc:
            service.increment_usage(ALICE)
        assert exc.value.resets_on == date(2026, 12, 1)
        assert "2026-12-01" in str(exc.value)

    def test_resets_next_month(self, service: ReceiptService, clock: FixedClock) -> None:
        for _ in range(3):
            service.increment_usage(ALICE)
        clock.advance(timedelta(days=12))  # 12月1日 10:00
        service.increment_usage(ALICE)

    def test_admin_is_not_limited(self, service: ReceiptService) -> None:
        for _ in range(10):
            service.increment_usage(ADMIN)

    def test_usage_report(self, service: ReceiptService) -> None:
        service.increment_usage(ALICE)
        service.create(ALICE, data())
        usage = service.usage(ALICE)
        assert (usage.month, usage.calls, usage.calls_limit) == ("2026-11", 1, 3)
        assert (usage.receipts, usage.receipts_limit) == (1, 2)
        assert usage.resets_on == date(2026, 12, 1)

    def test_admin_usage_has_no_limits(self, service: ReceiptService) -> None:
        usage = service.usage(ADMIN)
        assert usage.calls_limit is None
        assert usage.receipts_limit is None
