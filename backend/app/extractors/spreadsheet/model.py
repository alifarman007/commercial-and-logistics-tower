"""The one sheet model every file format is converted into before it is laid out.

Rows and columns are numbered from 1, as people see them. Lengths are points.
"""

from collections.abc import Iterator
from dataclasses import dataclass, field, replace
from math import isfinite
from typing import Literal, NamedTuple

from openpyxl.utils.cell import range_boundaries

from app.extractors.spreadsheet.numfmt import Formatted, Part, format_value, is_date_format

MAX_ROW, MAX_COLUMN = 1_048_576, 16_384

CellKind = Literal["text", "number", "date", "boolean", "error"]


class Range(NamedTuple):
    """An inclusive block of cells."""

    top: int
    left: int
    bottom: int
    right: int

    @classmethod
    def parse(cls, reference: str) -> "Range | None":
        """``A1:C3``, ``$A$1``, ``A:C`` or ``1:3`` as a range; None when it is not one."""
        try:
            left, top, right, bottom = range_boundaries(reference)
        except (ValueError, TypeError):
            return None
        area = cls(top or 1, left or 1, bottom or MAX_ROW, right or MAX_COLUMN)
        inside = area.top <= area.bottom <= MAX_ROW and area.left <= area.right <= MAX_COLUMN
        return area if inside else None

    def contains(self, row: int, column: int) -> bool:
        return self.top <= row <= self.bottom and self.left <= column <= self.right

    def cells(self) -> Iterator[tuple[int, int]]:
        return ((r, c) for r in range(self.top, self.bottom + 1) for c in range(self.left, self.right + 1))


@dataclass(frozen=True, slots=True)
class Edge:
    """One border line, named as in the file format: thin, medium, dashed, double, ..."""

    style: str
    color: str = "#000000"


@dataclass(frozen=True, slots=True)
class Style:
    """Everything that decides how a cell looks, with colours already resolved."""

    font_name: str = "Calibri"
    font_size: float = 11
    bold: bool = False
    italic: bool = False
    underline: bool = False
    strike: bool = False
    color: str | None = None
    """None is the automatic text colour, black."""
    fill: str | None = None
    left: Edge | None = None
    right: Edge | None = None
    top: Edge | None = None
    bottom: Edge | None = None
    diagonal_up: Edge | None = None
    diagonal_down: Edge | None = None
    horizontal: str = "general"
    vertical: str = "bottom"
    indent: int = 0
    wrap: bool = False
    shrink: bool = False
    rotation: int = 0
    """As stored: 1-90 counter-clockwise, 91-180 clockwise by the amount above 90, 255 stacked."""
    number_format: str = "General"

    @property
    def has_border(self) -> bool:
        return bool(
            self.left or self.right or self.top or self.bottom or self.diagonal_up or self.diagonal_down
        )

    @property
    def matters_when_empty(self) -> bool:
        """Whether the style changes the page although the cell holds nothing."""
        return self.fill is not None or self.has_border or self.horizontal == "centerContinuous"

    @property
    def is_visible(self) -> bool:
        """Whether an empty cell with this style can be seen on a white page."""
        return self.has_border or self.fill not in (None, "#ffffff")


@dataclass(slots=True)
class Cell:
    kind: CellKind
    value: str | float | bool
    """The stored value, for conditional formatting."""
    shown: Formatted
    style: Style


@dataclass(slots=True)
class Axis:
    """Sizes of the rows or of the columns of a sheet."""

    default: float
    sizes: dict[int, float] = field(default_factory=dict)
    hidden: set[int] = field(default_factory=set)
    default_hidden: bool = False
    """Rows that the file does not mention are hidden (Excel's "hide unused rows")."""

    def is_hidden(self, index: int) -> bool:
        return index in self.hidden or (self.default_hidden and index not in self.sizes)

    def size(self, index: int) -> float:
        return 0.0 if self.is_hidden(index) else self.sizes.get(index, self.default)


