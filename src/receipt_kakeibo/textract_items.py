"""Turn rows of a receipt read by Textract into LineItem values."""

import re

# Characters around an amount that carry no value: yen signs, thousands
# separators, spaces Textract puts inside numbers, and the reduced tax rate mark
_AMOUNT_NOISE = re.compile(r"[¥￥,\s※]")
_AMOUNT = re.compile(r"-?\d+")


def parse_amount(text: str) -> int | None:
    """Read text such as "288", "¥2,490" or "¥2, 688" as yen. None if it is not an amount."""
    cleaned = _AMOUNT_NOISE.sub("", text)
    if not _AMOUNT.fullmatch(cleaned):
        return None
    return int(cleaned)
