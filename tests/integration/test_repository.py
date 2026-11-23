"""リポジトリの共通の振る舞い。メモリ実装と DynamoDB 実装（moto）の両方で同じテストを流す。"""

from collections.abc import Iterator
from dataclasses import replace
from datetime import date, datetime, time

import boto3
import pytest
from moto import mock_aws

from receipt_kakeibo.clock import JST
from receipt_kakeibo.dynamodb import (
    DynamoDBReceiptRepository,
    DynamoDBUsageRepository,
    receipts_table_definition,
    usage_table_definition,
)
from receipt_kakeibo.errors import InvalidInput
from receipt_kakeibo.models import LineItem, Receipt
from receipt_kakeibo.repository import (
    InMemoryReceiptRepository,
    InMemoryUsageRepository,
    ReceiptQuery,
    ReceiptRepository,
    UsageRepository,
)

NOW = datetime(2026, 11, 19, 10, 0, tzinfo=JST)


@pytest.fixture
def dynamodb_tables(monkeypatch: pytest.MonkeyPatch) -> Iterator[tuple[object, object]]:
    """(receipts table, usage table) on moto."""
    monkeypatch.setenv("AWS_DEFAULT_REGION", "ap-northeast-1")
    monkeypatch.setenv("AWS_ACCESS_KEY_ID", "testing")
    monkeypatch.setenv("AWS_SECRET_ACCESS_KEY", "testing")
    with mock_aws():
        resource = boto3.resource("dynamodb")
        resource.create_table(**receipts_table_definition("receipts-test"))
        resource.create_table(**usage_table_definition("usage-test"))
        yield resource.Table("receipts-test"), resource.Table("usage-test")


@pytest.fixture
def receipts_table(dynamodb_tables: tuple[object, object]) -> object:
    return dynamodb_tables[0]


@pytest.fixture(params=["memory", "dynamodb"])
def repos(request: pytest.FixtureRequest) -> tuple[ReceiptRepository, UsageRepository]:
    if request.param == "memory":
        return InMemoryReceiptRepository(), InMemoryUsageRepository()
    receipts_table, usage_table = request.getfixturevalue("dynamodb_tables")
    return DynamoDBReceiptRepository(receipts_table), DynamoDBUsageRepository(usage_table)


@pytest.fixture
def receipts(repos: tuple[ReceiptRepository, UsageRepository]) -> ReceiptRepository:
    return repos[0]


@pytest.fixture
def usage(repos: tuple[ReceiptRepository, UsageRepository]) -> UsageRepository:
    return repos[1]


def make(rid: str, *, user: str = "alice", day: int = 3, **kw) -> Receipt:
    values = {
        "receipt_id": rid,
        "user_id": user,
        "store": "スーパーA",
        "purchased_on": date(2026, 11, day),
        "total": 1080,
        "created_at": NOW,
        "updated_at": NOW,
    }
    values.update(kw)
    return Receipt(**values)


class TestReceiptRepository:
    def test_round_trip_keeps_all_fields(self, receipts: ReceiptRepository) -> None:
        original = make(
            "r1",
            tax=80,
            items=(LineItem("牛乳", 280, 2), LineItem("値引き", -30)),
            purchased_at_time=time(18, 5),
        )
        assert receipts.add(original, max_count=None)
        assert receipts.get("alice", "r1") == original

    def test_round_trip_without_tax_or_items(self, receipts: ReceiptRepository) -> None:
        original = make("r1")
        receipts.add(original, max_count=None)
        assert receipts.get("alice", "r1") == original

    def test_get_missing_and_other_users(self, receipts: ReceiptRepository) -> None:
        receipts.add(make("r1"), max_count=None)
        assert receipts.get("alice", "nope") is None
        assert receipts.get("bob", "r1") is None

    def test_max_count_boundary(self, receipts: ReceiptRepository) -> None:
        assert receipts.add(make("r1"), max_count=2)
        assert receipts.add(make("r2"), max_count=2)
        assert not receipts.add(make("r3"), max_count=2)
        assert receipts.count("alice") == 2
        assert receipts.get("alice", "r3") is None

    def test_count_is_per_user(self, receipts: ReceiptRepository) -> None:
        receipts.add(make("r1"), max_count=1)
        assert receipts.add(make("r2", user="bob"), max_count=1)
        assert (receipts.count("alice"), receipts.count("bob"), receipts.count("carol")) == (
            1,
            1,
            0,
        )

    def test_delete_decrements_count(self, receipts: ReceiptRepository) -> None:
        receipts.add(make("r1"), max_count=None)
        receipts.add(make("r2"), max_count=None)
        assert receipts.delete("alice", "r1")
        assert receipts.count("alice") == 1
        assert receipts.get("alice", "r1") is None

    def test_delete_missing_or_others_returns_false(self, receipts: ReceiptRepository) -> None:
        receipts.add(make("r1"), max_count=None)
        assert not receipts.delete("alice", "nope")
        assert not receipts.delete("bob", "r1")
        assert receipts.count("alice") == 1
        assert receipts.count("bob") == 0

    def test_replace_updates_date_index(self, receipts: ReceiptRepository) -> None:
        old = make("r1", day=3)
        receipts.add(old, max_count=None)
        new = replace(old, purchased_on=date(2026, 11, 25), total=2000)
        receipts.replace(old, new)
        assert receipts.get("alice", "r1") == new
        assert receipts.count("alice") == 1
        on_3rd = receipts.query("alice", ReceiptQuery(date_to=date(2026, 11, 3)))
        on_25th = receipts.query("alice", ReceiptQuery(date_from=date(2026, 11, 25)))
        assert on_3rd.receipts == ()
        assert [r.total for r in on_25th.receipts] == [2000]


