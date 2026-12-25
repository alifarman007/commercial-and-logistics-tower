"""Decides which rows and columns of a workbook are shown, and on which page."""

from collections import Counter
from collections.abc import Iterable
from dataclasses import dataclass, field
from itertools import accumulate, pairwise

from openpyxl.utils import get_column_letter

from app.extractors.spreadsheet.errors import too_many_pages
from app.extractors.spreadsheet.model import MAX_COLUMN, MAX_ROW, Drawing, Range, Sheet, Workbook
from app.extractors.spreadsheet.spill import Spill, find_spills

MAX_PAGE_ROWS = 300
MAX_PAGE_CELLS = 4000
MAX_PAGE_AREA = 120_000
"""Rows times columns, empty cells included: a sheet used out to its last column gets short pages."""
_TAIL_ROWS, _TAIL_COLUMNS = 100, 26
"""Formatted but empty cells this far past the content still belong to it; more is filler."""
_GAP_ROWS, _GAP_COLUMNS = 100, 40
"""Longer runs of nothing at all are left out of the pages."""
_MAX_DRAWING_ROWS, _MAX_DRAWING_COLUMNS = 1000, 200


@dataclass(slots=True)
class PagePlan:
    name: str
    sheet: Sheet
    rows: list[int]
    """Visible rows, top to bottom."""
    columns: list[int]
    """Visible columns in the order of the sheet."""
    spills: dict[tuple[int, int], Spill]
    after_row: int
    """Last row of the page before, 0 on the first page of a sheet."""
    body_size: float
    """The most common font size of the sheet; clearly larger text is a title."""
    warnings: list[str] = field(default_factory=list)


def plan_pages(workbook: Workbook, max_pages: int) -> list[PagePlan]:
    """Cut the workbook into pages. Sheets without content get none."""
    plans: list[PagePlan] = []
    for sheet in workbook.sheets:
        plans += _plan_sheet(sheet)
        if len(plans) > max_pages:
            raise too_many_pages(max_pages)
    return plans


