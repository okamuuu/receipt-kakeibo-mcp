"""支出の集計（FR-10）。最小構成では月別のみ。"""

from collections import defaultdict
from collections.abc import Iterable
from dataclasses import dataclass

from receipt_kakeibo.models import Receipt


@dataclass(frozen=True)
class MonthlyTotal:
    month: str
    total: int
    count: int


@dataclass(frozen=True)
class Summary:
    months: tuple[MonthlyTotal, ...]
    total: int
    count: int


def summarize_by_month(receipts: Iterable[Receipt]) -> Summary:
    totals: dict[str, int] = defaultdict(int)
    counts: dict[str, int] = defaultdict(int)
    for r in receipts:
        month = r.purchased_on.strftime("%Y-%m")
        totals[month] += r.total
        counts[month] += 1

    months = tuple(MonthlyTotal(m, totals[m], counts[m]) for m in sorted(totals))
    return Summary(months=months, total=sum(totals.values()), count=sum(counts.values()))
