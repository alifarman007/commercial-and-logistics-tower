"""Text measurement for sheets: the shared metrics, corrected for the fonts spreadsheets use."""

import unicodedata
from functools import lru_cache

from app.export.fonts import font_category, text_width

# Advance widths in 1/1000 em for U+0020..U+007E of Calibri, the default font of most workbooks.
_CALIBRI = (
    226, 326, 401, 498, 507, 715, 682, 220, 303, 303, 498, 498, 250, 306, 252, 386, 507, 507, 507, 507, 507,
    507, 507, 507, 507, 507, 268, 268, 498, 498, 498, 464, 894, 578, 544, 533, 615, 488, 460, 631, 623, 252,
    319, 520, 420, 855, 646, 662, 516, 673, 543, 460, 488, 642, 568, 890, 519, 488, 468, 306, 386, 306, 498,
    498, 291, 479, 526, 423, 526, 498, 305, 470, 526, 230, 240, 454, 230, 799, 526, 528, 526, 526, 348, 391,
    335, 526, 452, 715, 433, 452, 395, 314, 460, 314, 498,
)  # fmt: skip
_CALIBRI_BOLD = (
    226, 326, 438, 498, 507, 729, 704, 234, 312, 312, 498, 498, 258, 306, 267, 430, 507, 507, 507, 507, 507,
    507, 507, 507, 507, 507, 276, 276, 498, 498, 498, 464, 898, 606, 560, 530, 630, 488, 459, 637, 631, 266,
    331, 547, 423, 874, 658, 676, 532, 686, 563, 472, 495, 653, 592, 906, 551, 520, 478, 324, 430, 324, 498,
    498, 300, 494, 536, 418, 536, 504, 316, 474, 536, 246, 256, 480, 246, 814, 536, 538, 536, 536, 356, 399,
    346, 536, 473, 745, 460, 474, 398, 344, 475, 344, 498,
)  # fmt: skip
_CALIBRI_NAMES = frozenset({"calibri", "carlito", "calibrilight"})

# Average width of other common fonts relative to Helvetica (or Times for serif fonts).
_RELATIVE_WIDTH = {
    "aptosnarrow": 0.9, "aptos": 1.02, "arialnarrow": 0.82, "verdana": 1.15, "segoeui": 0.99,
    "tahoma": 0.98, "trebuchetms": 0.96, "centurygothic": 1.05, "arialblack": 1.2, "impact": 0.9,
    "cambria": 1.09, "georgia": 1.14, "garamond": 0.92, "bookantiqua": 1.07,
}  # fmt: skip


def measure(text: str, font_name: str, font_size: float, *, bold: bool = False) -> float:
    """Width of one line of text in points."""
    key, category = _font(font_name)
    if key in _CALIBRI_NAMES:
        return _calibri_width(text, _CALIBRI_BOLD if bold else _CALIBRI) * font_size / 1000
    return text_width(text, font_size, category=category, bold=bold) * _RELATIVE_WIDTH.get(key, 1.0)


def _calibri_width(text: str, table: tuple[int, ...]) -> float:
    total = 0.0
    for char in text:
        code = ord(char)
        if not 32 <= code <= 126:
            base = ord(unicodedata.normalize("NFD", char)[0])
            if not 32 <= base <= 126:  # not a letter of this font at all
                total += text_width(char, 1000)
                continue
            code = base
        total += table[code - 32]
    return total


def digit_pixels(font_name: str, font_size: float) -> int:
    """Width in screen pixels of a digit in the default font: the unit of column widths."""
    return max(1, round(measure("0", font_name, font_size) * 96 / 72))


@lru_cache(maxsize=512)
def _font(name: str) -> tuple[str, str]:
    return name.lower().replace(" ", ""), font_category(name)
