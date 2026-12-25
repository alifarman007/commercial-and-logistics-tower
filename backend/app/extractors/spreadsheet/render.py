"""Lays one planned page out: fills, gridlines, borders, text, pictures and the copyable table."""

from bisect import bisect_left
from collections import Counter
from collections.abc import Iterator
from dataclasses import dataclass, replace
from itertools import accumulate, count
from math import cos, radians, sin

from app.export.fonts import font_category
from app.export.text import render_text
from app.extractors.base import AssetFile, ExtractContext, PageResult
from app.extractors.spreadsheet.drawingml import missing_warnings
from app.extractors.spreadsheet.model import Anchor, Cell, Drawing, Edge, Range, Sheet, Style
from app.extractors.spreadsheet.numfmt import rounded_general
from app.extractors.spreadsheet.paging import PagePlan
from app.extractors.spreadsheet.pictures import store_picture
from app.extractors.spreadsheet.spill import (
    LINE_HEIGHT,
    PADDING,
    Spill,
    alignment,
    indent_width,
    may_exceed,
    text_width,
    wrapped_lines,
)
from app.schemas.layout import (
    BBox,
    Element,
    ImageElement,
    LineElement,
    PageLayout,
    PathElement,
    RectElement,
    Table,
    TableCell,
    TextElement,
    TextStyle,
)

MARGIN = 6.0
_EMPTY_PAGE = (595.0, 842.0)
_MAX_SIDE = 200_000.0
_GRID = Edge("grid", "#d9d9d9")
_WIDTHS = {"grid": 0.5, "medium": 1.5, "mediumDashed": 1.5, "mediumDashDot": 1.5, "mediumDashDotDot": 1.5,
           "slantDashDot": 1.5, "thick": 2.25, "double": 2.25}  # fmt: skip
_STROKES = {
    "dotted": "dotted", "hair": "dotted", "double": "double", "dashed": "dashed", "dashDot": "dashed",
    "dashDotDot": "dashed", "mediumDashed": "dashed", "mediumDashDot": "dashed",
    "mediumDashDotDot": "dashed", "slantDashDot": "dashed",
}  # fmt: skip
_STRENGTH = {name: rank for rank, name in enumerate(
    ("grid", "hair", "dotted", "dashDotDot", "dashDot", "dashed", "thin", "mediumDashDotDot", "slantDashDot",
     "mediumDashDot", "mediumDashed", "medium", "thick", "double"))}  # fmt: skip
"""When neighbours disagree about their shared border, the later one here is drawn."""
_MIN_FONT_SIZE = 3.0
_SHAPE_INSET = (7.2, 3.6)
"""Default distance between the edge of a text box and its text, across and down."""


@dataclass(frozen=True, slots=True)
class _Box:
    x: float
    y: float
    width: float
    height: float

    def bbox(self) -> BBox:
        return BBox(x=self.x, y=self.y, width=max(0.0, self.width), height=max(0.0, self.height))

    def inset(self, left: float, right: float) -> "_Box":
        if not left and not right:
            return self
        return _Box(self.x + left, self.y, max(0.0, self.width - left - right), self.height)


def render_page(plan: PagePlan, number: int, total: int, ctx: ExtractContext) -> PageResult:
    return _Page(plan, ctx).render(number, total)


def empty_page(name: str | None, warnings: list[str]) -> PageResult:
    layout = PageLayout(
        page_number=1, name=name, width=_EMPTY_PAGE[0], height=_EMPTY_PAGE[1], warnings=warnings
    )
    return PageResult(layout=layout, total_pages=1)


