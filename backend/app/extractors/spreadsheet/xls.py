"""Reader for legacy .xls workbooks (Excel 5 to 2003)."""

import contextlib
import io
import re
import struct
from collections import Counter
from dataclasses import replace
from pathlib import Path
from zipfile import BadZipFile, ZipFile

import xlrd
from openpyxl.styles.colors import COLOR_INDEX
from xlrd.compdoc import CompDocError

from app.extractors.spreadsheet.biff import (
    SheetExtras,
    TrueColor,
    read_pictures,
    read_true_colors,
    scan_sheet,
)
from app.extractors.spreadsheet.colors import INDEXED_COLORS, blend, channels, from_channels, tinted
from app.extractors.spreadsheet.drawingml import missing_warnings
from app.extractors.spreadsheet.errors import damaged, password_protected, too_many_pages
from app.extractors.spreadsheet.fonts import digit_pixels
from app.extractors.spreadsheet.model import (
    Axis,
    Edge,
    Range,
    Sheet,
    Style,
    Workbook,
    fixed_cell,
    number_cell,
    text_cell,
)
from app.extractors.spreadsheet.numfmt import BUILTIN_FORMATS
from app.extractors.spreadsheet.package import Package
from app.extractors.spreadsheet.xlsx_styles import Palette

_BORDERS = (None, "thin", "medium", "dashed", "dotted", "thick", "double", "hair", "mediumDashed", "dashDot",
            "mediumDashDot", "dashDotDot", "mediumDashDotDot", "slantDashDot")  # fmt: skip
_HORIZONTAL = ("general", "left", "center", "right", "fill", "justify", "centerContinuous", "distributed")
_VERTICAL = ("top", "center", "bottom", "justify", "distributed")
_PATTERN_SHARE = (
    0,
    1,
    0.5,
    0.75,
    0.25,
    0.5,
    0.5,
    0.5,
    0.5,
    0.5,
    0.75,
    0.25,
    0.25,
    0.25,
    0.25,
    0.4,
    0.3,
    0.125,
    0.0625,
)
_WHOLE_NUMBER = re.compile(r"(?<![\w.])(\d+)\.0(?![\w.])")
"""xlrd writes every number in a formula with a decimal point."""
_BORDER_PROPERTIES = {"top": 7, "bottom": 8, "left": 9, "right": 10, "diag": 11}
"""Numbers of the exact border colours in a style extension."""
_SYSTEM_DATES = (14, 22)
"""Excel shows these two as the system does, whatever the file says."""
_AUTOMATIC = 64  # indexes from here on mean the colours of the system
_SAFE_ERRORS = (xlrd.XLRDError, CompDocError, struct.error, IndexError, KeyError, ValueError, TypeError, AssertionError,
                AttributeError, NameError, UnicodeError, OverflowError, NotImplementedError, EOFError)  # fmt: skip
"""xlrd raises all sorts of errors on damaged files."""


def read_xls(path: Path, max_cells: int, max_pages: int) -> Workbook:
    log = io.StringIO()  # xlrd prints its complaints
    try:
        with contextlib.redirect_stdout(log), contextlib.redirect_stderr(log):
            book = xlrd.open_workbook(
                file_contents=path.read_bytes(),  # given a path, xlrd can leave the file locked
                logfile=log,
                formatting_info=True,
                on_demand=True,
                ragged_rows=True,
            )
            return _Reader(book).read(max_cells, max_pages)
    except xlrd.XLRDError as error:
        if "encrypt" in str(error).lower() or "password" in str(error).lower():
            raise password_protected() from error
        raise damaged() from error
    except _SAFE_ERRORS as error:
        raise damaged() from error


