"""Read a receipt image with Textract and print its LINE blocks.

Usage: uv run python -m receipt_kakeibo.textract_blocks <image file>
"""

import sys
from pathlib import Path

import boto3

# Japanese text detection is available in Tokyo
REGION = "ap-northeast-1"


def main() -> None:
    image = Path(sys.argv[1]).read_bytes()
    client = boto3.client("textract", region_name=REGION)
    response = client.detect_document_text(Document={"Bytes": image})

    for block in response["Blocks"]:
        if block["BlockType"] != "LINE":
            continue
        box = block["Geometry"]["BoundingBox"]
        print(f"top={box['Top']:.3f} left={box['Left']:.3f}  {block['Text']}")


if __name__ == "__main__":
    main()
