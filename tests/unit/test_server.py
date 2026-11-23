import asyncio
from collections.abc import Iterator

import boto3
import pytest
from mcp.server.mcpserver.exceptions import ToolError, UnexpectedToolError
from moto import mock_aws

from receipt_kakeibo import server
from receipt_kakeibo.dynamodb import receipts_table_definition, usage_table_definition
from receipt_kakeibo.server import caller, mcp, service
from receipt_kakeibo.tools import build_service


@pytest.fixture(autouse=True)
def moto_service(monkeypatch: pytest.MonkeyPatch) -> Iterator[None]:
    """Run every test against a DynamoDB on moto, never the real AWS."""
    monkeypatch.setenv("AWS_DEFAULT_REGION", "ap-northeast-1")
    monkeypatch.setenv("AWS_ACCESS_KEY_ID", "testing")
    monkeypatch.setenv("AWS_SECRET_ACCESS_KEY", "testing")
    with mock_aws():
        resource = boto3.resource("dynamodb")
        resource.create_table(**receipts_table_definition("receipts-test"))
        resource.create_table(**usage_table_definition("usage-test"))
        built = build_service(
            receipts_table=resource.Table("receipts-test"),
            usage_table=resource.Table("usage-test"),
        )
        monkeypatch.setattr(server, "_service", built)
        yield


def test_instructions_mention_every_tool() -> None:
    tools = asyncio.run(mcp.list_tools())
    assert mcp.instructions is not None
    missing = [t.name for t in tools if t.name not in mcp.instructions]
    assert missing == []


def test_call_with_invalid_arguments_is_still_counted() -> None:
    before = service().usage(caller).calls
    args = {"store": "スーパーA", "purchased_on": "2026-11-21", "total": "abc"}
    with pytest.raises(ToolError):
        asyncio.run(mcp.call_tool("create_receipt", args))
    assert service().usage(caller).calls == before + 1


def test_domain_error_message_reaches_client() -> None:
    args = {"store": "スーパーA", "purchased_on": "2026-11-21", "total": 100, "tax": 101}
    with pytest.raises(ToolError, match="tax must not exceed total") as exc_info:
        asyncio.run(mcp.call_tool("create_receipt", args))
    assert not isinstance(exc_info.value, UnexpectedToolError)


def test_create_receipt_with_items_warns_on_mismatch() -> None:
    items = [{"name": "牛乳", "amount": 280}, {"name": "パン", "amount": 850}]
    args = {"store": "スーパーA", "purchased_on": "2026-11-21", "total": 1200, "items": items}
    result = asyncio.run(mcp.call_tool("create_receipt", args))
    [warning] = result.structured_content["warnings"]
    assert "1,130 yen" in warning


def test_get_receipt_returns_items() -> None:
    items = [{"name": "牛乳", "amount": 280}, {"name": "パン", "amount": 850, "quantity": 2}]
    args = {"store": "スーパーA", "purchased_on": "2026-11-21", "total": 1130, "items": items}
    created = asyncio.run(mcp.call_tool("create_receipt", args))
    rid = created.structured_content["receipt_id"]

    got = asyncio.run(mcp.call_tool("get_receipt", {"receipt_id": rid})).structured_content
    assert got["store"] == "スーパーA"
    assert got["purchased_on"] == "2026-11-21"
    assert got["items"] == [
        {"name": "牛乳", "amount": 280, "quantity": 1},
        {"name": "パン", "amount": 850, "quantity": 2},
    ]


def test_purchased_at_time_round_trips_as_hh_mm() -> None:
    args = {"store": "スーパーA", "purchased_on": "2026-11-21", "total": 100}
    rid = asyncio.run(mcp.call_tool("create_receipt", args)).structured_content["receipt_id"]
    got = asyncio.run(mcp.call_tool("get_receipt", {"receipt_id": rid})).structured_content
    assert got["purchased_at_time"] is None

    changes = {"receipt_id": rid, "purchased_at_time": "18:05"}
    updated = asyncio.run(mcp.call_tool("update_receipt", changes)).structured_content
    assert updated["receipt"]["purchased_at_time"] == "18:05"


def test_purchased_at_time_with_seconds_is_rejected() -> None:
    args = {
        "store": "スーパーA",
        "purchased_on": "2026-11-21",
        "total": 100,
        "purchased_at_time": "18:05:30",
    }
    with pytest.raises(ToolError, match="purchased_at_time must be hours and minutes only"):
        asyncio.run(mcp.call_tool("create_receipt", args))


def test_get_unknown_receipt_message_reaches_client() -> None:
    with pytest.raises(ToolError, match="receipt not found"):
        asyncio.run(mcp.call_tool("get_receipt", {"receipt_id": "missing"}))


