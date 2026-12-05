"""ReceiptImages on real boto3 clients with fake credentials.

Presigning is computed locally, and Textract is answered by a Stubber with a saved
response, so nothing reaches AWS.
"""

import base64
import json
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import boto3
import pytest
from botocore.config import Config
from botocore.stub import Stubber

from receipt_kakeibo.errors import InvalidInput
from receipt_kakeibo.receipt_images import MAX_IMAGE_BYTES, ReceiptImages
from receipt_kakeibo.service import Caller

FIXTURES = Path(__file__).parent.parent / "fixtures" / "receipts"
BUCKET = "images-test"
ALICE = Caller("alice")


@pytest.fixture
def textract(monkeypatch: pytest.MonkeyPatch) -> Iterator[Stubber]:
    monkeypatch.setenv("AWS_ACCESS_KEY_ID", "testing")
    monkeypatch.setenv("AWS_SECRET_ACCESS_KEY", "testing")
    client = boto3.client("textract", region_name="ap-northeast-1")
    with Stubber(client) as stubber:
        yield stubber
        stubber.assert_no_pending_responses()


@pytest.fixture
def images(textract: Stubber) -> ReceiptImages:
    s3 = boto3.client(
        "s3",
        region_name="ap-northeast-1",
        endpoint_url="https://s3.ap-northeast-1.amazonaws.com",
        config=Config(signature_version="s3v4", s3={"addressing_style": "virtual"}),
    )
    return ReceiptImages(s3=s3, textract=textract.client, bucket=BUCKET)


def policy_conditions(fields: dict[str, str]) -> list[Any]:
    """The conditions S3 checks, decoded from the signed policy."""
    policy = json.loads(base64.b64decode(fields["policy"]))
    conditions: list[Any] = policy["conditions"]
    return conditions


def test_upload_url_signs_key_type_and_size(images: ReceiptImages) -> None:
    upload = images.upload_url(ALICE, "image/png")

    assert upload.url == f"https://{BUCKET}.s3.ap-northeast-1.amazonaws.com/"
    assert upload.key.startswith("alice/")
    assert upload.key.endswith(".png")
    assert upload.fields["key"] == upload.key
    assert upload.fields["Content-Type"] == "image/png"
    assert upload.fields["x-amz-algorithm"] == "AWS4-HMAC-SHA256"

    conditions = policy_conditions(upload.fields)
    assert {"key": upload.key} in conditions
    assert {"Content-Type": "image/png"} in conditions
    assert ["content-length-range", 1, MAX_IMAGE_BYTES] in conditions


def test_upload_url_gives_a_new_key_each_time(images: ReceiptImages) -> None:
    assert images.upload_url(ALICE, "image/jpeg").key != images.upload_url(ALICE, "image/jpeg").key


def test_upload_url_rejects_other_types(images: ReceiptImages) -> None:
    with pytest.raises(InvalidInput, match="content_type must be one of"):
        images.upload_url(ALICE, "application/pdf")


def test_read_returns_values_and_amount_warnings(images: ReceiptImages, textract: Stubber) -> None:
    key = images.upload_url(ALICE, "image/jpeg").key
    response = json.loads(
        (FIXTURES / "aeon-style-20261204.textract.json").read_text(encoding="utf-8")
    )
    expected_params = {"Document": {"S3Object": {"Bucket": BUCKET, "Name": key}}}
    textract.add_response("detect_document_text", response, expected_params)

    read = images.read(ALICE, key)

    assert read.receipt.store == "イオンスタイル横浜高田"
    assert read.receipt.total == 2688
    assert len(read.receipt.items) == 10
    assert read.warnings == []


@pytest.mark.parametrize(
    "key",
    [
        "bob/0123456789abcdef0123456789abcdef.jpg",  # another user's image
        "alice/../bob/0123456789abcdef0123456789abcdef.jpg",
        "alice/anything.jpg",
        "alice/0123456789abcdef0123456789abcdef.gif",
        "alicex/0123456789abcdef0123456789abcdef.jpg",
    ],
)
def test_read_refuses_keys_outside_the_callers_uploads(images: ReceiptImages, key: str) -> None:
    # The Stubber has no response, so reaching Textract would fail the test differently
    with pytest.raises(InvalidInput, match="image not found"):
        images.read(ALICE, key)


def test_read_before_upload_is_a_clear_error(images: ReceiptImages, textract: Stubber) -> None:
    key = images.upload_url(ALICE, "image/jpeg").key
    textract.add_client_error("detect_document_text", "InvalidS3ObjectException")
    with pytest.raises(InvalidInput, match="Upload it with the upload URL first"):
        images.read(ALICE, key)


def test_other_textract_errors_are_not_hidden(images: ReceiptImages, textract: Stubber) -> None:
    key = images.upload_url(ALICE, "image/jpeg").key
    textract.add_client_error("detect_document_text", "ThrottlingException")
    with pytest.raises(Exception, match="ThrottlingException"):
        images.read(ALICE, key)
