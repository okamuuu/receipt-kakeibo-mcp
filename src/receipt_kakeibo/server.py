"""MCP サーバー。ツールの引数を受け取り、ReceiptService を呼ぶ。"""

import os
from collections.abc import Generator
from contextlib import contextmanager
from datetime import date, time
from typing import Any

import boto3
from mcp.server.mcpserver import MCPServer
from mcp.server.mcpserver.exceptions import ToolError
from mcp_types import CallToolResult, InputRequiredResult
from pydantic import BaseModel

from receipt_kakeibo.clock import SystemClock
from receipt_kakeibo.dynamodb import DynamoDBReceiptRepository, DynamoDBUsageRepository
from receipt_kakeibo.errors import DomainError
from receipt_kakeibo.models import LineItem, Receipt, ReceiptInput
from receipt_kakeibo.quota import Limits
from receipt_kakeibo.repository import ReceiptQuery
from receipt_kakeibo.service import Caller, ReceiptService

ENV_RECEIPTS_TABLE = "RECEIPT_KAKEIBO_RECEIPTS_TABLE"
ENV_USAGE_TABLE = "RECEIPT_KAKEIBO_USAGE_TABLE"

# Development only: a low call limit, so we can see what happens when it is reached.
# Remove to use the defaults in Limits.
DEV_LIMITS = Limits(monthly_calls=30)

# The caller is fixed for now. Authentication comes in 4-8
caller = Caller("me")

_service: ReceiptService | None = None


def service() -> ReceiptService:
    """Return the ReceiptService backed by DynamoDB, creating it on first use.

    It is not created at import time, so tests can replace it with one built on moto.
    """
    global _service
    if _service is None:
        resource = boto3.resource("dynamodb")
        _service = build_service(
            receipts_table=resource.Table(os.environ[ENV_RECEIPTS_TABLE]),
            usage_table=resource.Table(os.environ[ENV_USAGE_TABLE]),
        )
    return _service


def build_service(*, receipts_table: Any, usage_table: Any) -> ReceiptService:
    """Both tables are boto3.resource("dynamodb").Table(...)."""
    return ReceiptService(
        receipts=DynamoDBReceiptRepository(receipts_table),
        usage=DynamoDBUsageRepository(usage_table),
        clock=SystemClock(),
        limits=DEV_LIMITS,
    )


@contextmanager
def tool_errors() -> Generator[None]:
    """業務上のエラーを ToolError に変換し、メッセージを Claude に届ける。

    ToolError 以外の例外は、ライブラリが想定外の失敗として扱い、メッセージを隠すため。
    """
    try:
        yield
    except DomainError as exc:
        raise ToolError(str(exc)) from exc


class ReceiptKakeiboServer(MCPServer[Any]):
    async def call_tool(
        self, name: str, arguments: dict[str, Any], context: Any = None
    ) -> CallToolResult | InputRequiredResult:
        # Count before the library validates arguments, so failed calls count too
        with tool_errors():
            service().increment_usage(caller)
        return await super().call_tool(name, arguments, context)


INSTRUCTIONS = """\
Household accounting from shopping receipts. Amounts are integers in yen; dates are YYYY-MM-DD;
times are HH:MM.

- To record a receipt, read it and call create_receipt once. Include items when the receipt lists
  them. A discount is an item with a negative amount. Pass the printed time as
  purchased_at_time. Leave tax and purchased_at_time out if they are not printed.
- warnings mean the receipt was saved but looks inconsistent (for example, items do not add up to
  total). Tell the user and fix it with update_receipt if they agree.
- A warning about the same store, date and total means it may be registered twice. Tell the user;
  if they confirm it is a duplicate, remove the new one with delete_receipt.
- list_receipts returns receipts without items. Call get_receipt for the items of one receipt.
- delete_receipt cannot be undone. Confirm with the user before calling it.
- summarize_spending gives totals per month for a period.
- Every tool call counts toward a monthly limit, failed calls included. get_usage shows the counts
  and when they reset.
"""

mcp = ReceiptKakeiboServer("receipt-kakeibo", instructions=INSTRUCTIONS)


class ItemArg(BaseModel):
    """レシートの品目1行。値引きは amount を負の数にする。"""

    name: str
    amount: int
    quantity: int = 1


