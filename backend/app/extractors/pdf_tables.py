"""Find ruled tables from the straight lines, box edges and coloured cells of a page.

A table is only reported when its lines really close at least two rows and two columns. A page
border, a lone box or a chart grid is not a table.
"""

import itertools
from bisect import bisect_left, bisect_right
from dataclasses import dataclass, field, replace

from app.extractors.pdf_graphics import Box, BoxIndex, bounds, inside
from app.schemas.layout import LineElement

SNAP = 2.5
"""Lines closer together than this are one border (double lines, a fill edge next to a line)."""
REACH = 2.5
MARGIN = 7.0
"""Most space that programs leave between the border of a cell and what is inside."""
MAX_PAIRS = 2_000_000
MAX_GRID = 20_000

Region = tuple[int, int, int, int]
"""Part of a grid: row, column, end row, end column."""


@dataclass(slots=True)
class Segment:
    at: float
    """x of a vertical segment, y of a horizontal one."""
    low: float
    high: float


@dataclass(slots=True)
class GridCell:
    row: int
    column: int
    row_span: int
    column_span: int
    box: Box


@dataclass
class Grid:
    box: Box
    row_count: int
    column_count: int
    cells: list[GridCell] = field(default_factory=list)
    open_cells: list[GridCell] = field(default_factory=list)
    """Cells that lack their border at the left or right edge of the table."""


def find_grids(rulings: list[LineElement], fills: list[Box], area: Box) -> list[Grid]:
    """All closed grids on the page, top to bottom."""
    flat, tall = _line_segments(rulings)
    cells = _cell_fills(fills, _components(_snap(flat), _snap(tall)), area)
    for box in cells + _uncoloured_rows(cells, _snap(tall)):
        flat += [Segment(box.y0, box.x0, box.x1), Segment(box.y1, box.x0, box.x1)]
        tall += [Segment(box.x0, box.y0, box.y1), Segment(box.x1, box.y0, box.y1)]
    grids = [_grid(h, v) for h, v in _components(_snap(flat), _snap(tall))]
    return sorted((grid for grid in grids if grid), key=lambda grid: (grid.box.y0, grid.box.x0))


def _line_segments(rulings: list[LineElement]) -> tuple[list[Segment], list[Segment]]:
    flat: list[Segment] = []
    tall: list[Segment] = []
    for line in rulings:
        dx, dy = abs(line.x1 - line.x2), abs(line.y1 - line.y2)
        if dy < 0.5 and dx >= 3:
            flat.append(Segment((line.y1 + line.y2) / 2, min(line.x1, line.x2), max(line.x1, line.x2)))
        elif dx < 0.5 and dy >= 3:
            tall.append(Segment((line.x1 + line.x2) / 2, min(line.y1, line.y2), max(line.y1, line.y2)))
    return flat, tall


def _cell_fills(
    fills: list[Box], components: list[tuple[list[Segment], list[Segment]]], area: Box
) -> list[Box]:
    """Coloured rectangles that can be table cells.

    A coloured box that merely touches a ruled table, such as an address panel above it, does not
    line up with the columns and must not add any. Neither must the shading of a paragraph, which
    ends just before the borders of its cell.
    """
    frames = []
    for flat, tall in components:
        frame = Box(
            min(s.low for s in flat),
            min(s.low for s in tall),
            max(s.high for s in flat),
            max(s.high for s in tall),
        )
        xs = sorted([frame.x0, frame.x1, *(s.at for s in tall)])
        frames.append((frame.grow(REACH), xs, sorted(s.at for s in flat)))

    def near(positions: list[float], edge: float, reach: float) -> int:
        return bisect_right(positions, edge + reach) - bisect_left(positions, edge - reach)

    def fits(box: Box, xs: list[float], ys: list[float]) -> bool:
        on_columns = near(xs, box.x0, SNAP) and near(xs, box.x1, SNAP)
        return bool(on_columns) and all(
            near(ys, edge, MARGIN) == near(ys, edge, SNAP) for edge in (box.y0, box.y1)
        )

    return [
        box
        for box in fills
        if box.width >= 8
        and box.height >= 6
        and box.area <= 0.4 * area.area
        and all(fits(box, xs, ys) for reach, xs, ys in frames if not reach.meet(box).empty)
    ]


