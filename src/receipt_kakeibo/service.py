"""ツールから呼ぶ処理。利用上限の確認と、利用者ごとのデータの分離をここで行う。"""

import dataclasses
import uuid
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from datetime import date
from typing import Any

from receipt_kakeibo.clock import Clock
from receipt_kakeibo.errors import InvalidInput, QuotaExceeded, ReceiptNotFound
from receipt_kakeibo.models import Receipt, ReceiptInput, check_consistency
from receipt_kakeibo.quota import Limits, month_key, reset_date
from receipt_kakeibo.repository import (
    ReceiptPage,
    ReceiptQuery,
    ReceiptRepository,
    UsageRepository,
)
from receipt_kakeibo.summary import Summary, summarize_by_month

MAX_PAGE_SIZE = 100
UPDATABLE_FIELDS = frozenset(f.name for f in dataclasses.fields(ReceiptInput))


@dataclass(frozen=True)
class Caller:
    """認証済みの利用者。user_id は OAuth の sub。"""

    user_id: str
    is_admin: bool = False


@dataclass(frozen=True)
class SavedReceipt:
    receipt: Receipt
    warnings: list[str]


@dataclass(frozen=True)
class Usage:
    month: str
    calls: int
    calls_limit: int | None
    receipts: int
    receipts_limit: int | None
    resets_on: date


class ReceiptService:
    def __init__(
        self,
        *,
        receipts: ReceiptRepository,
        usage: UsageRepository,
        clock: Clock,
        new_id: Callable[[], str] = lambda: uuid.uuid4().hex,
        limits: Limits | None = None,
    ) -> None:
        self._receipts = receipts
        self._usage = usage
        self._clock = clock
        self._new_id = new_id
        self._limits = limits or Limits()

    def increment_usage(self, caller: Caller) -> None:
        """Add one tool call to this month's usage. Raises QuotaExceeded at the limit."""
        now = self._clock.now()
        limit = None if caller.is_admin else self._limits.monthly_calls
        count = self._usage.try_increment(caller.user_id, month_key(now), limit=limit)
        if count is None:
            raise QuotaExceeded("monthly tool calls", self._limits.monthly_calls, reset_date(now))

    def create(self, caller: Caller, data: ReceiptInput) -> SavedReceipt:
        receipt = Receipt.create(
            receipt_id=self._new_id(),
            user_id=caller.user_id,
            data=data,
            now=self._clock.now(),
        )
        # Look before saving, so the new receipt does not match itself
        duplicates = self._possible_duplicates(caller, data)
        max_count = None if caller.is_admin else self._limits.max_receipts
        added = self._receipts.add(receipt, max_count=max_count)
        if not added:
            raise QuotaExceeded("stored receipts", self._limits.max_receipts, None)
        warnings = check_consistency(data)
        if duplicates:
            ids = ", ".join(r.receipt_id for r in duplicates)
            warnings.append(
                f"a receipt with the same store, date and total already exists ({ids}). "
                "Check that this receipt is not registered twice"
            )
        return SavedReceipt(receipt, warnings)

    def _possible_duplicates(self, caller: Caller, data: ReceiptInput) -> list[Receipt]:
        """Receipts that may be the same as data: same store, date and total.

        Times are compared only when both are known; a missing time could be either.
        """
        same_day = self._all_receipts(caller, data.purchased_on, data.purchased_on)
        return [
            r
            for r in same_day
            if r.store == data.store
            and r.total == data.total
            and (
                r.purchased_at_time is None
                or data.purchased_at_time is None
                or r.purchased_at_time == data.purchased_at_time
            )
        ]

    def _all_receipts(self, caller: Caller, date_from: date, date_to: date) -> list[Receipt]:
        """Every receipt purchased in the period, reading all pages."""
        receipts: list[Receipt] = []
        cursor: str | None = None
        while True:
            page = self._receipts.query(
                caller.user_id,
                ReceiptQuery(
                    date_from=date_from, date_to=date_to, limit=MAX_PAGE_SIZE, cursor=cursor
                ),
            )
            receipts.extend(page.receipts)
            if page.next_cursor is None:
                return receipts
            cursor = page.next_cursor

    def get(self, caller: Caller, receipt_id: str) -> Receipt:
        receipt = self._receipts.get(caller.user_id, receipt_id)
        if receipt is None:
            raise ReceiptNotFound(receipt_id)
        return receipt

    def update(self, caller: Caller, receipt_id: str, changes: Mapping[str, Any]) -> SavedReceipt:
        unknown = set(changes) - UPDATABLE_FIELDS
        if unknown:
            raise InvalidInput(f"fields cannot be updated: {', '.join(sorted(unknown))}")
        if not changes:
            raise InvalidInput("changes must not be empty")
        current = self.get(caller, receipt_id)
        data = dataclasses.replace(current.to_input(), **changes)
        updated = current.updated(data, self._clock.now())
        self._receipts.replace(current, updated)
        return SavedReceipt(updated, check_consistency(data))

    def delete(self, caller: Caller, receipt_id: str) -> None:
        if not self._receipts.delete(caller.user_id, receipt_id):
            raise ReceiptNotFound(receipt_id)

    def search(self, caller: Caller, query: ReceiptQuery) -> ReceiptPage:
        _check_period(query.date_from, query.date_to)
        if not 1 <= query.limit <= MAX_PAGE_SIZE:
            raise InvalidInput(f"limit must be between 1 and {MAX_PAGE_SIZE}")
        return self._receipts.query(caller.user_id, query)

    def summarize(self, caller: Caller, date_from: date, date_to: date) -> Summary:
        _check_period(date_from, date_to)
        return summarize_by_month(self._all_receipts(caller, date_from, date_to))

    def usage(self, caller: Caller) -> Usage:
        now = self._clock.now()
        return Usage(
            month=month_key(now),
            calls=self._usage.get(caller.user_id, month_key(now)),
            calls_limit=None if caller.is_admin else self._limits.monthly_calls,
            receipts=self._receipts.count(caller.user_id),
            receipts_limit=None if caller.is_admin else self._limits.max_receipts,
            resets_on=reset_date(now),
        )


def _check_period(date_from: date | None, date_to: date | None) -> None:
    if date_from and date_to and date_from > date_to:
        raise InvalidInput("date_from must not be after date_to")
