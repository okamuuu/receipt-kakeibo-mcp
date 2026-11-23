"""保存先のインターフェースと、メモリ上の実装。

AWS とローカルの MCP サーバーでは dynamodb.py の実装を使う。メモリ上の実装は単体テストに使う。
"""

from collections import defaultdict
from dataclasses import dataclass
from datetime import date
from typing import Protocol

from receipt_kakeibo.models import Receipt


@dataclass(frozen=True)
class ReceiptQuery:
    date_from: date | None = None
    date_to: date | None = None
    store_contains: str | None = None
    limit: int = 20
    cursor: str | None = None


@dataclass(frozen=True)
class ReceiptPage:
    receipts: tuple[Receipt, ...]
    next_cursor: str | None


class ReceiptRepository(Protocol):
    def add(self, receipt: Receipt, *, max_count: int | None) -> bool:
        """保存する。件数が max_count に達していれば保存せず False を返す。

        件数の確認と保存は同時実行でも上限を超えないように行う。
        """
        ...

    def get(self, user_id: str, receipt_id: str) -> Receipt | None: ...

    def replace(self, old: Receipt, new: Receipt) -> None:
        """old を new で置き換える。購入日が変わっても検索できるようにする。"""
        ...

    def delete(self, user_id: str, receipt_id: str) -> bool:
        """削除する。存在しなければ False を返す。"""
        ...

    def query(self, user_id: str, query: ReceiptQuery) -> ReceiptPage:
        """購入日の新しい順に返す。"""
        ...

    def count(self, user_id: str) -> int: ...


class UsageRepository(Protocol):
    def try_increment(self, user_id: str, month: str, *, limit: int | None) -> int | None:
        """その月の呼び出し回数を1増やし、増やした後の回数を返す。

        limit に達していれば増やさずに None を返す。同時実行でも上限を超えない。
        """
        ...

    def get(self, user_id: str, month: str) -> int: ...


class InMemoryReceiptRepository:
    def __init__(self) -> None:
        self._items: dict[tuple[str, str], Receipt] = {}

    def add(self, receipt: Receipt, *, max_count: int | None) -> bool:
        if max_count is not None and self.count(receipt.user_id) >= max_count:
            return False
        self._items[(receipt.user_id, receipt.receipt_id)] = receipt
        return True

    def get(self, user_id: str, receipt_id: str) -> Receipt | None:
        return self._items.get((user_id, receipt_id))

    def replace(self, old: Receipt, new: Receipt) -> None:
        del self._items[(old.user_id, old.receipt_id)]
        self._items[(new.user_id, new.receipt_id)] = new

    def delete(self, user_id: str, receipt_id: str) -> bool:
        return self._items.pop((user_id, receipt_id), None) is not None

    def query(self, user_id: str, query: ReceiptQuery) -> ReceiptPage:
        matched = [
            r
            for (uid, _), r in self._items.items()
            if uid == user_id
            and (query.date_from is None or r.purchased_on >= query.date_from)
            and (query.date_to is None or r.purchased_on <= query.date_to)
            and (query.store_contains is None or query.store_contains in r.store)
        ]
        matched.sort(key=lambda r: (r.purchased_on, r.receipt_id), reverse=True)
        start = int(query.cursor) if query.cursor else 0
        end = start + query.limit
        next_cursor = str(end) if end < len(matched) else None
        return ReceiptPage(tuple(matched[start:end]), next_cursor)

    def count(self, user_id: str) -> int:
        return sum(1 for uid, _ in self._items if uid == user_id)


class InMemoryUsageRepository:
    def __init__(self) -> None:
        self._counts: dict[tuple[str, str], int] = defaultdict(int)

    def try_increment(self, user_id: str, month: str, *, limit: int | None) -> int | None:
        key = (user_id, month)
        if limit is not None and self._counts[key] >= limit:
            return None
        self._counts[key] += 1
        return self._counts[key]

    def get(self, user_id: str, month: str) -> int:
        return self._counts.get((user_id, month), 0)
