"""Read a receipt image with Textract and print its LINE blocks.

Usage: uv run python -m receipt_kakeibo.textract_blocks <image file> [<output json>]
With an output json, the raw response is also saved there.
"""

import json
import sys
from pathlib import Path

import boto3

# Japanese text detection is available in Tokyo
REGION = "ap-northeast-1"


def main() -> None:
    image = Path(sys.argv[1]).read_bytes()
    client = boto3.client("textract", region_name=REGION)
    response = client.detect_document_text(Document={"Bytes": image})
    if len(sys.argv) > 2:
        # ResponseMetadata is about the HTTP call (request id, date), not the receipt
        body = {k: v for k, v in response.items() if k != "ResponseMetadata"}
        text = json.dumps(body, ensure_ascii=False, indent=2)
        Path(sys.argv[2]).write_text(text + "\n", encoding="utf-8")

    for block in response["Blocks"]:
        if block["BlockType"] != "LINE":
            continue
        box = block["Geometry"]["BoundingBox"]
        print(f"top={box['Top']:.3f} left={box['Left']:.3f}  {block['Text']}")


if __name__ == "__main__":
    main()
