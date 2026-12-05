"""The tools, shared by the local MCP server (server.py) and the Lambda target (lambda_handler.py).

Uses only the standard library and boto3, so the Lambda needs no extra packages.
Each tool takes JSON-like arguments, calls ReceiptService and returns a JSON-like dict.
Business errors are raised as DomainError; each entry point turns them into its own error form.
"""

import os
from collections.abc import Callable
from datetime import date, time
from pathlib import Path
from typing import Any

from receipt_kakeibo.clock import SystemClock
from receipt_kakeibo.dynamodb import DynamoDBReceiptRepository, DynamoDBUsageRepository
from receipt_kakeibo.errors import InvalidInput
from receipt_kakeibo.models import LineItem, Receipt, ReceiptInput
from receipt_kakeibo.quota import Limits
from receipt_kakeibo.receipt_images import ReceiptImages, images_from_env
from receipt_kakeibo.repository import ReceiptQuery
from receipt_kakeibo.service import Caller, ReceiptService

ENV_RECEIPTS_TABLE = "RECEIPT_KAKEIBO_RECEIPTS_TABLE"
ENV_USAGE_TABLE = "RECEIPT_KAKEIBO_USAGE_TABLE"

# Development only: a low call limit, so we can see what happens when it is reached.
# Remove to use the defaults in Limits.
DEV_LIMITS = Limits(monthly_calls=30)

# Shared with the AgentCore Gateway, which reads the same file in CDK
INSTRUCTIONS = Path(__file__).with_name("instructions.txt").read_text(encoding="utf-8")


def build_service(*, receipts_table: Any, usage_table: Any) -> ReceiptService:
    """Both tables are boto3.resource("dynamodb").Table(...)."""
    return ReceiptService(
        receipts=DynamoDBReceiptRepository(receipts_table),
        usage=DynamoDBUsageRepository(usage_table),
        clock=SystemClock(),
        limits=DEV_LIMITS,
    )


def service_from_env() -> ReceiptService:
    """ReceiptService on the tables named by the environment variables."""
    import boto3  # Imported here so tests can build services without touching AWS

    resource = boto3.resource("dynamodb")
    return build_service(
        receipts_table=resource.Table(os.environ[ENV_RECEIPTS_TABLE]),
        usage_table=resource.Table(os.environ[ENV_USAGE_TABLE]),
    )


_images: ReceiptImages | None = None


def images() -> ReceiptImages:
    """Created on first use, so the tools that do not use images need no bucket.

    Tests replace _images with one built on fake clients.
    """
    global _images
    if _images is None:
        _images = images_from_env()
    return _images


def get_upload_url(svc: ReceiptService, caller: Caller, args: dict[str, Any]) -> dict[str, Any]:
    upload = images().upload_url(caller, args.get("content_type", "image/jpeg"))
    return {
        "url": upload.url,
        "fields": upload.fields,
        "key": upload.key,
        "expires_in": upload.expires_in,
    }


def read_receipt_image(svc: ReceiptService, caller: Caller, args: dict[str, Any]) -> dict[str, Any]:
    read = images().read(caller, _str(args, "key"))
    data = read.receipt
    return {
        "receipt": {
            "store": data.store,
            "purchased_on": data.purchased_on.isoformat(),
            "purchased_at_time": _time_to_str(data.purchased_at_time),
            "total": data.total,
            "tax": data.tax,
            "items": _items_to_list(data.items),
        },
        "warnings": read.warnings,
    }


def create_receipt(svc: ReceiptService, caller: Caller, args: dict[str, Any]) -> dict[str, Any]:
    data = ReceiptInput(
        store=args.get("store"),  # type: ignore[arg-type]  # models validates the type
        purchased_on=_date(args, "purchased_on", required=True),  # type: ignore[arg-type]
        total=args.get("total"),  # type: ignore[arg-type]
        tax=args.get("tax"),
        items=_items(args.get("items") or []),
        purchased_at_time=_time(args, "purchased_at_time"),
    )
    saved = svc.create(caller, data)
    return {"receipt_id": saved.receipt.receipt_id, "warnings": saved.warnings}


def get_receipt(svc: ReceiptService, caller: Caller, args: dict[str, Any]) -> dict[str, Any]:
    return _receipt_with_items(svc.get(caller, _str(args, "receipt_id")))


def update_receipt(svc: ReceiptService, caller: Caller, args: dict[str, Any]) -> dict[str, Any]:
    # A missing or null field means "not passed", so tax and purchased_at_time cannot be
    # cleared back to None through this tool
    changes: dict[str, Any] = {
        "store": args.get("store"),
        "purchased_on": _date(args, "purchased_on"),
        "total": args.get("total"),
        "tax": args.get("tax"),
        "purchased_at_time": _time(args, "purchased_at_time"),
    }
    changes = {k: v for k, v in changes.items() if v is not None}
    if args.get("items") is not None:
        changes["items"] = _items(args["items"])
    saved = svc.update(caller, _str(args, "receipt_id"), changes)
    return {"receipt": _receipt_with_items(saved.receipt), "warnings": saved.warnings}