def test_list_receipts_pages_with_cursor() -> None:
    # The server keeps state across tests, so filter by a store name used only here
    for day in (1, 2, 3):
        args = {"store": "ページ確認店", "purchased_on": f"2026-10-0{day}", "total": 100}
        asyncio.run(mcp.call_tool("create_receipt", args))

    query = {"store_contains": "ページ確認", "limit": 2}
    first = asyncio.run(mcp.call_tool("list_receipts", query)).structured_content
    assert len(first["receipts"]) == 2
    assert "items" not in first["receipts"][0]
    assert first["next_cursor"] is not None

    query["cursor"] = first["next_cursor"]
    second = asyncio.run(mcp.call_tool("list_receipts", query)).structured_content
    assert len(second["receipts"]) == 1
    assert second["next_cursor"] is None


def test_list_receipts_rejects_reversed_period() -> None:
    query = {"date_from": "2026-11-30", "date_to": "2026-11-01"}
    with pytest.raises(ToolError, match="date_from must not be after date_to"):
        asyncio.run(mcp.call_tool("list_receipts", query))


def test_update_receipt_changes_only_given_fields() -> None:
    args = {"store": "スーパーA", "purchased_on": "2026-11-21", "total": 1000, "tax": 80}
    rid = asyncio.run(mcp.call_tool("create_receipt", args)).structured_content["receipt_id"]

    changes = {"receipt_id": rid, "store": "スーパーB"}
    updated = asyncio.run(mcp.call_tool("update_receipt", changes)).structured_content
    assert updated["receipt"]["store"] == "スーパーB"
    assert updated["receipt"]["total"] == 1000
    assert updated["receipt"]["tax"] == 80


def test_update_receipt_replaces_items_and_warns() -> None:
    args = {"store": "スーパーA", "purchased_on": "2026-11-21", "total": 1000}
    rid = asyncio.run(mcp.call_tool("create_receipt", args)).structured_content["receipt_id"]

    changes = {"receipt_id": rid, "items": [{"name": "牛乳", "amount": 280}]}
    updated = asyncio.run(mcp.call_tool("update_receipt", changes)).structured_content
    assert updated["receipt"]["items"] == [{"name": "牛乳", "amount": 280, "quantity": 1}]
    [warning] = updated["warnings"]
    assert "280 yen" in warning


def test_update_receipt_without_changes_is_rejected() -> None:
    args = {"store": "スーパーA", "purchased_on": "2026-11-21", "total": 1000}
    rid = asyncio.run(mcp.call_tool("create_receipt", args)).structured_content["receipt_id"]
    with pytest.raises(ToolError, match="changes must not be empty"):
        asyncio.run(mcp.call_tool("update_receipt", {"receipt_id": rid}))


def test_summarize_spending_totals_per_month() -> None:
    # The server keeps state across tests, so use a period no other test touches
    for purchased_on, total in [("2025-01-10", 100), ("2025-01-20", 200), ("2025-02-05", 50)]:
        args = {"store": "スーパーA", "purchased_on": purchased_on, "total": total}
        asyncio.run(mcp.call_tool("create_receipt", args))

    period = {"date_from": "2025-01-01", "date_to": "2025-02-28"}
    summary = asyncio.run(mcp.call_tool("summarize_spending", period)).structured_content
    assert summary == {
        "months": [
            {"month": "2025-01", "total": 300, "count": 2},
            {"month": "2025-02", "total": 50, "count": 1},
        ],
        "total": 350,
        "count": 3,
    }


def test_summarize_spending_rejects_reversed_period() -> None:
    period = {"date_from": "2025-02-01", "date_to": "2025-01-01"}
    with pytest.raises(ToolError, match="date_from must not be after date_to"):
        asyncio.run(mcp.call_tool("summarize_spending", period))


def test_get_usage_counts_itself() -> None:
    first = asyncio.run(mcp.call_tool("get_usage", {})).structured_content
    second = asyncio.run(mcp.call_tool("get_usage", {})).structured_content
    assert second["calls"] == first["calls"] + 1
    assert second["receipts"] == first["receipts"]
    assert set(second) == {
        "month",
        "calls",
        "calls_limit",
        "receipts",
        "receipts_limit",
        "resets_on",
    }


def test_delete_receipt_removes_it() -> None:
    args = {"store": "スーパーA", "purchased_on": "2026-11-21", "total": 1000}
    rid = asyncio.run(mcp.call_tool("create_receipt", args)).structured_content["receipt_id"]

    deleted = asyncio.run(mcp.call_tool("delete_receipt", {"receipt_id": rid}))
    assert deleted.structured_content == {"deleted": rid}
    with pytest.raises(ToolError, match="receipt not found"):
        asyncio.run(mcp.call_tool("get_receipt", {"receipt_id": rid}))


def test_delete_unknown_receipt_message_reaches_client() -> None:
    with pytest.raises(ToolError, match="receipt not found"):
        asyncio.run(mcp.call_tool("delete_receipt", {"receipt_id": "missing"}))


def test_invalid_item_message_reaches_client() -> None:
    items = [{"name": "牛乳", "amount": 280, "quantity": 0}]
    args = {"store": "スーパーA", "purchased_on": "2026-11-21", "total": 280, "items": items}
    with pytest.raises(ToolError, match="quantity"):
        asyncio.run(mcp.call_tool("create_receipt", args))