def _uncoloured_rows(cells: list[Box], tall: list[Segment]) -> list[Box]:
    """Cells between the coloured rows of a striped table, which have no edges of their own."""
    columns: dict[tuple[int, int], list[Box]] = {}
    for box in sorted(cells, key=lambda b: b.y0):
        columns.setdefault((round(box.x0), round(box.x1)), []).append(box)
    rows: dict[tuple[int, int], list[Box]] = {}
    for column in columns.values():
        for above, below in itertools.pairwise(column):
            height = max(above.height, below.height)
            if 0.5 * height < below.y0 - above.y1 < 2.2 * height:
                gap = Box(above.x0, above.y1, above.x1, below.y0)
                rows.setdefault((round(gap.y0), round(gap.y1)), []).append(gap)
    return [gap for row in rows.values() if len(row) >= 2 and not _has_lines(row, tall) for gap in row]


def _has_lines(row: list[Box], tall: list[Segment]) -> bool:
    """Whether a row stands in a table with lines between its columns, so that its lines say all."""
    top, bottom = row[0].y0, row[0].y1
    half = (bottom - top) / 2

    def is_drawn(x: float, low: float, high: float, share: float) -> bool:
        near = (min(s.high, high) - max(s.low, low) for s in tall if abs(s.at - x) <= SNAP)
        return sum(max(length, 0) for length in near) >= share * (high - low)

    left, right = min(gap.x0 for gap in row), max(gap.x1 for gap in row)
    # Cells joined over several columns have no lines here, but the rows above and below have.
    return all(is_drawn(x, top, bottom, 0.7) for x in (left, right)) and any(
        is_drawn(gap.x0, top - half, bottom + half, 0.4) for gap in row if gap.x0 > left + SNAP
    )


def add_uncoloured_last_row(grid: Grid, texts: list[Box], rulings: list[LineElement]) -> Grid | None:
    """Complete a striped table whose last row has no colour; None when still more rows seem to follow."""
    if any(
        inside(bounds(((line.x1, line.y1), (line.x2, line.y2))), grid.box.grow(REACH)) for line in rulings
    ):
        return grid
    height = grid.box.height / grid.row_count
    edges = sorted({(cell.column, cell.box.x0, cell.box.x1) for cell in grid.cells if cell.column_span == 1})

    def row_below(top: float) -> list[GridCell]:
        row = [GridCell(grid.row_count, c, 1, 1, Box(x0, top, x1, top + height)) for c, x0, x1 in edges]
        return row if sum(any(inside(text, cell.box) for text in texts) for cell in row) >= 2 else []

    row = row_below(grid.box.y1)
    if not row:
        return grid
    if row_below(grid.box.y1 + height):
        return None
    box = grid.box._replace(y1=grid.box.y1 + height)
    return Grid(box, grid.row_count + 1, grid.column_count, grid.cells + row)


def add_open_cells(grid: Grid, texts: list[Box]) -> Grid:
    """Add the cells without a side border that hold an upright text.

    Excel leaves out the border that a long text crosses. Such a text belongs to the cell in which it
    begins, so this cell then reaches as far as the text.
    """
    left, top, right, bottom = grid.box
    cells = grid.cells + grid.open_cells
    index = BoxIndex(cell.box for cell in cells)
    found = {number: cell.box for number, cell in enumerate(grid.cells)}
    for text in texts:
        if not top < (text.y0 + text.y1) / 2 < bottom:
            continue
        begin, to_the_left = text, text.x0 < left < text.x1
        if text.x0 < right < text.x1:
            begin = text._replace(x1=text.x0)
        elif to_the_left:
            begin = text._replace(x0=text.x1)
        for number in index.holding_middle(begin)[:1].tolist():
            box = found.get(number, cells[number].box)
            if to_the_left and box.x1 - text.x1 > MARGIN:
                continue  # It is not aligned to the right, so it comes from outside.
            if begin is not text:
                box = box._replace(x0=min(box.x0, text.x0), x1=max(box.x1, text.x1))
            found[number] = box
    complete = [replace(cells[number], box=box) for number, box in found.items()]
    return replace(grid, cells=sorted(complete, key=lambda cell: (cell.row, cell.column)))