class _Page:
    """Positions are looked up by place on the page: 0 is the first visible row or left-most column."""

    def __init__(self, plan: PagePlan, ctx: ExtractContext) -> None:
        self._plan = plan
        self._ctx = ctx
        self._sheet: Sheet = plan.sheet
        self._rows = plan.rows
        self._columns = plan.columns[::-1] if plan.sheet.right_to_left else plan.columns
        self._row_at = {row: index for index, row in enumerate(self._rows)}
        self._column_at = {column: index for index, column in enumerate(self._columns)}
        self._merges, self._merged = self._place_merges()
        self._x = self._edges([self._sheet.columns.size(c) for c in self._columns])
        self._y = self._edges(self._row_heights())
        self._elements: list[Element] = []
        self._ids = count(1)
        self._assets: list[AssetFile] = []
        self._styles: dict[tuple[object, ...], TextStyle] = {}
        self._warnings = list(plan.warnings)
        origin = _Box(0, 0, 0, 0)
        self._last_box = (origin, origin.bbox())

    def render(self, number: int, total: int) -> PageResult:
        fills = self._fills()
        self._add_fills(fills)
        self._add_lines(fills)
        table = self._add_cells()
        right, bottom = self._add_drawings()
        layout = PageLayout(
            page_number=number,
            name=self._plan.name,
            width=min(_MAX_SIDE, max(self._x[-1], right) + MARGIN),
            height=min(_MAX_SIDE, max(self._y[-1], bottom) + MARGIN),
            elements=self._elements,
            tables=[table],
            warnings=self._warnings,
        )
        layout.text = render_text(layout)
        return PageResult(layout=layout, total_pages=total, assets=self._assets)

    # --- geometry --------------------------------------------------------------------------------

    @staticmethod
    def _edges(sizes: list[float]) -> list[float]:
        return list(accumulate(sizes, initial=MARGIN))

    def _place_merges(self) -> tuple[dict[tuple[int, int], Range], dict[tuple[int, int], tuple[int, int]]]:
        """Merged areas in page places by their first cell, and every place they cover."""
        areas: dict[tuple[int, int], Range] = {}
        covered: dict[tuple[int, int], tuple[int, int]] = {}
        for area in self._sheet.merges:
            if area.bottom < self._rows[0] or area.top > self._rows[-1]:
                continue
            rows = self._between(self._rows, area.top, area.bottom)
            columns = self._between(self._plan.columns, area.left, area.right)
            if not rows or not columns:
                continue
            if self._sheet.right_to_left:
                last = len(self._columns) - 1
                columns = range(last - columns[-1], last - columns[0] + 1)
            place = Range(rows[0], columns[0], rows[-1], columns[-1])
            key = (area.top, area.left)
            if any(cell in covered for cell in place.cells()):
                continue
            areas[key] = place
            covered.update(dict.fromkeys(place.cells(), key))
        return areas, covered

    @staticmethod
    def _between(indexes: list[int], first: int, last: int) -> range:
        return range(bisect_left(indexes, first), bisect_left(indexes, last + 1))

    def _row_heights(self) -> list[float]:
        axis = self._sheet.rows
        heights = {row: axis.size(row) for row in self._rows}
        if self._sheet.fit_rows:
            columns = self._plan.columns
            for row in self._rows:
                if row in axis.sizes:
                    continue
                for column in columns:
                    cell = self._sheet.cells.get((row, column))
                    if cell and (self._row_at[row], self._column_at[column]) not in self._merged:
                        heights[row] = max(heights[row], self._needed_height(cell, column))
        return [heights[row] for row in self._rows]

    def _needed_height(self, cell: Cell, column: int) -> float:
        """Height Excel gives a row for this cell: whole pixels, a little more than the font size."""
        style = cell.style
        line = round((style.font_size * 1.285 + 0.45) / 0.75) * 0.75
        if style.rotation == 255:  # one letter below the other
            return min(409.5, max(1, len(cell.shown.text.replace("\n", ""))) * line)
        if style.rotation:
            angle = radians(_degrees(style.rotation))
            long = max((text_width(part, style) for part in cell.shown.text.split("\n")), default=0.0)
            return min(409.5, abs(long * sin(angle)) + abs(line * cos(angle)) + 2 * PADDING)
        lines = 1
        if style.wrap and cell.kind == "text":
            room = self._sheet.columns.size(column) - 2 * PADDING - indent_width(style)
            lines = wrapped_lines(cell.shown.text, style, room)
        return min(409.5, lines * line)

    def _box(self, place: Range) -> _Box:
        x, y = self._x[place.left], self._y[place.top]
        return _Box(x, y, self._x[place.right + 1] - x, self._y[place.bottom + 1] - y)

    def _style(self, row: int, column: int) -> Style | None:
        return self._sheet.style_at(self._rows[row], self._columns[column])

    # --- fills, gridlines and borders ------------------------------------------------------------

    def _fills(self) -> list[list[str | None]]:
        fills = []
        for row in range(len(self._rows)):
            line = []
            for column in range(len(self._columns)):
                owner = self._merged.get((row, column))
                style = self._sheet.style_at(*owner) if owner else self._style(row, column)
                line.append(style.fill if style else None)
            fills.append(line)
        return fills

    def _add_fills(self, fills: list[list[str | None]]) -> None:
        """Rectangles as large as possible, so that no hairlines show between equal neighbours."""
        open_runs: dict[tuple[int, int, str], int] = {}
        for row in range(len(fills) + 1):
            runs = set(_runs(fills[row])) if row < len(fills) else set()
            for run in [run for run in open_runs if run not in runs]:
                first, last, color = run
                area = Range(open_runs.pop(run), first, row - 1, last)
                if color != "#ffffff":
                    box = self._box(area).bbox()
                    self._elements.append(RectElement(id=self._id("r"), bbox=box, fill=color))
            for run in runs:
                open_runs.setdefault(run, row)
        self._elements.sort(key=lambda e: (e.bbox.y, e.bbox.x))  # sets have no stable order

    def _add_lines(self, fills: list[list[str | None]]) -> None:
        rows, columns = len(self._rows), len(self._columns)
        across: list[list[Edge | None]] = [[None] * columns for _ in range(rows + 1)]
        down: list[list[Edge | None]] = [[None] * rows for _ in range(columns + 1)]
        diagonals: list[LineElement] = []
        if self._sheet.gridlines:
            self._add_gridlines(fills, across, down)
        for row in range(rows):
            for column in range(columns):
                style = self._style(row, column)
                if style is None or not style.has_border:
                    continue
                left, right = (
                    (style.right, style.left) if self._sheet.right_to_left else (style.left, style.right)
                )
                owner = self._merged.get((row, column))
                area = self._merges[owner] if owner else Range(row, column, row, column)
                if row == area.top:
                    across[row][column] = _stronger(across[row][column], style.top)
                if row == area.bottom:
                    across[row + 1][column] = _stronger(across[row + 1][column], style.bottom)
                if column == area.left:
                    down[column][row] = _stronger(down[column][row], left)
                if column == area.right:
                    down[column + 1][row] = _stronger(down[column + 1][row], right)
                if (row, column) == (area.top, area.left):
                    diagonals += self._diagonals(style, self._box(area))
        self._open_spilled(down)
        lines = [
            (edge, self._x[first], self._y[row], self._x[last + 1], self._y[row])
            for row, line in enumerate(across)
            for first, last, edge in _runs(line)
        ] + [
            (edge, self._x[column], self._y[first], self._x[column], self._y[last + 1])
            for column, line in enumerate(down)
            for first, last, edge in _runs(line)
        ]
        lines.sort(key=lambda line: _STRENGTH.get(line[0].style, 0))  # borders cover gridlines
        self._elements += [self._line(*line) for line in lines]
        self._elements += diagonals

    def _add_gridlines(self, fills, across: list[list[Edge | None]], down: list[list[Edge | None]]) -> None:
        """Gridlines show between cells without a fill, but not inside merges."""
        rows, columns = len(self._rows), len(self._columns)

        def bare(row: int, column: int) -> bool:
            return not (0 <= row < rows and 0 <= column < columns) or fills[row][column] is None

        def joined(first: tuple[int, int], second: tuple[int, int]) -> bool:
            return first in self._merged and self._merged[first] == self._merged.get(second)

        plain_rows = [
            not any(fills[row]) and not any((row, column) in self._merged for column in range(columns))
            for row in range(rows)
        ]
        for row in range(rows + 1):
            if all(plain_rows[max(0, row - 1) : row + 1]):
                across[row] = [_GRID] * columns
                continue
            for column in range(columns):
                above, below = (row - 1, column), (row, column)
                if bare(*above) and bare(*below) and not joined(above, below):
                    across[row][column] = _GRID
        for column in range(columns + 1):
            for row in range(rows):
                if plain_rows[row]:
                    down[column][row] = _GRID
                    continue
                before, after = (row, column - 1), (row, column)
                if bare(*before) and bare(*after) and not joined(before, after):
                    down[column][row] = _GRID

    def _open_spilled(self, down: list[list[Edge | None]]) -> None:
        """Take out the lines that a text would cross; Excel hides gridlines and borders alike."""
        for place, row in enumerate(self._rows):
            for start in self._plan.columns:
                spill = self._plan.spills.get((row, start))
                if spill is None or spill.first == spill.last:
                    continue
                covered = sorted(
                    self._column_at[c] for c in range(spill.first, spill.last + 1) if c in self._column_at
                )
                for column in covered[1:]:
                    down[column][place] = None

    def _line(self, edge: Edge, x1: float, y1: float, x2: float, y2: float) -> LineElement:
        width = _WIDTHS.get(edge.style, 0.75)
        if edge.style in ("thin", "medium", "thick"):  # close the corners
            half = width / 2
            x1, y1, x2, y2 = (x1, y1 - half, x2, y2 + half) if x1 == x2 else (x1 - half, y1, x2 + half, y2)
        return LineElement(
            id=self._id("l"),
            x1=x1,
            y1=y1,
            x2=x2,
            y2=y2,
            color=edge.color,
            width=width,
            style=_STROKES.get(edge.style, "solid"),
        )

    def _diagonals(self, style: Style, box: _Box) -> Iterator[LineElement]:
        right, bottom = box.x + box.width, box.y + box.height
        if style.diagonal_down:
            yield self._diagonal(style.diagonal_down, box.x, box.y, right, bottom)
        if style.diagonal_up:
            yield self._diagonal(style.diagonal_up, box.x, bottom, right, box.y)

    def _diagonal(self, edge: Edge, x1: float, y1: float, x2: float, y2: float) -> LineElement:
        line = self._line(edge, x1, y1, x2, y2)
        return line.model_copy(
            update={"x1": round(x1, 2), "y1": round(y1, 2), "x2": round(x2, 2), "y2": round(y2, 2)}
        )

    # --- text ------------------------------------------------------------------------------------

    def _add_cells(self) -> Table:
        cells = []
        headers = self._sheet.headers | self._evident_headers()
        for row_place in range(len(self._rows)):
            for column in self._plan.columns:
                column_place = self._column_at[column]
                owner = self._merged.get((row_place, column_place))
                key = owner or (self._rows[row_place], column)
                cell = self._sheet.cells.get(key)
                if cell is None:
                    continue
                area = (
                    self._merges[owner] if owner else Range(row_place, column_place, row_place, column_place)
                )
                if owner and not self._begins(area, owner, row_place, column_place):
                    continue
                box = self._box(area)
                elements = list(
                    self._cell_text(cell, *key, box, merged=owner is not None, body=self._plan.body_size)
                )
                self._elements += elements
                shown = " ".join(part.text for part in cell.shown.parts if part.text)
                cells.append(
                    TableCell(
                        row=row_place,
                        column=self._first_column(area),
                        row_span=area.bottom - area.top + 1,
                        column_span=area.right - area.left + 1,
                        text=shown,
                        header=key in headers,
                        bbox=self._bbox(box),
                        element_ids=[element.id for element in elements],
                    )
                )
        whole = _Box(self._x[0], self._y[0], self._x[-1] - self._x[0], self._y[-1] - self._y[0])
        return Table(
            id="table-1",
            bbox=whole.bbox(),
            title=self._plan.name,
            row_count=len(self._rows),
            column_count=len(self._columns),
            cells=cells,
        )

    def _begins(self, area: Range, owner: tuple[int, int], row: int, column: int) -> bool:
        """Whether a merged range starts here. Its text belongs to its first cell, which can be hidden."""
        first = area.right if self._sheet.right_to_left else area.left
        return (row, column) == (area.top, first) and owner[0] > self._plan.after_row

    def _first_column(self, area: Range) -> int:
        """Column of an area counted in sheet order, which runs from the right in some sheets."""
        return len(self._columns) - 1 - area.right if self._sheet.right_to_left else area.left

    def _evident_headers(self) -> set[tuple[int, int]]:
        """Rows of bold or filled labels that stand right above rows of data."""
        found: set[tuple[int, int]] = set()
        previous: list[tuple[int, int]] = []
        for row in self._rows:
            keys = [(row, column) for column in self._plan.columns if (row, column) in self._sheet.cells]
            if not keys:
                previous = []
                continue
            looks_like_header = len(keys) >= 2 and all(self._is_label(key) for key in keys)
            if previous and not looks_like_header and 2 * len(keys) >= len(previous):
                found.update(previous)
            previous = keys if looks_like_header else []
        return found

    def _is_label(self, key: tuple[int, int]) -> bool:
        cell = self._sheet.cells[key]
        return cell.kind == "text" and (cell.style.bold or cell.style.fill not in (None, "#ffffff"))

    def _cell_text(
        self, cell: Cell, row: int, column: int, box: _Box, *, merged: bool, body: float
    ) -> Iterator[TextElement]:
        style, shown = cell.style, cell.shown
        if shown.color:
            style = replace(style, color=shown.color)
        if style.rotation:
            yield self._turned_text(cell, box, style)
            return
        align = alignment(cell, self._sheet.right_to_left)
        indent = indent_width(style)
        if indent:
            box = box.inset(indent if align == "left" else 0, indent if align == "right" else 0)
        role = _role(cell, body)
        if cell.kind in ("number", "date"):
            yield from self._number_text(cell, box, style, align)
            return
        if len(shown.parts) > 1:
            yield from self._split_text(cell, box, style, role)
            return

        text, clip, vertical = shown.text, False, None
        room = box.width - 2 * PADDING
        wraps = style.wrap or style.horizontal in ("justify", "distributed")
        if wraps:
            style = _fitted(text, style, room, box)
            if clip := _is_taller(wrapped_lines(text, style, room), style, box):
                vertical = "top"  # what does not fit is always the end of the text
        else:
            text = text.replace("\n", " ")
            if spill := self._plan.spills.get((row, column)):
                box, align = self._spill_box(box, spill, align, style)
                clip = spill.clipped
            elif style.shrink:
                style = self._shrunk(style, text_width(text, style), room)
            elif merged and may_exceed(text, style, room):
                clip = text_width(text, style) > room
        yield self._text(text, box, style, align, vertical=vertical, wrap=wraps, clip=clip, role=role)

    def _bbox(self, box: _Box) -> BBox:
        """The same object for a cell and its text; on long sheets that saves much time."""
        if box is not self._last_box[0]:
            self._last_box = (box, box.bbox())
        return self._last_box[1]

    def _spill_box(self, box: _Box, spill: Spill, align: str, style: Style) -> tuple[_Box, str]:
        """The box of a text stretched over the neighbours it may cover."""
        places = [self._column_at[c] for c in range(spill.first, spill.last + 1) if c in self._column_at]
        if len(places) < 2:
            return box, align
        left, right = self._x[min(places)], self._x[max(places) + 1]
        if align == "left":
            left = box.x  # keeps the indent
        elif align == "right":
            right = box.x + box.width
        elif style.horizontal != "centerContinuous":
            # Centred text stays centred on its own cell. When one side is blocked it starts there.
            before, after = box.x - left, right - box.x - box.width
            if spill.clipped and min(before, after) < max(before, after):
                align = "left" if before < after else "right"
            else:
                reach = max(before, after)
                left, right = box.x - reach, box.x + box.width + reach
        return _Box(left, box.y, right - left, box.height), align

    def _number_text(self, cell: Cell, box: _Box, style: Style, align: str) -> Iterator[TextElement]:
        """A number never runs over its neighbours; it gets smaller where Excel would show ####."""
        shown = cell.shown
        parts = [part for part in shown.parts if part.text]
        room = box.width - 2 * PADDING
        whole = [part.lead + part.text + part.trail for part in shown.parts]
        needed = 0.0
        if shown.fill or may_exceed("".join(whole), style, room):
            needed = sum(text_width(text, style) for text in whole)
        text = parts[0].text if parts else ""
        if needed > room and style.number_format == "General" and isinstance(cell.value, float):
            text = _general_that_fits(cell.value, text, style, room)
            needed = text_width(text, style)
        style = self._shrunk(style, needed, room)
        if shown.fill and shown.fill != " ":
            repeat = int(max(0.0, room - needed) / max(text_width(shown.fill, style), 0.1))
            line = shown.parts[0].text + shown.fill * repeat + shown.parts[1].text
            yield self._text(line, box, style, "left")
            return
        if shown.fill:
            yield from self._split_text(cell, box, style, "table_cell")
            return
        lead, trail = (
            text_width(pad, style) if pad else 0.0 for pad in (shown.parts[0].lead, shown.parts[0].trail)
        )
        yield self._text(text, box.inset(lead, trail), style, align)

    def _split_text(self, cell: Cell, box: _Box, style: Style, role: str) -> Iterator[TextElement]:
        """Accounting formats: the currency sign at the left edge, the amount at the right one."""
        for part, align in zip(cell.shown.parts, ("left", "right"), strict=True):
            if part.text:
                lead, trail = (text_width(pad, style) if pad else 0.0 for pad in (part.lead, part.trail))
                yield self._text(part.text, box.inset(lead, trail), style, align, role=role)

    @staticmethod
    def _shrunk(style: Style, needed: float, room: float) -> Style:
        if needed <= room + 0.5 or needed <= 0:
            return style
        return replace(style, font_size=max(_MIN_FONT_SIZE, style.font_size * max(room, 1.0) / needed))

    def _turned_text(self, cell: Cell, box: _Box, style: Style) -> TextElement:
        """Text at an angle or stacked. The element's box is the one before turning it."""
        text = cell.shown.text
        horizontal = alignment(cell, self._sheet.right_to_left)
        if style.horizontal == "general":  # Excel lets it lean on this side
            horizontal = "left" if style.rotation < 90 or style.rotation == 180 else "right"
        vertical = _vertical(style)
        if style.rotation == 255:
            return self._text("\n".join(text.replace("\n", "")), box, style, "center")
        angle = _degrees(style.rotation)
        if abs(angle) == 90:
            turned = _Box(
                box.x + (box.width - box.height) / 2,
                box.y + (box.height - box.width) / 2,
                box.height,
                box.width,
            )
            up = angle > 0
            along = {"bottom": "left", "middle": "center", "top": "right"}[vertical]
            across = {"left": "top", "right": "bottom"}.get(horizontal, "middle")
            if not up:
                along = {"left": "right", "right": "left"}.get(along, along)
                across = {"top": "bottom", "bottom": "top"}.get(across, across)
            lines = wrapped_lines(text, style, turned.width - 2 * PADDING) if style.wrap else 1
            fits = lines * style.font_size * LINE_HEIGHT <= turned.height + 2
            if not style.wrap:
                longest = max(text_width(part, style) for part in text.split("\n"))
                fits = fits and longest + 2 * PADDING <= turned.width
            return self._text(
                text, turned, style, along, vertical=across, rotation=-angle, wrap=style.wrap, clip=not fits
            )
        width = max(text_width(part, style) for part in text.split("\n")) + 2 * PADDING + 1
        height = (text.count("\n") + 1) * style.font_size * LINE_HEIGHT
        turn = radians(angle)
        full_width = width * abs(cos(turn)) + height * abs(sin(turn))
        full_height = width * abs(sin(turn)) + height * abs(cos(turn))
        x = {"left": box.x, "right": box.x + box.width - full_width}.get(
            horizontal, box.x + (box.width - full_width) / 2
        )
        y = {"top": box.y, "middle": box.y + (box.height - full_height) / 2}.get(
            vertical, box.y + box.height - full_height
        )
        turned = _Box(x + (full_width - width) / 2, y + (full_height - height) / 2, width, height)
        return self._text(text, turned, style, "center", vertical="middle", rotation=-angle)

    def _text(
        self,
        text: str,
        box: _Box,
        style: Style,
        align: str,
        *,
        vertical: str | None = None,
        rotation: float = 0,
        wrap: bool = False,
        clip: bool = False,
        role: str = "table_cell",
    ) -> TextElement:
        vertical = vertical or _vertical(style)
        clip = clip or (not rotation and _is_taller(1, style, box))
        key = (style, align, vertical)
        if key not in self._styles:
            self._styles[key] = TextStyle(
                font_family=style.font_name or None,
                font_category=font_category(style.font_name),
                font_size=style.font_size,
                bold=style.bold,
                italic=style.italic,
                underline=style.underline,
                strikethrough=style.strike,
                color=style.color or "#000000",
                align=align,
                vertical_align=vertical,
            )
        return TextElement(
            id=self._id("t"),
            bbox=self._bbox(box),
            rotation=rotation,
            text=text,
            fit="box",
            wrap=wrap,
            clip=clip,
            role=role,
            style=self._styles[key],
        )

    # --- drawings --------------------------------------------------------------------------------

    def _add_drawings(self) -> tuple[float, float]:
        """Draw what starts on this page. Returns how far right and down it reaches."""
        right = bottom = 0.0
        unreadable: Counter[str] = Counter()
        for drawing in self._sheet.drawings:
            if not self._plan.after_row < max(drawing.start.row, 1) <= self._rows[-1]:
                continue
            box = self._drawing_box(drawing)
            if drawing.kind == "picture":
                asset = store_picture(drawing.image, drawing.crop, self._ctx.work_dir)
                if asset is None:
                    unreadable["picture"] += 1
                    continue
                self._assets.append(asset)
                self._elements.append(
                    ImageElement(
                        id=self._id("i"),
                        bbox=box.bbox(),
                        rotation=drawing.rotation,
                        asset_id=asset.id,
                        description=drawing.description,
                    )
                )
            elif drawing.kind == "line":
                self._elements.append(self._drawn_line(drawing, box))
            else:
                self._elements += self._shape(drawing, box)
            right, bottom = max(right, box.x + box.width), max(bottom, box.y + box.height)
        self._warnings += missing_warnings(unreadable)
        return right, bottom

    def _drawing_box(self, drawing: Drawing) -> _Box:
        x, y = self._point(drawing.start, drawing.relative)
        if drawing.end:
            end_x, end_y = self._point(drawing.end, drawing.relative)
            width, height = end_x - x, end_y - y
        else:
            width, height = drawing.width, drawing.height
            if self._sheet.right_to_left:
                width = -width
        if width < 0:  # sheets that run from right to left
            x, width = x + width, -width
        height = max(0.0, height)
        left, top, right, bottom = drawing.box
        box = _Box(x + left * width, y + top * height, (right - left) * width, (bottom - top) * height)
        if drawing.rotation and drawing.width and drawing.height and drawing.box == (0, 0, 1, 1):
            center_x, center_y = box.x + box.width / 2, box.y + box.height / 2
            box = _Box(
                center_x - drawing.width / 2, center_y - drawing.height / 2, drawing.width, drawing.height
            )
        return box

    def _point(self, anchor: Anchor, relative: bool) -> tuple[float, float]:
        """Page position of an anchor; hidden rows and columns have no width."""
        columns = self._plan.columns
        if anchor.row == 0:
            before = sum(self._sheet.columns.size(c) for c in range(1, columns[0]))
            above = sum(self._sheet.rows.size(r) for r in range(1, self._rows[0]))
            return MARGIN + max(0.0, anchor.dx - before), MARGIN + max(0.0, anchor.dy - above)
        row = bisect_left(self._rows, anchor.row)
        dy = anchor.dy if row < len(self._rows) and self._rows[row] == anchor.row else 0.0
        height = self._y[min(row + 1, len(self._rows))] - self._y[row]
        y = self._y[row] + min(dy * height if relative else dy, height)
        column = bisect_left(columns, anchor.column)
        inside = column < len(columns) and columns[column] == anchor.column
        width = self._sheet.columns.size(anchor.column) if inside else 0.0
        dx = min(anchor.dx * width if relative else anchor.dx, width)
        if self._sheet.right_to_left:
            return self._x[len(columns) - column] - dx, y
        return self._x[column] + dx, y

    def _drawn_line(self, drawing: Drawing, box: _Box) -> LineElement:
        top, bottom = box.y, box.y + box.height
        if drawing.flipped:
            top, bottom = bottom, top
        return LineElement(
            id=self._id("l"),
            x1=box.x,
            y1=top,
            x2=box.x + box.width,
            y2=bottom,
            color=drawing.stroke or "#000000",
            width=drawing.stroke_width,
            style=drawing.stroke_style,
        )

    def _shape(self, drawing: Drawing, box: _Box) -> Iterator[Element]:
        if drawing.fill or drawing.stroke:
            paint = {
                "fill": drawing.fill,
                "stroke": drawing.stroke,
                "stroke_width": drawing.stroke_width if drawing.stroke else 0,
                "stroke_style": drawing.stroke_style,
            }
            if drawing.ellipse:
                yield PathElement(id=self._id("p"), bbox=box.bbox(), d=_ellipse(box), **paint)
            else:
                radius = drawing.radius * min(box.width, box.height)
                yield RectElement(id=self._id("r"), bbox=box.bbox(), radius=radius, **paint)
        if drawing.text:
            across, down = _SHAPE_INSET
            inner = _Box(
                box.x + across,
                box.y + down,
                max(1.0, box.width - 2 * across),
                max(1.0, box.height - 2 * down),
            )
            yield self._text(
                drawing.text,
                inner,
                replace(drawing.style, rotation=0),
                drawing.style.horizontal,
                rotation=drawing.rotation - _degrees(drawing.style.rotation),
                wrap=drawing.style.wrap,
                role="text",
            )

    def _id(self, prefix: str) -> str:
        return f"{prefix}{next(self._ids)}"


