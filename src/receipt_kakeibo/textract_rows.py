"""Group Textract LINE blocks that sit at the same height into rows.

On a receipt, an item name and its amount come back as two LINE blocks,
one on the left and one on the right, with almost the same Top.
"""

from collections.abc import Iterable
from dataclasses import dataclass
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from mypy_boto3_textract.type_defs import BlockTypeDef


@dataclass(frozen=True)
class Line:
    text: str
    top: float
    left: float
    height: float


@dataclass(frozen=True)
class Row:
    """LINE texts at the same height, from left to right."""

    texts: tuple[str, ...]


def to_lines(blocks: Iterable["BlockTypeDef"]) -> list[Line]:
    lines = []
    for block in blocks:
        if block["BlockType"] != "LINE":
            continue
        box = block["Geometry"]["BoundingBox"]
        lines.append(Line(block["Text"], box["Top"], box["Left"], box["Height"]))
    return lines


def group_rows(lines: Iterable[Line]) -> list[Row]:
    """Put lines whose Top differs by less than half a line height into one row."""
    groups: list[list[Line]] = []
    for line in sorted(lines, key=lambda x: x.top):
        if groups:
            first = groups[-1][0]
            if line.top - first.top < first.height / 2:
                groups[-1].append(line)
                continue
        groups.append([line])
    return [
        Row(tuple(line.text for line in sorted(group, key=lambda x: x.left))) for group in groups
    ]
