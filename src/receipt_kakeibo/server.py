"""Local MCP server (stdio), used to try the tools from Claude Code without AgentCore Gateway.

The tools themselves live in tools.py, shared with the Lambda target.
"""

from collections.abc import Generator
from contextlib import contextmanager
from datetime import date, time
from typing import Any

from mcp.server.mcpserver import MCPServer
from mcp.server.mcpserver.exceptions import ToolError
from mcp_types import CallToolResult, InputRequiredResult
from pydantic import BaseModel

from receipt_kakeibo import tools
from receipt_kakeibo.errors import DomainError
from receipt_kakeibo.service import Caller, ReceiptService

# Locally the caller is fixed. On AWS it comes from the signed-in user (lambda_handler.py)
caller = Caller("me")

_service: ReceiptService | None = None


def service() -> ReceiptService:
    """Return the ReceiptService backed by DynamoDB, creating it on first use.

    It is not created at import time, so tests can replace it with one built on moto.
    """
    global _service
    if _service is None:
        _service = tools.service_from_env()
    return _service


@contextmanager
def tool_errors() -> Generator[None]:
    """Turn business errors into ToolError, so their messages reach Claude.

    The library treats other exceptions as unexpected failures and hides their messages.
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


mcp = ReceiptKakeiboServer("receipt-kakeibo", instructions=tools.INSTRUCTIONS)


class ItemArg(BaseModel):
    """One line of a receipt. A discount has a negative amount."""

    name: str
    amount: int
    quantity: int = 1


def _run(tool: tools.Tool, args: dict[str, Any]) -> dict[str, Any]:
    # Drop arguments that were not passed, so tools see them as missing
    passed = {k: v for k, v in args.items() if v is not None}
    with tool_errors():
        return tool(service(), caller, passed)


def _items(items: list[ItemArg] | None) -> list[dict[str, Any]] | None:
    return None if items is None else [i.model_dump() for i in items]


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
    return _run(
        tools.create_receipt,
        {
            "store": store,
            "purchased_on": purchased_on,
            "total": total,
            "tax": tax,
            "items": _items(items),
            "purchased_at_time": purchased_at_time,
        },
    )


@mcp.tool()
def get_receipt(receipt_id: str) -> dict[str, Any]:
    """Return one receipt, including its items."""
    return _run(tools.get_receipt, {"receipt_id": receipt_id})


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
    return _run(
        tools.update_receipt,
        {
            "receipt_id": receipt_id,
            "store": store,
            "purchased_on": purchased_on,
            "total": total,
            "tax": tax,
            "items": _items(items),
            "purchased_at_time": purchased_at_time,
        },
    )


@mcp.tool()
def delete_receipt(receipt_id: str) -> dict[str, Any]:
    """Delete a receipt. This cannot be undone."""
    return _run(tools.delete_receipt, {"receipt_id": receipt_id})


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
    return _run(
        tools.list_receipts,
        {
            "date_from": date_from,
            "date_to": date_to,
            "store_contains": store_contains,
            "limit": limit,
            "cursor": cursor,
        },
    )


@mcp.tool()
def summarize_spending(date_from: date, date_to: date) -> dict[str, Any]:
    """Total spending per month between two purchase dates (both inclusive)."""
    return _run(tools.summarize_spending, {"date_from": date_from, "date_to": date_to})


@mcp.tool()
def get_usage() -> dict[str, Any]:
    """Return this month's tool calls and stored receipts, with their limits.

    calls includes this call. A limit of null means no limit.
    """
    return _run(tools.get_usage, {})


@mcp.tool()
def get_upload_url(content_type: str = "image/jpeg") -> dict[str, Any]:
    """Return a presigned POST for uploading one receipt image to S3.

    Send it with curl: every entry of fields as a form field, then the image as the
    last field named file. content_type is image/jpeg or image/png. The URL expires
    after expires_in seconds. Pass key to read_receipt_image after the upload.
    """
    return _run(tools.get_upload_url, {"content_type": content_type})


@mcp.tool()
def read_receipt_image(key: str) -> dict[str, Any]:
    """Read an uploaded receipt image with Textract. Nothing is saved.

    Returns the values read and warnings about amounts that do not add up.
    """
    return _run(tools.read_receipt_image, {"key": key})


if __name__ == "__main__":
    # Fail at startup, not on the first tool call, if the table name is missing
    service()
    mcp.run()