class _Reader:
    def __init__(self, book: xlrd.Book) -> None:
        self._book = book
        self._styles: dict[int, Style] = {}
        self._formats = self._read_formats()
        self._true_colors, theme = self._read_true_colors()
        self._theme = _theme_colors(theme)
        self._default = self._style(15 if len(book.xf_list) > 15 else 0)
        self._digit = digit_pixels(self._default.font_name, self._default.font_size)

    def read(self, max_cells: int, max_pages: int) -> Workbook:
        book = self._book
        workbook = Workbook(sheets=[])
        extras = [self._scan(index) for index in range(book.nsheets)]
        pictures = read_pictures(book)
        # A library that cannot calculate stores no results at all; a workbook from Excel stores most.
        formulas = sum(extra.formulas for extra in extras)
        uncached = formulas > 0 and all(extra.formulas == len(extra.blank_results) for extra in extras)
        for index, name in enumerate(book.sheet_names()):
            try:
                source = book.sheet_by_index(index)
                if source.visibility:
                    workbook.hidden_sheets.append(name)
                    continue
                sheet = self._read_sheet(source, extras[index], uncached)
            except _SAFE_ERRORS:
                workbook.warnings.append(f"Sheet '{name}' is damaged and could not be read.")
                continue
            finally:
                book.unload_sheet(index)
            try:
                sheet.drawings = extras[index].drawings(pictures, self._shape_font, self._color)
            except _SAFE_ERRORS:
                sheet.warnings.append("Some pictures or shapes of this sheet are damaged.")
            sheet.warnings += missing_warnings(extras[index].missing)
            max_cells -= len(sheet.cells)
            if max_cells < 0:
                raise too_many_pages(max_pages)
            workbook.sheets.append(sheet)
        if not workbook.sheets and workbook.warnings:
            raise damaged()
        return workbook

    def _scan(self, index: int) -> SheetExtras:
        try:
            return scan_sheet(self._book, index)
        except _SAFE_ERRORS:
            return SheetExtras()

    def _read_sheet(self, source: xlrd.sheet.Sheet, extra: SheetExtras, uncached: bool) -> Sheet:
        rows, columns = self._axes(source)
        sheet = Sheet(
            source.name,
            rows,
            columns,
            gridlines=bool(source.show_grid_lines),
            right_to_left=bool(source.columns_from_right_to_left),
            fit_rows=True,
            date1904=self._book.datemode == 1,
        )
        for row, info in source.rowinfo_map.items():
            if info.has_default_xf_index and (style := self._style(info.xf_index)).matters_when_empty:
                sheet.row_styles[row + 1] = style
        for column, info in source.colinfo_map.items():
            if (style := self._style(info.xf_index)).matters_when_empty:
                sheet.column_styles[column + 1] = style
        for top, bottom, left, right in source.merged_cells:
            sheet.merges.append(Range(top + 1, left + 1, bottom, right))
        hidden = {
            (row, column)
            for area in sheet.merges
            for row in range(area.top, min(area.bottom, source.nrows) + 1)
            for column in range(area.left, area.right + 1)
            if (row, column) != (area.top, area.left)
        }
        for row in range(source.nrows):
            for column, (kind, value, xf) in enumerate(
                zip(source.row_types(row), source.row_values(row), source._cell_xf_indexes[row], strict=False)
            ):
                self._add_cell(sheet, source, row, column, kind, value, xf, (row + 1, column + 1) in hidden)
        if uncached:
            self._show_formulas(sheet, extra)
        if extra.conditional_formats:
            sheet.warnings.append("This sheet has conditional formatting, which is not shown for .xls files.")
        return sheet

    def _add_cell(self, sheet: Sheet, source, row: int, column: int, kind: int, value, xf: int, hidden: bool):
        if kind == xlrd.XL_CELL_EMPTY:
            return
        key, style = (row + 1, column + 1), self._style(xf)
        cell = None
        if not hidden and kind == xlrd.XL_CELL_TEXT:
            if runs := source.rich_text_runlist_map.get((row, column)):
                style = self._dominant_style(style, value, runs)
            cell = text_cell(value.replace("\r\n", "\n").replace("\r", "\n"), style)
        elif not hidden and kind in (xlrd.XL_CELL_NUMBER, xlrd.XL_CELL_DATE):
            if value or source.show_zero_values:
                cell = number_cell(float(value), style, date1904=sheet.date1904)
        elif not hidden and kind == xlrd.XL_CELL_BOOLEAN:
            cell = fixed_cell("boolean", bool(value), style)
        elif not hidden and kind == xlrd.XL_CELL_ERROR:
            cell = fixed_cell("error", xlrd.error_text_from_code.get(value, "#ERROR!"), style)
        if cell:
            sheet.cells[key] = cell
            return
        if not hidden and kind != xlrd.XL_CELL_BLANK:
            sheet.silent.add(key)
        if style.matters_when_empty or key[0] in sheet.row_styles or key[1] in sheet.column_styles:
            sheet.blanks[key] = style

    def _show_formulas(self, sheet: Sheet, extra: SheetExtras) -> None:
        shown = 0
        for row, column, xf, code in extra.blank_results:
            try:
                text = xlrd.formula.decompile_formula(
                    self._book, code, len(code), xlrd.formula.FMLA_TYPE_CELL, browx=row, bcolx=column
                )
            except _SAFE_ERRORS:
                text = None
            style = replace(self._style(xf), number_format="General", shrink=True)
            sheet.cells[row + 1, column + 1] = text_cell(f"={_WHOLE_NUMBER.sub(r'\1', text or '?')}", style)
            shown += 1
        if shown:
            sheet.warnings.append(
                f"{shown} formula cell(s) have no stored result, so the formula is shown. "
                "Open and save the file in Excel to store the results."
            )

    def _axes(self, source: xlrd.sheet.Sheet) -> tuple[Axis, Axis]:
        rows = Axis((source.default_row_height or 255) / 20, default_hidden=bool(source.default_row_hidden))
        for row, info in source.rowinfo_map.items():
            if info.hidden:
                rows.hidden.add(row + 1)
            elif info.height and (not info.has_default_height or info.height_mismatch):
                rows.sizes[row + 1] = min(409.5, info.height / 20)
        digit = self._digit

        def points(width: float) -> float:
            """Width in 1/256 of a character, as points."""
            return int((width + int(128 / digit)) / 256 * digit) * 0.75

        if source.standardwidth:
            default = points(source.standardwidth)
        else:
            default = -(-((source.defcolwidth or 8) * digit + 5) // 8) * 8 * 0.75
        columns = Axis(default)
        for column, info in source.colinfo_map.items():
            if info.hidden or info.width == 0:
                columns.hidden.add(column + 1)
            else:
                columns.sizes[column + 1] = points(info.width)
        return rows, columns

    # --- styles ----------------------------------------------------------------------------------

    def _read_true_colors(self) -> tuple[dict[int, dict[int, list[TrueColor]]], bytes]:
        try:
            return read_true_colors(self._book)
        except _SAFE_ERRORS:
            return {}, b""

    def _exact(self, color: TrueColor) -> str | None:
        """The exact colour, or None when the palette colour is as good."""
        if color.kind == 2:
            return f"#{color.value[:3].hex()}"
        index = int.from_bytes(color.value, "little")
        if color.kind == 3 and index < len(self._theme):
            return tinted(self._theme[index], max(-1.0, min(1.0, color.tint)))
        return None

    def _shape_font(self, index: int) -> Style:
        return Style(**(self._font(index) or self._font(0)))

    def _color(self, index: int) -> str | None:
        """A palette colour; None for the automatic one."""
        if index >= _AUTOMATIC:
            return None
        rgb = self._book.colour_map.get(index)
        if rgb:
            return "#{:02x}{:02x}{:02x}".format(*rgb)
        return INDEXED_COLORS[index] if 0 <= index < len(COLOR_INDEX) else None

    def _font(self, index: int) -> dict[str, object]:
        fonts = self._book.font_list
        if not 0 <= index < len(fonts):
            return {}
        font = fonts[index]
        return {
            "font_name": font.name or "Arial",
            "font_size": max(1.0, font.height / 20),
            "bold": bool(font.bold) or font.weight >= 600,
            "italic": bool(font.italic),
            "underline": bool(font.underline_type or font.underlined),
            "strike": bool(font.struck_out),
            "color": self._color(font.colour_index),
        }

    def _read_formats(self) -> dict[int, str]:
        """Number formats by number. The file tells what "currency" is where it was made."""
        own = {entry.format_key: entry.format_str for entry in self._book.format_list}
        if self._book.biff_version >= 50:
            for date_format in _SYSTEM_DATES:
                own.pop(date_format, None)
        return BUILTIN_FORMATS | own

    def _style(self, index: int) -> Style:
        if index not in self._styles:
            self._styles[index] = self._make_style(index)
        return self._styles[index]

    def _make_style(self, index: int) -> Style:
        book = self._book
        if not 0 <= index < len(book.xf_list):
            return Style(font_name="Arial", font_size=10)
        xf = book.xf_list[index]
        align, border, background = xf.alignment, xf.border, xf.background

        exact = {
            number: [color for item in colors if (color := self._exact(item))]
            for number, colors in self._true_colors.get(index, {}).items()
        }

        def color(number: int, palette_index: int) -> str | None:
            return next(iter(exact.get(number, ())), None) or self._color(palette_index)

        def edge(name: str) -> Edge | None:
            kind = getattr(border, f"{name}_line_style")
            if not 0 < kind < len(_BORDERS):
                return None
            shade = color(_BORDER_PROPERTIES[name], getattr(border, f"{name}_colour_index"))
            return Edge(_BORDERS[kind], shade or "#000000")

        fill = None
        if pattern := background.fill_pattern:
            front = color(4, background.pattern_colour_index) or "#000000"
            back = color(5, background.background_colour_index) or "#ffffff"
            fill = blend(front, back, _PATTERN_SHARE[pattern] if pattern < len(_PATTERN_SHARE) else 0.5)
        if stops := exact.get(6):  # a gradient becomes the colour it averages to
            totals = zip(*map(channels, stops), strict=True)
            fill = from_channels(*(sum(total) / len(stops) for total in totals))
        font = self._font(xf.font_index)
        font["color"] = next(iter(exact.get(13, ())), None) or font.get("color")
        diagonal = edge("diag")
        return Style(
            **font,
            fill=fill,
            left=edge("left"),
            right=edge("right"),
            top=edge("top"),
            bottom=edge("bottom"),
            diagonal_up=diagonal if border.diag_up else None,
            diagonal_down=diagonal if border.diag_down else None,
            horizontal=_HORIZONTAL[align.hor_align] if align.hor_align < len(_HORIZONTAL) else "general",
            vertical=_VERTICAL[align.vert_align] if align.vert_align < len(_VERTICAL) else "bottom",
            indent=align.indent_level,
            wrap=bool(align.text_wrapped),
            shrink=bool(align.shrink_to_fit),
            rotation=align.rotation,
            number_format=self._formats.get(xf.format_key) or "General",
        )

    def _dominant_style(self, style: Style, text: str, runs: list[tuple[int, int]]) -> Style:
        """Style with the font that covers most of a rich text."""
        weights: Counter[int] = Counter({-1: runs[0][0]})
        ends = [start for start, _ in runs[1:]] + [len(text)]
        for (start, font), end in zip(runs, ends, strict=True):
            weights[font] += len(text[start:end].strip())
        font = weights.most_common(1)[0][0]
        return style if font < 0 else replace(style, **self._font(font))


def _theme_colors(data: bytes) -> tuple[str, ...]:
    """Theme colours of a workbook saved by Excel 2007 or later; the theme is a small ZIP file."""
    try:
        with ZipFile(io.BytesIO(data)) as archive:
            return Palette.from_theme(Package(archive).optional_xml("theme/theme/theme1.xml")).theme
    except BadZipFile:
        return Palette().theme