def _plan_sheet(sheet: Sheet) -> list[PagePlan]:
    spills = find_spills(sheet)
    used = _used_range(sheet, spills)
    if used is None:
        return []
    warnings = list(sheet.warnings)
    columns: list[int] = []
    for first, last in _blocks(_occupied_columns(sheet, used, spills), _GAP_COLUMNS):
        if columns and first - columns[-1] > 1:
            left_out = f"{get_column_letter(columns[-1] + 1)} to {get_column_letter(first - 1)}"
            warnings.append(f"Columns {left_out} are empty and were left out.")
        columns += [c for c in range(first, last + 1) if not sheet.columns.is_hidden(c)]
    chunks = []
    counts = Counter(row for row, _ in sheet.cells)
    glued = _glued_rows(sheet, used)
    for first, last in _blocks(_occupied_rows(sheet, used), _GAP_ROWS):
        rows = [r for r in range(first, last + 1) if not sheet.rows.is_hidden(r)]
        chunks += _split_rows(rows, counts, glued, MAX_PAGE_AREA // max(1, len(columns)))
    if not columns or not chunks:
        return []
    single = len(chunks) == 1
    sizes = Counter(cell.style.font_size for cell in sheet.cells.values())
    body_size = sizes.most_common(1)[0][0] if sizes else 11.0
    return [
        PagePlan(
            sheet.name if single else f"{sheet.name} (rows {rows[0]}-{rows[-1]})",
            sheet,
            rows,
            columns,
            spills,
            chunks[index - 1][-1] if index else 0,
            body_size,
            warnings if index == 0 else [],
        )
        for index, rows in enumerate(chunks)
    ]


def _used_range(sheet: Sheet, spills: dict[tuple[int, int], Spill]) -> Range | None:
    """The block that holds all content, stretched over the formatting right around it."""
    areas = [drawing_range(sheet, drawing) for drawing in sheet.drawings]
    rows = [row for row, _ in sheet.cells] + [r for a in areas for r in (a.top, a.bottom)]
    columns = [column for _, column in sheet.cells] + [c for a in areas for c in (a.left, a.right)]
    for spill in spills.values():
        columns += (spill.first, spill.last)
    visible = [key for key, style in sheet.blanks.items() if style.is_visible]
    if not rows:
        if not visible:
            return None
        rows, columns = [min(r for r, _ in visible)], [min(c for _, c in visible)]
    top, bottom, left, right = min(rows), max(rows), min(columns), max(columns)
    # Merged cells count as formatting: a title merged across the page has empty cells to its right.
    edges = visible + [(a.bottom, a.right) for a in sheet.merges if (a.top, a.left) in sheet.cells]
    bottom = _stretch(bottom, (r for r, c in edges), _TAIL_ROWS)
    right = _stretch(right, (c for r, c in edges if top <= r <= bottom), _TAIL_COLUMNS)
    near = [(r, c) for r, c in visible if r <= bottom and c <= right]
    return Range(min([top, *(r for r, _ in near)]), min([left, *(c for _, c in near)]), bottom, right)


def _stretch(end: int, candidates: Iterable[int], limit: int) -> int:
    """Move the end out over the formatting that follows, but not over a stretch that is filler."""
    start = end
    for _, last in _blocks(sorted({c for c in candidates if c > start}), 0):
        if last - start > limit:
            break
        end = last
    return end


def _occupied_rows(sheet: Sheet, used: Range) -> list[int]:
    rows = {row for row, _ in sheet.cells}
    rows |= {row for (row, _), style in sheet.blanks.items() if style.is_visible}
    for area in [*sheet.merges, *(drawing_range(sheet, drawing) for drawing in sheet.drawings)]:
        rows.update(range(area.top, min(area.bottom, used.bottom) + 1))
    return sorted(row for row in rows | {used.top, used.bottom} if used.top <= row <= used.bottom)


def _occupied_columns(sheet: Sheet, used: Range, spills: dict[tuple[int, int], Spill]) -> list[int]:
    columns = {column for _, column in sheet.cells}
    columns |= {column for (_, column), style in sheet.blanks.items() if style.is_visible}
    for area in [*sheet.merges, *(drawing_range(sheet, drawing) for drawing in sheet.drawings)]:
        columns.update(range(area.left, min(area.right, used.right) + 1))
    for spill in spills.values():
        columns.update(range(spill.first, spill.last + 1))
    return sorted(c for c in columns | {used.left, used.right} if used.left <= c <= used.right)


def _blocks(occupied: list[int], gap: int) -> list[tuple[int, int]]:
    """Runs of occupied rows or columns; short gaps stay inside a run."""
    blocks: list[tuple[int, int]] = []
    for index in occupied:
        if blocks and index - blocks[-1][1] <= gap + 1:
            blocks[-1] = (blocks[-1][0], index)
        else:
            blocks.append((index, index))
    return blocks


def _glued_rows(sheet: Sheet, used: Range) -> set[int]:
    """Rows that belong together with the next one, because a merged cell or drawing spans both."""
    steps: Counter[int] = Counter()
    for area in [*sheet.merges, *(drawing_range(sheet, drawing) for drawing in sheet.drawings)]:
        top, bottom = max(area.top, used.top), min(area.bottom, used.bottom)
        if top < bottom < top + MAX_PAGE_ROWS:  # taller ones have to be split anyway
            steps[top] += 1
            steps[bottom] -= 1
    marks = sorted(steps)
    levels = accumulate(steps[mark] for mark in marks)
    glued: set[int] = set()
    for (start, end), level in zip(pairwise(marks), levels, strict=False):
        if level > 0:
            glued.update(range(start, end))
    return glued


def _split_rows(rows: list[int], counts: Counter[int], glued: set[int], most: int) -> list[list[int]]:
    """Cut rows into pages of at most ``most`` rows, best not inside a merged cell or drawing."""
    most = min(most, MAX_PAGE_ROWS)
    pages = []
    start = 0
    while start < len(rows):
        end, cells = start, 0
        while end < len(rows) and end - start < most:
            cells += counts[rows[end]]
            if cells > MAX_PAGE_CELLS and end > start:
                break
            end += 1
        if end < len(rows):
            better = end
            while better > start and rows[better - 1] in glued:
                better -= 1
            end = better if better > start else end
        pages.append(rows[start:end])
        start = end
    return pages


def drawing_range(sheet: Sheet, drawing: Drawing) -> Range:
    """The cells a drawing covers."""
    start = drawing.start
    top, left = max(start.row, 1), max(start.column, 1)
    if drawing.end:
        bottom, right = max(top, drawing.end.row), max(left, drawing.end.column)
        # An end anchor at the very start of a cell does not reach into it.
        bottom -= bottom > top and drawing.end.dy <= 0
        right -= right > left and drawing.end.dx <= 0
    else:
        bottom = _walk(sheet.rows.size, top, start.dy + drawing.height, _MAX_DRAWING_ROWS)
        right = _walk(sheet.columns.size, left, start.dx + drawing.width, _MAX_DRAWING_COLUMNS)
    return Range(
        top,
        left,
        min(bottom, top + _MAX_DRAWING_ROWS, MAX_ROW),
        min(right, left + _MAX_DRAWING_COLUMNS, MAX_COLUMN),
    )


def _walk(size, index: int, distance: float, limit: int) -> int:
    """Index of the row or column that lies ``distance`` points after the start of ``index``."""
    last = index + limit
    while index < last and distance > size(index):
        distance -= size(index)
        index += 1
    return index