def _snap(segments: list[Segment]) -> list[Segment]:
    """Give nearly equal positions one value and join segments that touch."""
    result: list[Segment] = []
    group: list[Segment] = []

    def close() -> None:
        if not group:
            return
        at = sum(s.at * (s.high - s.low) for s in group) / sum(s.high - s.low for s in group)
        merged: list[Segment] = []
        for segment in sorted(group, key=lambda s: s.low):
            if merged and segment.low <= merged[-1].high + REACH:
                merged[-1].high = max(merged[-1].high, segment.high)
            else:
                merged.append(Segment(at, segment.low, segment.high))
        result.extend(merged)

    for part in _neighbours(segments):
        for segment in part:
            if group and segment.at - group[0].at > SNAP:
                close()
                group = []
            group.append(segment)
        close()
        group = []
    return result


def _neighbours(segments: list[Segment]) -> list[list[Segment]]:
    """Split segments with a chain of close positions where nothing reaches along a wide stretch.

    The columns of a table further down must not pull apart the double borders of this one.
    """
    chains: list[list[Segment]] = []
    for segment in sorted(segments, key=lambda s: s.at):
        if not chains or segment.at - chains[-1][-1].at > SNAP:
            chains.append([])
        chains[-1].append(segment)
    parts: list[list[Segment]] = []
    for chain in chains:
        reached = float("-inf")
        first = len(parts)
        for segment in sorted(chain, key=lambda s: s.low):
            if segment.low > reached + 2 * MARGIN or len(parts) == first:
                parts.append([])
            parts[-1].append(segment)
            reached = max(reached, segment.high)
    return [sorted(part, key=lambda s: s.at) for part in parts]


def _components(flat: list[Segment], tall: list[Segment]) -> list[tuple[list[Segment], list[Segment]]]:
    """Sets of lines that are connected by crossings."""
    if len(flat) * len(tall) > MAX_PAIRS:
        return []
    parent = list(range(len(flat) + len(tall)))

    def root(node: int) -> int:
        while parent[node] != node:
            parent[node] = parent[parent[node]]
            node = parent[node]
        return node

    for i, h in enumerate(flat):
        for j, v in enumerate(tall, len(flat)):
            if (
                h.low - REACH <= v.at <= h.high + REACH
                and v.low - REACH <= h.at <= v.high + REACH
                and root(i) != root(j)
            ):
                parent[root(i)] = root(j)
    groups: dict[int, tuple[list[Segment], list[Segment]]] = {}
    for i, h in enumerate(flat):
        groups.setdefault(root(i), ([], []))[0].append(h)
    for j, v in enumerate(tall, len(flat)):
        groups.setdefault(root(j), ([], []))[1].append(v)
    return [group for group in groups.values() if len(group[0]) >= 2 and group[1]]


def _close_sides(lines: list[Segment], crossing: list[Segment]) -> None:
    """Add the outer borders that many tables leave out.

    When at least three lines all end at the same place, the reader sees an edge there.
    """
    if len(lines) < 3:
        return
    first, last = min(s.at for s in lines), max(s.at for s in lines)
    for end in (min(s.low for s in lines), max(s.high for s in lines)):
        reaching = sum(abs(s.low - end) <= REACH or abs(s.high - end) <= REACH for s in lines)
        if reaching >= 0.8 * len(lines) and not any(abs(c.at - end) <= 2 * SNAP for c in crossing):
            crossing.append(Segment(end, first, last))


def _positions(segments: list[Segment]) -> list[float]:
    values: list[float] = []
    for at in sorted(s.at for s in segments):
        if not values or at - values[-1] > SNAP:
            values.append(at)
    return values


def _borders(segments: list[Segment], positions: list[float], across: list[float]) -> list[list[bool]]:
    """``result[p][k]``: is there a line at position p along the stretch between across[k] and across[k+1]."""
    result = [[False] * (len(across) - 1) for _ in positions]
    for index, position in enumerate(positions):
        near = [s for s in segments if abs(s.at - position) <= SNAP]
        for k in range(len(across) - 1):
            low, high = across[k], across[k + 1]
            covered = sum(max(min(s.high, high) - max(s.low, low), 0) for s in near)
            result[index][k] = covered >= 0.7 * (high - low)
    return result