class Anchor(NamedTuple):
    """A point on the sheet: an offset into a cell, or into the whole sheet when row is 0."""

    row: int
    column: int
    dx: float
    dy: float


@dataclass(slots=True)
class Drawing:
    """A picture, text box or line that floats above the cells."""

    kind: Literal["picture", "shape", "line"]
    start: Anchor
    end: Anchor | None = None
    width: float = 0
    height: float = 0
    """Used when there is no end anchor."""
    relative: bool = False
    """The anchors' offsets are fractions of the row and column, not points."""
    box: tuple[float, float, float, float] = (0, 0, 1, 1)
    """Part of the anchored area it covers (left, top, right, bottom), for members of a group."""
    rotation: float = 0
    flipped: bool = False
    """For lines: runs from the bottom left to the top right."""
    image: bytes = b""
    crop: tuple[float, float, float, float] = (0, 0, 0, 0)
    description: str | None = None
    text: str = ""
    style: Style = Style()
    fill: str | None = None
    stroke: str | None = None
    stroke_width: float = 0
    stroke_style: str = "solid"
    radius: float = 0
    ellipse: bool = False


@dataclass(slots=True)
class Sheet:
    name: str
    rows: Axis
    columns: Axis
    cells: dict[tuple[int, int], Cell] = field(default_factory=dict)
    """Cells with content."""
    blanks: dict[tuple[int, int], Style] = field(default_factory=dict)
    """Empty cells that have a fill or a border."""
    silent: set[tuple[int, int]] = field(default_factory=set)
    """Cells that hold something but show nothing, such as a formula with an empty result."""
    row_styles: dict[int, Style] = field(default_factory=dict)
    column_styles: dict[int, Style] = field(default_factory=dict)
    merges: list[Range] = field(default_factory=list)
    drawings: list[Drawing] = field(default_factory=list)
    headers: set[tuple[int, int]] = field(default_factory=set)
    """Cells the file itself declares to be column headings."""
    gridlines: bool = True
    right_to_left: bool = False
    fit_rows: bool = False
    """Row heights are not stored, so rows grow with their text as Excel does on opening."""
    date1904: bool = False
    warnings: list[str] = field(default_factory=list)

    def style_at(self, row: int, column: int) -> Style | None:
        """Style of any cell, falling back to its row and then its column."""
        if cell := self.cells.get((row, column)):
            return cell.style
        return self.blanks.get((row, column)) or self.row_styles.get(row) or self.column_styles.get(column)

    def restyle(self, row: int, column: int, changes: dict[str, object]) -> None:
        """Lay formatting over a cell, creating a blank one when needed."""
        style = replace(self.style_at(row, column) or Style(), **changes)
        if cell := self.cells.get((row, column)):
            cell.style = style
            if "number_format" in changes and cell.kind in ("number", "date"):
                cell.shown = format_value(cell.value, style.number_format, date1904=self.date1904)
        else:
            self.blanks[row, column] = style


@dataclass(slots=True)
class Workbook:
    sheets: list[Sheet]
    hidden_sheets: list[str] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)
    """About the whole file; shown on the first page."""


def plain(text: str) -> Formatted:
    return Formatted(text, (Part(text),))


def text_cell(value: str, style: Style) -> Cell | None:
    """A cell holding text, or None when nothing of it is shown."""
    shown = format_value(value, style.number_format)
    return Cell("text", value, shown, style) if shown.text else None


def number_cell(value: float, style: Style, *, date1904: bool = False) -> Cell | None:
    if not isfinite(value):
        return fixed_cell("error", "#NUM!", style)
    shown = format_value(value, style.number_format, date1904=date1904)
    if not shown.text.strip() and not shown.fill:
        return None
    return Cell("date" if is_date_format(style.number_format) else "number", value, shown, style)


def fixed_cell(kind: CellKind, value: bool | str, style: Style) -> Cell:
    """A boolean or an error value, which number formats do not touch."""
    text = ("TRUE" if value else "FALSE") if kind == "boolean" else str(value)
    return Cell(kind, value, plain(text), style)
