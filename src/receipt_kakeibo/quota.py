"""利用上限の判定（FR-13）。数値は要件定義書の仮の値。"""

from dataclasses import dataclass
from datetime import date, datetime

from receipt_kakeibo.clock import JST


@dataclass(frozen=True)
class Limits:
    monthly_calls: int = 300
    max_receipts: int = 200


def month_key(now: datetime) -> str:
    """利用回数を数える単位（日本時間の年月）。例: '2026-11'"""
    return now.astimezone(JST).strftime("%Y-%m")


def reset_date(now: datetime) -> date:
    """月間の利用回数がリセットされる日（翌月1日、日本時間）。"""
    local = now.astimezone(JST)
    if local.month == 12:
        return date(local.year + 1, 1, 1)
    return date(local.year, local.month + 1, 1)


def can_store_more(current_count: int, limits: Limits, *, is_admin: bool) -> bool:
    return is_admin or current_count < limits.max_receipts
