"""Excel's built-in table styles ("Format as Table"), which files name but never describe.

The definitions were compared cell by cell with what Excel displays for all 60 styles.
"""

import re
from collections.abc import Iterator
from dataclasses import dataclass

from app.extractors.spreadsheet.colors import tinted
from app.extractors.spreadsheet.model import Edge, Range, Sheet
from app.extractors.spreadsheet.xlsx_styles import STYLE_FIELDS, Overlay, StyleSheet

Regions = dict[str, tuple[Overlay, int]]
"""Table region name to its formatting and, for stripes, how many rows or columns one stripe has."""

_BUILTIN = re.compile(r"TableStyle(Light|Medium|Dark)(\d+)$")
_BLACK = "#000000"
_MAX_CELLS = 400_000
_OUTLINE = ("left", "right", "top", "bottom")
_ALL_LINES = (*_OUTLINE, "inner_vertical", "inner_horizontal")


@dataclass(frozen=True, slots=True)
class TableInfo:
    area: Range
    header_rows: int
    totals_rows: int
    style: str
    first_column: bool
    last_column: bool
    row_stripes: bool
    column_stripes: bool


def apply_table_style(sheet: Sheet, table: TableInfo, styles: StyleSheet) -> None:
    """Lay the style of a table under the formatting that its cells carry themselves."""
    area = table.area
    if table.header_rows:
        sheet.headers |= {(area.top, column) for column in range(area.left, area.right + 1)}
    regions = styles.table_styles.get(table.style) or _builtin_regions(table.style, styles.palette.theme)
    if not regions or (area.bottom - area.top + 1) * (area.right - area.left + 1) > _MAX_CELLS:
        return
    for row, column in area.cells():
        style = sheet.style_at(row, column) or styles.default
        changes: Overlay = {}
        for region, overlay in _regions_of(table, regions, row, column):
            changes |= _inside(overlay, region, row, column)
        changes = {
            name: value
            for name, value in changes.items()
            if getattr(style, name) == getattr(styles.default, name) and not (name == "fill" and style.fill)
        }
        if changes:
            sheet.restyle(row, column, changes)


def _regions_of(table: TableInfo, regions: Regions, row: int, column: int) -> Iterator[tuple[Range, Overlay]]:
    """The regions that cover a cell, from the weakest to the strongest."""
    area = table.area
    first_body, last_body = area.top + table.header_rows, area.bottom - table.totals_rows

    def overlay(name: str) -> Overlay:
        return regions.get(name, ({}, 1))[0]

    def stripe(position: int, start: int, first: str, second: str) -> tuple[str, int, int]:
        sizes = regions.get(first, ({}, 1))[1], regions.get(second, ({}, 1))[1]
        offset = (position - start) % sum(sizes)
        begin = position - offset
        if offset < sizes[0]:
            return first, begin, begin + sizes[0] - 1
        return second, begin + sizes[0], begin + sum(sizes) - 1

    yield area, overlay("wholeTable")
    in_body = first_body <= row <= last_body
    if table.column_stripes and in_body:
        name, begin, end = stripe(column, area.left, "firstColumnStripe", "secondColumnStripe")
        yield Range(first_body, begin, last_body, min(end, area.right)), overlay(name)
    if table.row_stripes and in_body:
        name, begin, end = stripe(row, first_body, "firstRowStripe", "secondRowStripe")
        yield Range(begin, area.left, min(end, last_body), area.right), overlay(name)
    if table.last_column and column == area.right:
        yield Range(area.top, column, area.bottom, column), overlay("lastColumn")
    if table.first_column and column == area.left:
        yield Range(area.top, column, area.bottom, column), overlay("firstColumn")
    if row < first_body:
        yield Range(area.top, area.left, first_body - 1, area.right), overlay("headerRow")
    if row > last_body:
        yield Range(last_body + 1, area.left, area.bottom, area.right), overlay("totalRow")


def _inside(overlay: Overlay, region: Range, row: int, column: int) -> Overlay:
    """Formatting of one cell of a region: outline borders at its edges, inner borders elsewhere."""
    changes = {k: v for k, v in overlay.items() if k in STYLE_FIELDS and k not in _OUTLINE}
    at_edge = {
        "left": column == region.left, "right": column == region.right,
        "top": row == region.top, "bottom": row == region.bottom,
    }  # fmt: skip
    for side, outer in at_edge.items():
        inner = "inner_vertical" if side in ("left", "right") else "inner_horizontal"
        if edge := overlay.get(side if outer else inner):
            changes[side] = edge
    return changes


def _lines(style: str, color: str, *names: str) -> Overlay:
    return dict.fromkeys(names, Edge(style, color))