def _runs(line: list) -> Iterator[tuple[int, int, object]]:
    """First place, last place and value of every run of equal values that are not None."""
    start = 0
    for index in range(1, len(line) + 1):
        if index == len(line) or line[index] != line[start]:
            if line[start] is not None:
                yield start, index - 1, line[start]
            start = index


def _stronger(first: Edge | None, second: Edge | None) -> Edge | None:
    if first is None or second is None:
        return first or second
    return second if _STRENGTH.get(second.style, 6) > _STRENGTH.get(first.style, 6) else first


def _is_taller(lines: int, style: Style, box: _Box) -> bool:
    """Whether lines of text clearly need more height than the box has."""
    line = style.font_size * LINE_HEIGHT
    return lines * line > box.height + line * 0.3


def _fitted(text: str, style: Style, room: float, box: _Box) -> Style:
    """A slightly smaller font when that is enough to show all of a wrapped text.

    Lines break a little differently in a browser than in Excel, so a row that Excel made just high
    enough can be a line short. Text that needs a lot more height is cut off in Excel too.
    """
    for share in (1, 0.97, 0.94, 0.91, 0.88):
        smaller = style if share == 1 else replace(style, font_size=style.font_size * share)
        if not _is_taller(wrapped_lines(text, smaller, room), smaller, box):
            return smaller
    return style


