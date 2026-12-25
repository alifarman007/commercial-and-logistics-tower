"""Plain text that follows the layout: columns stay columns, lines stay lines."""

import itertools
import re
from bisect import bisect_right, insort
from collections.abc import Iterator
from dataclasses import dataclass
from statistics import median

from app.export.fonts import text_width
from app.schemas.layout import ImageElement, PageLayout, TextElement

_SLANTED = 4
_CELL_PADDING = 1.5
_LINE_HEIGHT = 1.2
_NUMBER = re.compile(r"[^\w\s]*\d[\d.,'\u00a0 ]*[^\w\s]*")
_LONGEST_NUMBER = 60


@dataclass
class _Item:
    """One line of text, in coordinates in which it reads from left to right."""

    left: float
    top: float
    right: float
    bottom: float
    text: str
    size: float
    turn: int = 0
    """Quarter turns clockwise on the page, or _SLANTED."""
    is_cell: bool = False
    ends_at_right: bool = False

    @property
    def height(self) -> float:
        return self.bottom - self.top


def render_text(page: PageLayout) -> str:
    """Place all text on a character grid in the order a person reads the page.

    Text that is printed sideways or upside down follows after the upright text, each direction as
    a block of its own that reads normally.
    """
    items: list[_Item] = []
    for element in page.elements:
        if isinstance(element, TextElement):
            items.extend(_cell_lines(element) if element.fit == "box" else _one_line(element))
        elif isinstance(element, ImageElement):
            items.extend(_picture_lines(element))
    blocks = (
        _render_block([item for item in items if item.turn == turn], one_per_row=turn == _SLANTED)
        for turn in range(_SLANTED + 1)
    )
    return "\n\n".join(block for block in blocks if block)


# --- measuring ----------------------------------------------------------------------------------


def _upright(element: TextElement | ImageElement) -> tuple[int, float, float]:
    """The direction of an element, and its top-left corner once the page is turned to read it."""
    box = element.bbox
    x, y = box.x + box.width / 2, box.y + box.height / 2
    quarter = round(element.rotation / 90)
    if abs(element.rotation - quarter * 90) > 10:
        turn = _SLANTED
    else:
        turn = quarter % 4
        x, y = ((x, y), (y, -x), (-x, -y), (-y, x))[turn]
    return turn, x - box.width / 2, y - box.height / 2


def _one_line(element: TextElement) -> Iterator[_Item]:
    text = element.text.replace("\n", " ").replace("\t", " ")
    if not text.strip():
        return
    turn, left, top = _upright(element)
    box = element.bbox
    yield _Item(left, top, left + box.width, top + box.height, text, element.style.font_size, turn)


def _cell_lines(element: TextElement) -> Iterator[_Item]:
    """The lines a cell shows, wrapped and aligned as on the page."""
    style, box = element.style, element.bbox
    turn, left, top = _upright(element)
    room = max(box.width - 2 * _CELL_PADDING, 1)
    lines: list[str] = []
    for paragraph in element.text.replace("\t", " ").split("\n"):
        lines.extend(_wrap(paragraph, room, element) if element.wrap else [paragraph])
    height = style.font_size * _LINE_HEIGHT
    spare = {"top": 0.0, "middle": 0.5, "bottom": 1.0}[style.vertical_align] * (
        box.height - height * len(lines)
    )
    for number, line in enumerate(lines):
        if not (text := line.strip()):
            continue
        width = min(_width(text, element), room)
        indent = {"center": 0.5, "right": 1.0}.get(style.align, 0.0) * (room - width) + _CELL_PADDING
        y = top + spare + number * height
        yield _Item(
            left=left + indent,
            top=y,
            right=left + indent + width,
            bottom=y + height,
            text=text,
            size=style.font_size,
            turn=turn,
            is_cell=True,
            ends_at_right=style.align == "right",
        )


def _picture_lines(element: ImageElement) -> Iterator[_Item]:
    """The words of a logo or stamp, spread over its picture."""
    lines = [" ".join(line.split()) for line in (element.text or "").splitlines()]
    lines = [line for line in lines if line]
    if not lines:
        return
    turn, left, top = _upright(element)
    step = element.bbox.height / len(lines)
    for number, line in enumerate(lines):
        size = max(min(step / _LINE_HEIGHT, element.bbox.width / text_width(line, 1)), 1)
        middle = top + (number + 0.5) * step
        half = size * _LINE_HEIGHT / 2
        yield _Item(
            left, middle - half, left + element.bbox.width, middle + half, line, size, turn, is_cell=True
        )