def _builtin_regions(name: str, theme: tuple[str, ...]) -> Regions:
    match = _BUILTIN.match(name)
    if not match:
        return {}
    family, number = match[1], int(match[2])
    light, dark = theme[0], theme[1]
    group, variant = divmod(number - 1, 7)
    accent = theme[3 + variant] if variant else dark
    bold: Overlay = {"bold": True}
    white: Overlay = {"bold": True, "color": light}

    def shade(tint: float, plain: float) -> str:
        """A tint of the accent, or the grey the accent-less variant uses instead."""
        return tinted(accent, tint) if variant else tinted(light, plain)

    def build(whole: Overlay, header: Overlay, totals: Overlay, first: Overlay, stripe: Overlay) -> Regions:
        return {
            "wholeTable": (whole, 1), "headerRow": (header, 1), "totalRow": (totals, 1),
            "firstColumn": (first, 1), "lastColumn": (first, 1),
            "firstRowStripe": (stripe, 1), "firstColumnStripe": (stripe, 1),
        }  # fmt: skip

    match family, group:
        case "Light", 0:
            text = {"color": tinted(accent, -0.25)} if variant else {}
            whole = text | _lines("thin", accent, "top", "bottom")
            return build(
                whole,
                bold | _lines("thin", accent, "bottom"),
                bold | _lines("thin", accent, "top"),
                bold,
                {"fill": shade(0.8, -0.15)},
            )
        case "Light", 1:
            regions = build(
                _lines("thin", accent, *_OUTLINE),
                white | {"fill": accent},
                bold | _lines("double", accent, "top"),
                bold,
                _lines("thin", accent, "top", "bottom"),
            )
            regions["firstColumnStripe"] = (_lines("thin", accent, "left", "right"), 1)
            return regions
        case "Light", 2:
            return build(
                _lines("thin", accent, *_ALL_LINES),
                bold | _lines("medium", accent, "bottom"),
                bold | _lines("double", accent, "top"),
                bold,
                {"fill": shade(0.8, -0.15)},
            )
        case "Medium", 0:
            border = tinted(accent, 0.4) if variant else dark
            return build(
                _lines("thin", border, *_OUTLINE, "inner_horizontal"),
                white | {"fill": accent},
                bold | _lines("double", accent, "top"),
                bold,
                {"fill": shade(0.8, -0.15)},
            )
        case "Medium", 1:
            filled = white | {"fill": accent}
            return build(
                {"fill": shade(0.8, -0.15)} | _lines("thin", light, "inner_vertical", "inner_horizontal"),
                filled | _lines("thick", light, "bottom"),
                filled | _lines("thick", light, "top"),
                filled,
                {"fill": shade(0.6, -0.35)},
            )
        case "Medium", 2:
            inner = () if variant else ("left", "right", "inner_vertical", "inner_horizontal")
            filled = white | {"fill": accent}
            return build(
                _lines("thin", dark, *inner) | _lines("medium", dark, "top", "bottom"),
                filled | _lines("medium", dark, "bottom"),
                _lines("double", dark, "top"),
                filled,
                {"fill": tinted(light, -0.15)},
            )
        case "Medium", 3:
            border = tinted(accent, 0.4) if variant else dark
            return build(
                {"fill": shade(0.8, -0.15)} | _lines("thin", border, *_ALL_LINES),
                bold,
                bold | _lines("medium", accent, "top"),
                bold,
                {"fill": shade(0.6, -0.35)},
            )
        case "Dark", 0:
            base = accent if variant else tinted(dark, 0.45)
            deep = tinted(accent, -0.25) if variant else tinted(dark, 0.25)
            deepest = tinted(accent, -0.5) if variant else tinted(dark, 0.15)
            column = white | {"fill": deep}
            regions = build(
                {"fill": base, "color": light},
                white | {"fill": dark} | _lines("medium", light, "bottom"),
                white | {"fill": deepest} | _lines("medium", light, "top"),
                column | _lines("medium", light, "right"),
                {"fill": deep},
            )
            regions["lastColumn"] = (column | _lines("medium", light, "left"), 1)
            return regions
        case "Dark", 1 if variant <= 3:
            base = theme[2 + 2 * variant] if variant else dark
            header = theme[3 + 2 * variant] if variant else dark
            fill, stripe = (
                (tinted(base, 0.8), tinted(base, 0.6))
                if variant
                else (tinted(light, -0.15), tinted(light, -0.35))
            )
            return build(
                {"fill": fill},
                {"fill": header, "color": light},
                bold | _lines("double", dark, "top"),
                bold,
                {"fill": stripe},
            )
    return {}