class TestQuery:
    @pytest.fixture(autouse=True)
    def seed(self, receipts: ReceiptRepository) -> None:
        receipts.add(make("a", day=1, store="スーパーA"), max_count=None)
        receipts.add(make("b", day=2, store="コンビニB"), max_count=None)
        receipts.add(make("c", day=2, store="スーパーA"), max_count=None)
        receipts.add(make("d", day=5, store="カフェC"), max_count=None)
        receipts.add(make("x", user="bob", day=2), max_count=None)

    @staticmethod
    def ids(page) -> list[str]:
        return [r.receipt_id for r in page.receipts]

    def test_newest_first(self, receipts: ReceiptRepository) -> None:
        assert self.ids(receipts.query("alice", ReceiptQuery())) == ["d", "c", "b", "a"]

    def test_date_range_is_inclusive(self, receipts: ReceiptRepository) -> None:
        q = ReceiptQuery(date_from=date(2026, 11, 2), date_to=date(2026, 11, 2))
        assert self.ids(receipts.query("alice", q)) == ["c", "b"]

    def test_store_filter(self, receipts: ReceiptRepository) -> None:
        by_store = receipts.query("alice", ReceiptQuery(store_contains="スーパー"))
        assert self.ids(by_store) == ["c", "a"]

    def test_paging_visits_every_receipt_once(self, receipts: ReceiptRepository) -> None:
        seen: list[str] = []
        cursor = None
        for _ in range(10):
            page = receipts.query("alice", ReceiptQuery(limit=3, cursor=cursor))
            seen.extend(self.ids(page))
            cursor = page.next_cursor
            if cursor is None:
                break
        assert seen == ["d", "c", "b", "a"]

    def test_no_cursor_when_page_is_exactly_full(self, receipts: ReceiptRepository) -> None:
        page = receipts.query("alice", ReceiptQuery(limit=4))
        assert len(page.receipts) == 4
        assert page.next_cursor is None

    def test_paging_with_filter(self, receipts: ReceiptRepository) -> None:
        q = ReceiptQuery(store_contains="スーパー", limit=1)
        first = receipts.query("alice", q)
        second = receipts.query("alice", replace(q, cursor=first.next_cursor))
        assert (self.ids(first), self.ids(second)) == (["c"], ["a"])
        assert second.next_cursor is None


class TestDynamoDBCursor:
    """他の利用者のパーティションを指すカーソルで、他人のデータを読めないこと。"""

    def test_rejects_cursor_for_another_user(self, receipts_table: object) -> None:
        repo = DynamoDBReceiptRepository(receipts_table)
        for i in range(3):
            repo.add(make(f"b{i}", user="bob", day=i + 1), max_count=None)
        cursor = repo.query("bob", ReceiptQuery(limit=1)).next_cursor
        assert cursor is not None
        with pytest.raises(InvalidInput):
            repo.query("alice", ReceiptQuery(cursor=cursor))

    @pytest.mark.parametrize("cursor", ["not-base64!", "e30=", "WyJhIl0="])
    def test_rejects_malformed_cursor(self, receipts_table: object, cursor: str) -> None:
        repo = DynamoDBReceiptRepository(receipts_table)
        with pytest.raises(InvalidInput):
            repo.query("alice", ReceiptQuery(cursor=cursor))


class TestUsageRepository:
    def test_counts_per_user_and_month(self, usage: UsageRepository) -> None:
        assert usage.try_increment("alice", "2026-11", limit=None) == 1
        assert usage.try_increment("alice", "2026-11", limit=None) == 2
        assert usage.try_increment("alice", "2026-12", limit=None) == 1
        assert usage.try_increment("bob", "2026-11", limit=None) == 1
        assert usage.get("alice", "2026-11") == 2
        assert usage.get("carol", "2026-11") == 0

    def test_limit_boundary(self, usage: UsageRepository) -> None:
        assert usage.try_increment("alice", "2026-11", limit=2) == 1
        assert usage.try_increment("alice", "2026-11", limit=2) == 2
        assert usage.try_increment("alice", "2026-11", limit=2) is None
        assert usage.get("alice", "2026-11") == 2