def _width(text: str, element: TextElement) -> float:
    style = element.style
    return text_width(text, style.font_size, category=style.font_category, bold=style.bold)


def _wrap(paragraph: str, room: float, element: TextElement) -> list[str]:
    lines, line = [], ""
    for word in paragraph.split(" "):
        longer = f"{line} {word}" if line else word
        if line and _width(longer, element) > room:
            lines.append(line)
            line = word
        else:
            line = longer
    return [*lines, line]


# --- writing ------------------------------------------------------------------------------------


def _render_block(items: list[_Item], *, one_per_row: bool) -> str:
    if not items:
        return ""
    if one_per_row:
        return "\n".join(item.text.strip() for item in sorted(items, key=lambda i: (i.top, i.left)))
    grid = _character_width(items)
    left = min(item.left for item in items)
    line_height = median(item.height for item in items) or 12
    lines: list[str] = []
    previous_bottom: float | None = None
    for row in _group_rows(items):
        if previous_bottom is not None and min(i.top for i in row) - previous_bottom > line_height * 1.2:
            lines.append("")
        lines.append(_write_row(row, left, grid))
        previous_bottom = max(i.bottom for i in row)
    return "\n".join(lines).strip("\n")


def _write_row(row: list[_Item], left: float, grid: float) -> str:
    def column(item: _Item) -> int:
        if item.ends_at_right or _is_number(item.text):
            return round((item.right - left) / grid) - len(item.text)
        return round((item.left - left) / grid)

    line = " " * column(row[0]) + row[0].text
    for before, item in itertools.pairwise(row):
        gap = item.left - before.right
        if before.is_cell or item.is_cell or gap >= grid * 2.5:
            line += " " * max(2, column(item) - len(line))
        elif gap >= 0.12 * min(before.size, item.size) and not line.endswith(" "):
            line += " "
        line += item.text
    return line.rstrip()


class _Row:
    """Items that stand on the same line.

    An item has to match the smallest one of the row, so a tall title cannot tie the two lines beside
    it together. What lies above each other, such as a stamp over text, never shares a row.
    """

    def __init__(self, item: _Item) -> None:
        self.items: list[_Item] = []
        self.smallest = item
        # Those that take up width, from left to right. They hardly overlap, so their right edges are
        # in order too, and a sheet with thousands of columns does not compare every pair of cells.
        self._wide: list[_Item] = []
        self.add(item)

    def add(self, item: _Item) -> None:
        self.items.append(item)
        if item.height < self.smallest.height:
            self.smallest = item
        if item.right > item.left:
            insort(self._wide, item, key=lambda i: i.left)

    def has_room_for(self, item: _Item) -> bool:
        index = bisect_right(self._wide, item.left, key=lambda i: i.right)
        while index < len(self._wide) and self._wide[index].left < item.right:
            if _collide(item, self._wide[index]):
                return False
            index += 1
        return True


def _group_rows(items: list[_Item]) -> list[list[_Item]]:
    rows: list[_Row] = []
    for item in sorted(items, key=lambda i: (i.top + i.bottom, i.left)):
        best, best_overlap = None, 0.4
        for row in rows[-4:]:
            overlap = _shared_height(item, row.smallest)
            if overlap > best_overlap and row.has_room_for(item):
                best, best_overlap = row, overlap
        if best is None:
            rows.append(_Row(item))
        else:
            best.add(item)
    return [sorted(row.items, key=lambda i: i.left) for row in rows]


def _shared_height(one: _Item, other: _Item) -> float:
    shared = min(one.bottom, other.bottom) - max(one.top, other.top)
    return shared / max(min(one.height, other.height), 0.1)


def _collide(one: _Item, other: _Item) -> bool:
    shared = min(one.right, other.right) - max(one.left, other.left)
    return shared > 0.3 * min(one.right - one.left, other.right - other.left)


def _is_number(text: str) -> bool:
    return len(text) <= _LONGEST_NUMBER and _NUMBER.fullmatch(text) is not None


def _character_width(items: list[_Item]) -> float:
    widths = [(item.right - item.left) / len(item.text) for item in items if len(item.text) > 2]
    return max(median(widths), 0.5) if widths else max(median(item.size for item in items) * 0.5, 0.5)
