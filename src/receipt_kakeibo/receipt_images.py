"""Receipt images: upload to S3 with a presigned POST, then read them with Textract.

The image never passes through Claude: the upload URL lets the user's machine send
the bytes to S3 directly (docs/plan.md, "レシートの画像から登録する").
Images are kept only for a short time; the bucket deletes them with a lifecycle rule.
"""

import os
import re
from dataclasses import dataclass
from typing import Any
from uuid import uuid4

from receipt_kakeibo.errors import InvalidInput
from receipt_kakeibo.models import ReceiptInput
from receipt_kakeibo.service import Caller
from receipt_kakeibo.textract_checks import check_amounts
from receipt_kakeibo.textract_receipt import extract_receipt

ENV_IMAGES_BUCKET = "RECEIPT_KAKEIBO_IMAGES_BUCKET"

# Japanese text detection is available in Tokyo. The bucket is in the same region,
# because Textract reads S3 objects only in its own region
REGION = "ap-northeast-1"

# Formats that Textract's DetectDocumentText reads, with the extension of the key
CONTENT_TYPES = {"image/jpeg": "jpg", "image/png": "png"}
MAX_IMAGE_BYTES = 5 * 1024 * 1024
UPLOAD_URL_EXPIRES_SECONDS = 300

# Textract errors that mean the image is missing or cannot be read
_IMAGE_ERRORS = {
    "InvalidS3ObjectException": "image not found. Upload it with the upload URL first",
    "UnsupportedDocumentException": "the image format is not supported. Use JPEG or PNG",
    "BadDocumentException": "the image could not be read",
    "DocumentTooLargeException": "the image is too large",
}


@dataclass(frozen=True)
class UploadUrl:
    url: str
    fields: dict[str, str]
    key: str
    expires_in: int


@dataclass(frozen=True)
class ReadReceipt:
    receipt: ReceiptInput
    warnings: list[str]


class ReceiptImages:
    """s3 and textract are boto3 clients."""

    def __init__(self, *, s3: Any, textract: Any, bucket: str) -> None:
        self._s3 = s3
        self._textract = textract
        self._bucket = bucket

    def upload_url(self, caller: Caller, content_type: str) -> UploadUrl:
        """A presigned POST that accepts one image of content_type under the caller's prefix.

        The conditions are part of the signature, so S3 refuses any other key, type or size.
        """
        extension = CONTENT_TYPES.get(content_type)
        if extension is None:
            raise InvalidInput(f"content_type must be one of {', '.join(CONTENT_TYPES)}")
        key = f"{caller.user_id}/{uuid4().hex}.{extension}"
        post = self._s3.generate_presigned_post(
            Bucket=self._bucket,
            Key=key,
            Fields={"Content-Type": content_type},
            Conditions=[
                {"Content-Type": content_type},
                ["content-length-range", 1, MAX_IMAGE_BYTES],
            ],
            ExpiresIn=UPLOAD_URL_EXPIRES_SECONDS,
        )
        return UploadUrl(post["url"], post["fields"], key, UPLOAD_URL_EXPIRES_SECONDS)

    def read(self, caller: Caller, key: str) -> ReadReceipt:
        """Read the image at key with Textract. Nothing is saved.

        Only keys under the caller's own prefix are read, so nobody can read
        another user's image by guessing its key.
        """
        if not _own_key(caller, key):
            raise InvalidInput("image not found. Upload it with the upload URL first")
        from botocore.exceptions import ClientError  # Kept with boto3, imported on use

        try:
            response = self._textract.detect_document_text(
                Document={"S3Object": {"Bucket": self._bucket, "Name": key}}
            )
        except ClientError as exc:
            message = _IMAGE_ERRORS.get(exc.response.get("Error", {}).get("Code", ""))
            if message is None:
                raise
            raise InvalidInput(message) from exc
        blocks = response["Blocks"]
        return ReadReceipt(extract_receipt(blocks), check_amounts(blocks))


def _own_key(caller: Caller, key: Any) -> bool:
    """Whether key has the exact form upload_url gives to this caller."""
    if not isinstance(key, str):
        return False
    pattern = rf"{re.escape(caller.user_id)}/[0-9a-f]{{32}}\.({'|'.join(CONTENT_TYPES.values())})"
    return re.fullmatch(pattern, key) is not None


def images_from_env() -> ReceiptImages:
    """ReceiptImages on the bucket named by the environment variable."""
    import boto3  # Imported here so tests can build ReceiptImages without touching AWS
    from botocore.config import Config

    s3 = boto3.client(
        "s3",
        region_name=REGION,
        # Without these, the URL is the global endpoint and the signature is the old
        # version 2, which buckets outside us-east-1 may refuse or redirect
        endpoint_url=f"https://s3.{REGION}.amazonaws.com",
        config=Config(signature_version="s3v4", s3={"addressing_style": "virtual"}),
    )
    textract = boto3.client("textract", region_name=REGION)
    return ReceiptImages(s3=s3, textract=textract, bucket=os.environ[ENV_IMAGES_BUCKET])
