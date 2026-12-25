"""How much room the text of a cell needs, and which empty neighbours it runs over."""

import unicodedata
from bisect import bisect_left, bisect_right
from functools import lru_cache
from typing import NamedTuple

from app.extractors.spreadsheet.fonts import measure
from app.extractors.spreadsheet.model import MAX_COLUMN, Cell, Sheet, Style

PADDING = 1.5
"""Space between a cell edge and its text on each side, the same as in the replica."""
LINE_HEIGHT = 1.2
_MAX_SPILL = 60


class Spill(NamedTuple):
    """The columns that a text covers, and whether it is still cut off at one of them."""

    first: int
    last: int
    clipped: bool


@lru_cache(maxsize=65536)
def width_of(text: str, font_name: str, font_size: float, bold: bool) -> float:
    return measure(text, font_name, font_size, bold=bold)


def text_width(text: str, style: Style) -> float:
    return width_of(text, style.font_name, style.font_size, style.bold)


def may_exceed(text: str, style: Style, room: float) -> bool:
    """A quick check that avoids measuring the many texts that obviously fit."""
    return len(text) * style.font_size * 1.15 > room


def wrapped_lines(text: str, style: Style, room: float) -> int:
    """Number of lines a text takes when it is broken at spaces to fit the width."""
    count = 0
    for paragraph in text.split("\n"):
        count += 1
        if not may_exceed(paragraph, style, room) or text_width(paragraph, style) <= room:
            continue
        used = 0.0
        space = text_width(" ", style)
        for word in paragraph.split(" "):
            width = text_width(word, style)
            if used and used + width > room:
                count += 1
                used = 0.0
            if width > room > 0:  # a word longer than the line is broken inside
                extra = int(width // room)
                count += extra
                width -= extra * room
            used += width + space
    return count


def alignment(cell: Cell, right_to_left: bool = False) -> str:
    """left, center, right or justify, with Excel's rules for "general" worked out."""
    horizontal = cell.style.horizontal
    if horizontal in ("left", "center", "right", "justify"):
        return horizontal
    if horizontal == "centerContinuous":
        return "center"
    if horizontal == "distributed":
        return "justify"
    if horizontal == "fill":
        return "left"
    if cell.kind in ("number", "date"):
        return "right"
    if cell.kind in ("boolean", "error"):
        return "center"
    return "right" if _reads_right_to_left(cell.shown.text, right_to_left) else "left"


def _reads_right_to_left(text: str, default: bool) -> bool:
    """Direction of the first letter that has one, as Excel decides it."""
    for char in text:
        direction = unicodedata.bidirectional(char)
        if direction in ("R", "AL"):
            return True
        if direction == "L":
            return False
    return default


class _Covered:
    """Tells whether a merged range covers a cell, without listing all the cells of wide ranges."""

    def __init__(self, sheet: Sheet) -> None:
        rows = sorted({row for row, _ in sheet.cells})
        self._spans: dict[int, list[tuple[int, int]]] = {}
        for area in sheet.merges:
            for row in rows[bisect_left(rows, area.top) : bisect_right(rows, area.bottom)]:
                self._spans.setdefault(row, []).append((area.left, area.right))
        for spans in self._spans.values():
            spans.sort()

    def __contains__(self, cell: tuple[int, int]) -> bool:
        row, column = cell
        spans = self._spans.get(row, [])
        place = bisect_right(spans, (column, MAX_COLUMN)) - 1
        return place >= 0 and spans[place][1] >= column


def find_spills(sheet: Sheet) -> dict[tuple[int, int], Spill]:
    """Texts that do not fit their own cell and may run over empty neighbours, or are cut off."""
    covered = _Covered(sheet)
    spills: dict[tuple[int, int], Spill] = {}
    for (row, column), cell in sheet.cells.items():
        style = cell.style
        if cell.kind != "text" or style.rotation or (row, column) in covered:
            continue
        if style.horizontal == "centerContinuous":
            last = column
            while last < MAX_COLUMN and _continues(sheet, row, last + 1, covered):
                last += 1
            spills[row, column] = Spill(column, last, False)
            continue
        if style.wrap or style.shrink or style.horizontal in ("fill", "justify", "distributed"):
            continue
        room = sheet.columns.size(column) - 2 * PADDING - indent_width(style)
        if room <= 0 or not may_exceed(cell.shown.text, style, room):
            continue
        missing = text_width(cell.shown.text.replace("\n", " "), style) - room
        if missing > 0:
            spills[row, column] = _spill(
                sheet, row, column, alignment(cell, sheet.right_to_left), missing, covered
            )
    return spills


def _spill(sheet: Sheet, row: int, column: int, align: str, missing: float, covered: _Covered) -> Spill:
    towards_start = align == "right" if not sheet.right_to_left else align == "left"
    first = last = column
    short = False
    for step, wanted in (
        (-1, align == "center" or towards_start),
        (1, align == "center" or not towards_start),
    ):
        left = missing / 2 if align == "center" else missing
        position = column
        while wanted and left > 0:
            following = position + step
            if (
                not 1 <= following <= MAX_COLUMN
                or abs(following - column) > _MAX_SPILL
                or (row, following) in sheet.cells
                or (row, following) in sheet.silent
                or (row, following) in covered
            ):
                short = True
                break
            position = following
            left -= sheet.columns.size(position)
        first, last = min(first, position), max(last, position)
    return Spill(first, last, short)


def _continues(sheet: Sheet, row: int, column: int, covered: _Covered) -> bool:
    if any((row, column) in taken for taken in (sheet.cells, sheet.silent, covered)):
        return False
    style = sheet.blanks.get((row, column))
    return style is not None and style.horizontal == "centerContinuous"


def indent_width(style: Style) -> float:
    """One indent step is as wide as three spaces."""
    if not style.indent or style.horizontal not in ("left", "right", "distributed", "general"):
        return 0.0
    return style.indent * 3 * text_width(" ", style)