def _grid(flat: list[Segment], tall: list[Segment]) -> Grid | None:
    flat, tall = list(flat), list(tall)
    _close_sides(flat, tall)
    _close_sides(tall, flat)
    xs, ys = _positions(tall), _positions(flat)
    columns, rows = len(xs) - 1, len(ys) - 1
    if rows < 2 or columns < 2 or rows * columns > MAX_GRID:
        return None
    vertical = _borders(tall, xs, ys)
    horizontal = _borders(flat, ys, xs)
    regions, open_regions, broken = _regions(rows, columns, vertical, horizontal)
    if len(regions) < 3 or broken > 0.2 * len(regions):
        return None
    return _number(regions, open_regions, xs, ys)


def _regions(
    rows: int, columns: int, vertical: list[list[bool]], horizontal: list[list[bool]]
) -> tuple[list[Region], list[Region], int]:
    """Closed rectangles, those that only lack a side border, and how many closed areas have another shape.

    Squares without a line between them belong together (merged cells). Areas that are open to the
    outside, such as the empty corner beside a totals box, are not cells.
    """
    seen = [[False] * columns for _ in range(rows)]
    regions: list[Region] = []
    open_regions: list[Region] = []
    broken = 0
    for row in range(rows):
        for column in range(columns):
            if seen[row][column]:
                continue
            seen[row][column] = True
            stack, members, outside = [(row, column)], [], set[tuple[int, int]]()
            while stack:
                r, c = stack.pop()
                members.append((r, c))
                for nr, nc, wall in (
                    (r, c - 1, vertical[c][r]),
                    (r, c + 1, vertical[c + 1][r]),
                    (r - 1, c, horizontal[r][c]),
                    (r + 1, c, horizontal[r + 1][c]),
                ):
                    if wall:
                        continue
                    if not (0 <= nr < rows and 0 <= nc < columns):
                        outside.add((nr - r, nc - c))
                    elif not seen[nr][nc]:
                        seen[nr][nc] = True
                        stack.append((nr, nc))
            if outside and outside not in ({(0, -1)}, {(0, 1)}):
                continue  # Open above, below or on several sides.
            r0, r1 = min(r for r, _ in members), max(r for r, _ in members) + 1
            c0, c1 = min(c for _, c in members), max(c for _, c in members) + 1
            is_rectangle = (r1 - r0) * (c1 - c0) == len(members)
            if is_rectangle:
                (open_regions if outside else regions).append((r0, c0, r1, c1))
            elif not outside:
                broken += 1
    return regions, open_regions, broken


def _number(
    regions: list[Region], open_regions: list[Region], xs: list[float], ys: list[float]
) -> Grid | None:
    """Number rows and columns by the borders that cells really use."""
    row_edges = sorted({edge for r0, _, r1, _ in regions for edge in (r0, r1)})
    column_edges = sorted({edge for _, c0, _, c1 in regions for edge in (c0, c1)})
    row_index = {edge: index for index, edge in enumerate(row_edges)}
    column_index = {edge: index for index, edge in enumerate(column_edges)}
    rows, columns = len(row_edges) - 1, len(column_edges) - 1
    if rows < 2 or columns < 2:
        return None

    def to_cell(region: Region) -> GridCell:
        r0, c0, r1, c1 = region
        return GridCell(
            row_index[r0],
            column_index[c0],
            row_index[r1] - row_index[r0],
            column_index[c1] - column_index[c0],
            Box(xs[c0], ys[r0], xs[c1], ys[r1]),
        )

    cells = sorted(map(to_cell, regions), key=lambda cell: (cell.row, cell.column))
    open_cells = [
        to_cell((r0, c0, r1, c1))
        for r0, c0, r1, c1 in open_regions
        if {r0, r1} <= row_index.keys() and {c0, c1} <= column_index.keys()
    ]
    box = Box(xs[column_edges[0]], ys[row_edges[0]], xs[column_edges[-1]], ys[row_edges[-1]])
    return Grid(box, rows, columns, cells, open_cells)