def delete_receipt(svc: ReceiptService, caller: Caller, args: dict[str, Any]) -> dict[str, Any]:
    receipt_id = _str(args, "receipt_id")
    svc.delete(caller, receipt_id)
    return {"deleted": receipt_id}


def list_receipts(svc: ReceiptService, caller: Caller, args: dict[str, Any]) -> dict[str, Any]:
    query = ReceiptQuery(
        date_from=_date(args, "date_from"),
        date_to=_date(args, "date_to"),
        store_contains=args.get("store_contains"),
        limit=args.get("limit", 20),
        cursor=args.get("cursor"),
    )
    page = svc.search(caller, query)
    return {
        "receipts": [_receipt_to_dict(r) for r in page.receipts],
        "next_cursor": page.next_cursor,
    }


def summarize_spending(svc: ReceiptService, caller: Caller, args: dict[str, Any]) -> dict[str, Any]:
    summary = svc.summarize(
        caller,
        _date(args, "date_from", required=True),  # type: ignore[arg-type]
        _date(args, "date_to", required=True),  # type: ignore[arg-type]
    )
    return {
        "months": [{"month": m.month, "total": m.total, "count": m.count} for m in summary.months],
        "total": summary.total,
        "count": summary.count,
    }


def get_usage(svc: ReceiptService, caller: Caller, args: dict[str, Any]) -> dict[str, Any]:
    usage = svc.usage(caller)
    return {
        "month": usage.month,
        "calls": usage.calls,
        "calls_limit": usage.calls_limit,
        "receipts": usage.receipts,
        "receipts_limit": usage.receipts_limit,
        "resets_on": usage.resets_on.isoformat(),
    }


Tool = Callable[[ReceiptService, Caller, dict[str, Any]], dict[str, Any]]

TOOLS: dict[str, Tool] = {
    "create_receipt": create_receipt,
    "get_receipt": get_receipt,
    "update_receipt": update_receipt,
    "delete_receipt": delete_receipt,
    "list_receipts": list_receipts,
    "summarize_spending": summarize_spending,
    "get_usage": get_usage,
    "get_upload_url": get_upload_url,
    "read_receipt_image": read_receipt_image,
}


def _str(args: dict[str, Any], key: str) -> str:
    value = args.get(key)
    if not isinstance(value, str):
        raise InvalidInput(f"{key} must be a string")
    return value


def _date(args: dict[str, Any], key: str, *, required: bool = False) -> date | None:
    value = args.get(key)
    if value is None:
        if required:
            raise InvalidInput(f"{key} is required")
        return None
    if isinstance(value, date):
        return value
    try:
        return date.fromisoformat(value)
    except (TypeError, ValueError):
        raise InvalidInput(f"{key} must be a date like 2026-11-23") from None


def _time(args: dict[str, Any], key: str) -> time | None:
    value = args.get(key)
    if value is None or isinstance(value, time):
        return value
    try:
        return time.fromisoformat(value)
    except (TypeError, ValueError):
        raise InvalidInput(f"{key} must be a time like 18:30") from None


def _items(items: Any) -> tuple[LineItem, ...]:
    if not isinstance(items, list):
        raise InvalidInput("items must be a list")
    result = []
    for item in items:
        if not isinstance(item, dict):
            raise InvalidInput("each item must be an object with name and amount")
        # LineItem validates the types, so a missing name or amount gets a clear message
        name: Any = item.get("name")
        amount: Any = item.get("amount")
        result.append(LineItem(name, amount, item.get("quantity", 1)))
    return tuple(result)


def _receipt_to_dict(receipt: Receipt) -> dict[str, Any]:
    # user_id is left out on purpose: the caller never needs to see it
    return {
        "receipt_id": receipt.receipt_id,
        "store": receipt.store,
        "purchased_on": receipt.purchased_on.isoformat(),
        "purchased_at_time": _time_to_str(receipt.purchased_at_time),
        "total": receipt.total,
        "tax": receipt.tax,
        "created_at": receipt.created_at.isoformat(),
        "updated_at": receipt.updated_at.isoformat(),
    }


def _receipt_with_items(receipt: Receipt) -> dict[str, Any]:
    return {**_receipt_to_dict(receipt), "items": _items_to_list(receipt.items)}


def _items_to_list(items: tuple[LineItem, ...]) -> list[dict[str, Any]]:
    return [{"name": i.name, "amount": i.amount, "quantity": i.quantity} for i in items]


def _time_to_str(value: time | None) -> str | None:
    return None if value is None else value.isoformat(timespec="minutes")
