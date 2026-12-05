"""レシートのモデルと入力の検証。

金額は整数（円）、購入日は date で持つ。Claude が読み取った内容を利用者が確認してから
登録するため、登録した時点で確定とする（下書きの状態は持たない）。
"""

from dataclasses import dataclass, field, replace
from datetime import date, datetime, time

from receipt_kakeibo.errors import InvalidInput

MAX_STORE_LENGTH = 100
MAX_ITEM_NAME_LENGTH = 100
MAX_ITEMS = 100
MAX_AMOUNT = 10_000_000


@dataclass(frozen=True)
class LineItem:
    name: str
    amount: int
    quantity: int = 1

    def __post_init__(self) -> None:
        _require_text("name", self.name, MAX_ITEM_NAME_LENGTH)
        _require_amount("amount", self.amount, allow_negative=True)
        if isinstance(self.quantity, bool) or not isinstance(self.quantity, int):
            raise InvalidInput("quantity must be an integer")
        if not 1 <= self.quantity <= 9999:
            raise InvalidInput("quantity must be between 1 and 9999")


@dataclass(frozen=True)
class ReceiptInput:
    """登録・修正で受け取る内容。"""

    store: str
    purchased_on: date
    total: int
    tax: int | None = None
    # Optional on purpose. Paper receipts almost always list items, but users may
    # only want to record the total, some documents have no items (handwritten
    # receipts, utility bills), and Claude may fail to read items from a blurry
    # image. check_consistency skips the sum check when items are empty.
    items: tuple[LineItem, ...] = ()
    # The time printed on the receipt, in minutes. None when it is not printed.
    purchased_at_time: time | None = None

    def __post_init__(self) -> None:
        _require_text("store", self.store, MAX_STORE_LENGTH)
        if self.purchased_at_time is not None:
            t = self.purchased_at_time
            if t.second or t.microsecond or t.tzinfo is not None:
                raise InvalidInput("purchased_at_time must be hours and minutes only")
        _require_amount("total", self.total)
        if self.tax is not None:
            _require_amount("tax", self.tax)
            if self.tax > self.total:
                raise InvalidInput("tax must not exceed total")
        if len(self.items) > MAX_ITEMS:
            raise InvalidInput(f"items must have at most {MAX_ITEMS} entries")


@dataclass(frozen=True)
class Receipt:
    receipt_id: str
    user_id: str
    store: str
    purchased_on: date
    total: int
    created_at: datetime
    updated_at: datetime
    tax: int | None = None
    items: tuple[LineItem, ...] = field(default=())
    purchased_at_time: time | None = None

    @classmethod
    def create(
        cls, *, receipt_id: str, user_id: str, data: ReceiptInput, now: datetime
    ) -> "Receipt":
        return cls(
            receipt_id=receipt_id,
            user_id=user_id,
            store=data.store,
            purchased_on=data.purchased_on,
            total=data.total,
            tax=data.tax,
            items=data.items,
            purchased_at_time=data.purchased_at_time,
            created_at=now,
            updated_at=now,
        )

    def updated(self, data: ReceiptInput, now: datetime) -> "Receipt":
        return replace(
            self,
            store=data.store,
            purchased_on=data.purchased_on,
            total=data.total,
            tax=data.tax,
            items=data.items,
            purchased_at_time=data.purchased_at_time,
            updated_at=now,
        )

    def to_input(self) -> ReceiptInput:
        return ReceiptInput(
            store=self.store,
            purchased_on=self.purchased_on,
            total=self.total,
            tax=self.tax,
            items=self.items,
            purchased_at_time=self.purchased_at_time,
        )


def check_consistency(data: ReceiptInput) -> list[str]:
    """登録は止めないが、利用者に確認を促す点を返す（FR-07）。"""
    warnings: list[str] = []
    if data.items:
        items_total = sum(item.amount for item in data.items)
        # Tax-inclusive prices add up to total; tax-exclusive ones need the tax added
        expected = {data.total}
        if data.tax is not None:
            expected.add(data.total - data.tax)
        if items_total not in expected:
            warnings.append(
                f"sum of items amount ({items_total:,} yen) does not match total "
                f"({data.total:,} yen). Check discounts and tax handling"
            )
    return warnings


def _require_text(label: str, value: str, max_length: int) -> None:
    if not isinstance(value, str):
        raise InvalidInput(f"{label} must be a string")
    if not value.strip():
        raise InvalidInput(f"{label} must not be blank")
    if len(value) > max_length:
        raise InvalidInput(f"{label} must be at most {max_length} characters")


def _require_amount(label: str, value: int, *, allow_negative: bool = False) -> None:
    # bool は int のサブクラスなので明示的に除外する
    if isinstance(value, bool) or not isinstance(value, int):
        raise InvalidInput(f"{label} must be an integer (yen)")
    lower = -MAX_AMOUNT if allow_negative else 0
    if not lower <= value <= MAX_AMOUNT:
        raise InvalidInput(f"{label} must be between {lower:,} and {MAX_AMOUNT:,} yen")