def _vertical(style: Style) -> str:
    return {"center": "middle", "distributed": "middle", "top": "top", "justify": "top"}.get(
        style.vertical, "bottom"
    )


def _degrees(rotation: int) -> int:
    """Counter-clockwise angle for a stored rotation."""
    return rotation if rotation <= 90 else 90 - rotation if rotation <= 180 else 0


def _role(cell: Cell, body_size: float) -> str:
    if cell.kind != "text" or not cell.shown.text.strip():
        return "table_cell"
    ratio = cell.style.font_size / body_size
    if ratio >= 1.4:
        return "title"
    return "heading" if ratio >= 1.15 and cell.style.bold else "table_cell"


def _general_that_fits(value: float, text: str, style: Style, room: float) -> str:
    """Drop decimals that do not fit, as Excel does, but only from the fifth decimal on.

    Excel would go on and show 1235 for 1234.56; four decimals and more are noise in a document,
    fewer may be cents.
    """
    if "." not in text or "E" in text:
        return text
    decimals = len(text.partition(".")[2])
    while decimals > 4 and text_width(text, style) > room:
        decimals -= 1
        text = rounded_general(value, decimals)
    return text


def _ellipse(box: _Box) -> str:
    rx, ry = box.width / 2, box.height / 2
    return (
        f"M{box.x:.2f} {box.y + ry:.2f}a{rx:.2f} {ry:.2f} 0 1 0 {box.width:.2f} 0"
        f"a{rx:.2f} {ry:.2f} 0 1 0 {-box.width:.2f} 0Z"
    )
