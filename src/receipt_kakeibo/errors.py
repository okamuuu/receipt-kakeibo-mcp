"""業務上のエラー。mcp_server がクライアント向けのエラーに変換する。"""

from dataclasses import dataclass
from datetime import date


class DomainError(Exception):
    """業務上のエラーの基底クラス。"""


class InvalidInput(DomainError):
    """入力値が業務ルールに合わない。"""


class ReceiptNotFound(DomainError):
    """レシートが存在しない。他の利用者のレシートもこれとして扱う（FR-02）。"""

    def __init__(self, receipt_id: str) -> None:
        super().__init__(f"receipt not found: {receipt_id}")
        self.receipt_id = receipt_id


@dataclass
class QuotaExceeded(DomainError):
    """利用上限を超えた（FR-13）。"""

    kind: str
    limit: int
    resets_on: date | None

    def __str__(self) -> str:
        if self.resets_on is None:
            return f"{self.kind} limit ({self.limit}) reached"
        return f"{self.kind} limit ({self.limit}) reached. Resets on {self.resets_on.isoformat()}"