@mcp.tool()
def create_receipt(
    store: str,
    purchased_on: date,
    total: int,
    tax: int | None = None,
    items: list[ItemArg] | None = None,
    purchased_at_time: time | None = None,
) -> dict[str, Any]:
    """レシートを1件登録する。"""
    with tool_errors():
        data = ReceiptInput(
            store=store,
            purchased_on=purchased_on,
            total=total,
            tax=tax,
            items=_to_line_items(items or []),
            purchased_at_time=purchased_at_time,
        )
        saved = service().create(caller, data)
        return {"receipt_id": saved.receipt.receipt_id, "warnings": saved.warnings}


@mcp.tool()
def get_receipt(receipt_id: str) -> dict[str, Any]:
    """Return one receipt, including its items."""
    with tool_errors():
        return _receipt_with_items(service().get(caller, receipt_id))


@mcp.tool()
def update_receipt(
    receipt_id: str,
    store: str | None = None,
    purchased_on: date | None = None,
    total: int | None = None,
    tax: int | None = None,
    items: list[ItemArg] | None = None,
    purchased_at_time: time | None = None,
) -> dict[str, Any]:
    """Update a receipt. Only the fields passed are changed.

    items replaces all items; pass [] to remove them.
    """
    # None means "not passed", so tax and purchased_at_time cannot be cleared back to None
    # through this tool
    changes: dict[str, Any] = {
        "store": store,
        "purchased_on": purchased_on,
        "total": total,
        "tax": tax,
        "purchased_at_time": purchased_at_time,
    }
    changes = {k: v for k, v in changes.items() if v is not None}
    with tool_errors():
        if items is not None:
            changes["items"] = _to_line_items(items)
        saved = service().update(caller, receipt_id, changes)
        return {"receipt": _receipt_with_items(saved.receipt), "warnings": saved.warnings}


@mcp.tool()
def delete_receipt(receipt_id: str) -> dict[str, Any]:
    """Delete a receipt. This cannot be undone."""
    with tool_errors():
        service().delete(caller, receipt_id)
        return {"deleted": receipt_id}


@mcp.tool()
def list_receipts(
    date_from: date | None = None,
    date_to: date | None = None,
    store_contains: str | None = None,
    limit: int = 20,
    cursor: str | None = None,
) -> dict[str, Any]:
    """Search receipts by purchase date and store name.

    Items are not included; call get_receipt for them.
    Pass next_cursor from the previous result as cursor to get the next page.
    """
    with tool_errors():
        query = ReceiptQuery(
            date_from=date_from,
            date_to=date_to,
            store_contains=store_contains,
            limit=limit,
            cursor=cursor,
        )
        page = service().search(caller, query)
        return {
            "receipts": [_receipt_to_dict(r) for r in page.receipts],
            "next_cursor": page.next_cursor,
        }


@mcp.tool()
def summarize_spending(date_from: date, date_to: date) -> dict[str, Any]:
    """Total spending per month between two purchase dates (both inclusive)."""
    with tool_errors():
        summary = service().summarize(caller, date_from, date_to)
        return {
            "months": [
                {"month": m.month, "total": m.total, "count": m.count} for m in summary.months
            ],
            "total": summary.total,
            "count": summary.count,
        }


@mcp.tool()
def get_usage() -> dict[str, Any]:
    """Return this month's tool calls and stored receipts, with their limits.

    calls includes this call. A limit of null means no limit.
    """
    with tool_errors():
        usage = service().usage(caller)
        return {
            "month": usage.month,
            "calls": usage.calls,
            "calls_limit": usage.calls_limit,
            "receipts": usage.receipts,
            "receipts_limit": usage.receipts_limit,
            "resets_on": usage.resets_on.isoformat(),
        }


def _to_line_items(items: list[ItemArg]) -> tuple[LineItem, ...]:
    return tuple(LineItem(i.name, i.amount, i.quantity) for i in items)


def _receipt_to_dict(receipt: Receipt) -> dict[str, Any]:
    # user_id is left out on purpose: the caller never needs to see it
    return {
        "receipt_id": receipt.receipt_id,
        "store": receipt.store,
        "purchased_on": receipt.purchased_on.isoformat(),
        "purchased_at_time": (
            None
            if receipt.purchased_at_time is None
            else receipt.purchased_at_time.isoformat(timespec="minutes")
        ),
        "total": receipt.total,
        "tax": receipt.tax,
        "created_at": receipt.created_at.isoformat(),
        "updated_at": receipt.updated_at.isoformat(),
    }


def _receipt_with_items(receipt: Receipt) -> dict[str, Any]:
    items = [{"name": i.name, "amount": i.amount, "quantity": i.quantity} for i in receipt.items]
    return {**_receipt_to_dict(receipt), "items": items}


if __name__ == "__main__":
    # Fail at startup, not on the first tool call, if the table name is missing
    service()
    mcp.run()
