import json
from collections.abc import Iterator
from types import SimpleNamespace
from typing import Any

import boto3
import pytest
from moto import mock_aws

from receipt_kakeibo import lambda_handler, tools
from receipt_kakeibo.dynamodb import receipts_table_definition, usage_table_definition
from receipt_kakeibo.receipt_images import ReceiptImages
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
        monkeypatch.setattr(lambda_handler, "_service", built)
        yield


def call(tool: str, args: dict[str, Any], *, user: str | None = "alice", **custom: Any) -> Any:
    """Call the handler the way AgentCore Gateway does."""
    fields: dict[str, Any] = {"bedrockAgentCoreToolName": f"kakeibo___{tool}", **custom}
    if user is not None and "bedrockAgentCorePropagatedHeaders" not in custom:
        fields["bedrockAgentCorePropagatedHeaders"] = {"x-user-sub": user}
    context = SimpleNamespace(client_context=SimpleNamespace(custom=fields))
    return lambda_handler.handler(args, context)


RECEIPT = {"store": "スーパーA", "purchased_on": "2026-11-23", "total": 1130}


def test_create_and_get_with_json_arguments() -> None:
    items = [{"name": "牛乳", "amount": 280}, {"name": "パン", "amount": 850, "quantity": 2}]
    created = call("create_receipt", {**RECEIPT, "items": items, "purchased_at_time": "18:30"})
    assert created["warnings"] == []

    got = call("get_receipt", {"receipt_id": created["receipt_id"]})
    assert got["purchased_on"] == "2026-11-23"
    assert got["purchased_at_time"] == "18:30"
    assert got["items"][1] == {"name": "パン", "amount": 850, "quantity": 2}


def test_users_see_only_their_own_receipts() -> None:
    created = call("create_receipt", RECEIPT, user="alice")
    assert call("list_receipts", {}, user="bob")["receipts"] == []
    assert (
        "not found"
        in call("get_receipt", {"receipt_id": created["receipt_id"]}, user="bob")["error"]
    )


def test_refuses_when_user_is_unknown() -> None:
    assert call("get_usage", {}, user=None) == {"error": "the signed-in user is unknown"}


def test_headers_as_json_string_and_mixed_case() -> None:
    headers = json.dumps({"X-User-Sub": "alice"})
    result = call("get_usage", {}, bedrockAgentCorePropagatedHeaders=headers)
    assert result["calls"] == 1


def test_business_error_is_returned_as_message() -> None:
    result = call("create_receipt", {**RECEIPT, "tax": 2000})
    assert result == {"error": "tax must not exceed total"}


def test_wrong_argument_type_is_returned_as_message() -> None:
    result = call("create_receipt", {**RECEIPT, "total": "abc"})
    assert "total must be an integer" in result["error"]


def test_failed_calls_are_counted() -> None:
    call("create_receipt", {**RECEIPT, "purchased_on": "not a date"})
    assert call("get_usage", {})["calls"] == 2


def test_upload_url_is_under_the_signed_in_users_prefix(monkeypatch: pytest.MonkeyPatch) -> None:
    s3 = boto3.client("s3", region_name="ap-northeast-1")
    textract = boto3.client("textract", region_name="ap-northeast-1")
    images = ReceiptImages(s3=s3, textract=textract, bucket="images-test")
    monkeypatch.setattr(tools, "_images", images)

    upload = call("get_upload_url", {}, user="alice")
    assert upload["key"].startswith("alice/")
    assert upload["key"].endswith(".jpg")
    assert upload["fields"]["key"] == upload["key"]

    # bob cannot read alice's image
    result = call("read_receipt_image", {"key": upload["key"]}, user="bob")
    assert "image not found" in result["error"]


def test_unknown_tool() -> None:
    assert call("drop_table", {}) == {"error": "unknown tool: drop_table"}
