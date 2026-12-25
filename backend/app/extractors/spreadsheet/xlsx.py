"""Reader for .xlsx, .xlsm, .xltx and .xltm workbooks.

The XML is read directly instead of through openpyxl's object model: one broken validation rule or
drawing must not make a workbook unreadable, date serials must keep their exact value, and sheets
with a million formatted but empty rows must not turn into a million objects.
"""

import re
from collections import Counter
from collections.abc import Callable
from dataclasses import dataclass, field, replace
from pathlib import Path
from typing import NamedTuple
from xml.etree import ElementTree as ET
from xml.parsers import expat
from zipfile import BadZipFile, ZipFile

from openpyxl.formula.translate import Translator
from openpyxl.utils import get_column_letter

from app.extractors.spreadsheet.conditional import apply_rules, read_rules
from app.extractors.spreadsheet.dates import iso_to_serial
from app.extractors.spreadsheet.drawingml import read_drawings
from app.extractors.spreadsheet.errors import damaged, too_many_pages
from app.extractors.spreadsheet.fonts import digit_pixels
from app.extractors.spreadsheet.model import (
    MAX_COLUMN,
    MAX_ROW,
    Axis,
    Cell,
    Range,
    Sheet,
    Style,
    Workbook,
    fixed_cell,
    number_cell,
    text_cell,
)
from app.extractors.spreadsheet.package import (
    MAX_SHEET_BYTES,
    READ_ERRORS,
    Package,
    Relationship,
    is_on,
    local_name,
    new_builder,
    to_float,
    to_int,
)
from app.extractors.spreadsheet.tablestyles import TableInfo, apply_table_style
from app.extractors.spreadsheet.xlsx_styles import Overlay, Palette, StyleSheet, read_font, read_styles

PIXEL = 0.75
"""One spreadsheet pixel in points."""
_ESCAPED = re.compile(r"_x([0-9A-Fa-f]{4})_")
_REFERENCE = re.compile(r"\$?([A-Za-z]{1,3})\$?(\d{1,7})$")
_MAX_BLANKS = 400_000
"""Formatted empty cells remembered per sheet; beyond this they are filler to the end of the sheet."""
_ROW_START = re.compile(rb'<row r="')
_KEPT_ROWS = 200
"""Empty rows kept at both ends of a long stretch, because they may border on content."""
_LIBRARY_CALC_ID = "124519"
"""openpyxl and XlsxWriter write this; XlsxWriter also stores 0 as the result of every formula."""


class SharedText(NamedTuple):
    text: str
    font: Overlay | None = None
    """Dominant font of a rich text, when it differs from the cell's own."""


def read_xlsx(path: Path, max_cells: int, max_pages: int) -> Workbook:
    """Read every visible sheet. Raises too_many_pages as soon as ``max_cells`` is exceeded."""
    try:
        with ZipFile(path) as archive:
            return _Reader(Package(archive), max_cells, max_pages).read()
    except BadZipFile as error:
        raise damaged() from error


class _Reader:
    def __init__(self, package: Package, max_cells: int, max_pages: int) -> None:
        self._package = package
        self._max_cells = max_cells
        self._max_pages = max_pages

    def read(self) -> Workbook:
        package = self._package
        main = next(
            (r.target for r in package.relationships("").values() if r.kind == "officeDocument"),
            "xl/workbook.xml",
        )
        try:
            root = package.xml(main)
        except READ_ERRORS as error:
            raise damaged() from error
        links = package.relationships(main)
        entries = root.findall("sheets/sheet")
        if not entries:
            raise damaged("This file is not a spreadsheet, or its list of sheets is damaged.")

        palette = Palette.from_theme(package.optional_xml(_target(links, "theme")))
        self._styles = read_styles(package.optional_xml(_target(links, "styles")), palette)
        self._strings = self._read_strings(_target(links, "sharedStrings"))
        self._date1904 = is_on(_attribute(root, "workbookPr", "date1904"))
        self._zero_is_unknown = _attribute(root, "calcPr", "calcId") == _LIBRARY_CALC_ID and is_on(
            _attribute(root, "calcPr", "fullCalcOnLoad")
        )

        workbook = Workbook(sheets=[])
        damaged_sheets = []
        for entry in entries:
            name = entry.get("name") or f"Sheet{len(workbook.sheets) + 1}"
            link = links.get(entry.get("id", ""))
            if entry.get("state") in ("hidden", "veryHidden"):
                workbook.hidden_sheets.append(name)
            elif link is None or link.target not in package:
                damaged_sheets.append(name)
            elif link.kind == "chartsheet":
                workbook.warnings.append(f"Sheet '{name}' is a chart, which is not shown.")
            elif link.kind == "worksheet":
                workbook.sheets.append(self._read_sheet(name, link))
        if damaged_sheets:
            if not workbook.sheets:
                raise damaged()
            workbook.warnings.append(f"Damaged sheets that could not be read: {', '.join(damaged_sheets)}.")
        return workbook

    def _read_strings(self, path: str | None) -> list[SharedText]:
        strings: list[SharedText] = []
        if path is None or path not in self._package:
            return strings
        try:
            with self._package.open(path) as source:
                root = None
                for event, element in ET.iterparse(source, events=("start", "end")):
                    if root is None:
                        root = element
                    elif event == "end" and local_name(element.tag) == "si":
                        for part in element.iter():
                            part.tag = local_name(part.tag)
                        strings.append(read_rich_text(element, self._styles.palette))
                        root.clear()
        except READ_ERRORS:
            pass  # cells that point past the damage say so themselves
        return strings

    def _read_sheet(self, name: str, link: Relationship) -> Sheet:
        parser = _SheetParser(self._styles, self._strings, self._date1904, self._zero_is_unknown)
        parser.max_cells = self._max_cells
        sheet = parser.sheet
        sheet.name = name
        try:
            with self._package.open(link.target, MAX_SHEET_BYTES) as source:
                parser.parse(source.read)
        except (*READ_ERRORS, expat.ExpatError):
            sheet.warnings.append("Part of this sheet is damaged; what could be read is shown.")
        if parser.over_limit:
            raise too_many_pages(self._max_pages)
        self._max_cells -= len(sheet.cells)
        parser.finish()

        links = self._package.relationships(link.target)
        for step in (self._add_tables, self._add_conditional_formats, self._add_drawings):
            try:
                step(sheet, parser, links)
            except (*READ_ERRORS, TypeError, IndexError, AttributeError, RecursionError):
                sheet.warnings.append("Some tables, conditional formats or drawings could not be read.")
        return sheet

    def _add_tables(self, sheet: Sheet, parser: "_SheetParser", links: dict[str, Relationship]) -> None:
        for item in parser.others.get("tableParts", []):
            for part in item.findall("tablePart"):
                link = links.get(part.get("id", ""))
                root = self._package.optional_xml(link.target) if link else None
                area = Range.parse(root.get("ref", "")) if root is not None else None
                if root is None or area is None:
                    continue
                info = root.find("tableStyleInfo")
                table = TableInfo(
                    area=area,
                    header_rows=to_int(root.get("headerRowCount"), 1),
                    totals_rows=to_int(root.get("totalsRowCount"), 0),
                    style=info.get("name", "") if info is not None else "",
                    first_column=info is not None and is_on(info.get("showFirstColumn")),
                    last_column=info is not None and is_on(info.get("showLastColumn")),
                    row_stripes=info is not None and is_on(info.get("showRowStripes")),
                    column_stripes=info is not None and is_on(info.get("showColumnStripes")),
                )
                apply_table_style(sheet, table, self._styles)

    def _add_conditional_formats(
        self, sheet: Sheet, parser: "_SheetParser", links: dict[str, Relationship]
    ) -> None:
        rules, skipped = read_rules(
            parser.others.get("conditionalFormatting", []), parser.others.get("extLst", []), self._styles
        )
        skipped += apply_rules(sheet, rules)
        if skipped:
            kinds = ", ".join(f"{kind} ({count})" for kind, count in sorted(skipped.items()))
            sheet.warnings.append(f"Conditional formatting that is not shown: {kinds}.")

    def _add_drawings(self, sheet: Sheet, parser: "_SheetParser", links: dict[str, Relationship]) -> None:
        for item in parser.others.get("drawing", []):
            link = links.get(item.get("id", ""))
            if link and link.target in self._package:
                drawings, warnings = read_drawings(self._package, link.target, self._styles)
                sheet.drawings += drawings
                sheet.warnings += warnings


@dataclass
class _RawCell:
    row: int
    column: int
    style: int
    kind: str
    value: list[str] = field(default_factory=list)
    formula: list[str] = field(default_factory=list)
    formula_attributes: dict[str, str] | None = None
    rich: ET.Element | None = None


class _SheetParser:
    """Streams one worksheet. Cells go straight into the model, everything else into small trees."""

    def __init__(
        self, styles: StyleSheet, strings: list[SharedText], date1904: bool, zero_is_unknown: bool
    ) -> None:
        self.others: dict[str, list[ET.Element]] = {}
        self.max_cells = 0
        self.over_limit = False
        self._styles = styles
        self._strings = strings
        self._date1904 = date1904
        self._zero_is_unknown = zero_is_unknown
        self._digit = digit_pixels(styles.default.font_name, styles.default.font_size)
        self.sheet = Sheet("", Axis(15.0), Axis(self._column_points(None)), date1904=date1904)
        self._paints = [style.matters_when_empty for style in styles.cells]
        self._show_zeros = True
        self._uncached = 0
        self._missing_strings = 0
        self._shared_formulas: dict[str, tuple[str, str]] = {}
        self._rich_cache: dict[tuple[int, int], Style] = {}
        self._row = self._column = 0
        self._cell: _RawCell | None = None
        self._text: list[str] | None = None
        self._builder: ET.TreeBuilder | None = None
        self._depth = 0
        self._names: dict[str, str] = {}
        self._handlers: dict[str, Callable[[ET.Element], None]] = {
            "sheetViews": self._read_views,
            "sheetFormatPr": self._read_defaults,
            "cols": self._read_columns,
            "mergeCells": self._read_merges,
        }

    def parse(self, read: Callable[[int], bytes]) -> None:
        parser = expat.ParserCreate(namespace_separator="}")
        parser.buffer_text = True
        parser.StartElementHandler = self._start
        parser.EndElementHandler = self._end
        parser.CharacterDataHandler = self._data
        while chunk := read(1 << 20):
            parser.Parse(_without_empty_rows(chunk), False)
            if self.over_limit:
                return
        parser.Parse(b"", True)

    def finish(self) -> None:
        """Settle what depends on the whole sheet."""
        sheet = self.sheet
        for area in sheet.merges:  # only the first cell of a merged range is shown
            if (area.bottom - area.top + 1) * (area.right - area.left + 1) > len(sheet.cells):
                covered = [key for key in sheet.cells if area.contains(*key)]
            else:
                covered = [key for key in area.cells() if key in sheet.cells]
            for key in covered:
                if key != (area.top, area.left):
                    style = sheet.cells.pop(key).style
                    if style.matters_when_empty:
                        sheet.blanks[key] = style
        if self._uncached:
            sheet.warnings.append(
                f"{self._uncached} formula cell(s) have no stored result, so the formula is shown. "
                "Open and save the file in Excel to store the results."
            )
        if self._missing_strings:
            sheet.warnings.append(f"The text of {self._missing_strings} cell(s) is damaged in the file.")

    # --- XML events ------------------------------------------------------------------------------

    def _start(self, tag: str, attributes: dict[str, str]) -> None:
        if self._builder is not None:
            self._depth += 1
            self._builder.start(tag, attributes)
            return
        name = self._names.get(tag) or self._names.setdefault(tag, local_name(tag))
        if self._cell is not None:
            if name == "v":
                self._text = self._cell.value
            elif name == "f":
                self._cell.formula_attributes = attributes
                self._text = self._cell.formula
            elif name == "is":
                self._capture(tag, attributes)
        elif name == "c":
            self._start_cell(attributes)
        elif name == "row":
            self._start_row(attributes)
        elif name not in ("worksheet", "sheetData"):
            self._capture(tag, attributes)

    def _end(self, tag: str) -> None:
        if self._builder is not None:
            self._builder.end(tag)
            self._depth -= 1
            if not self._depth:
                element = self._builder.close()
                self._builder = None
                self._captured(element)
        elif self._text is not None:
            self._text = None
        elif self._cell is not None:
            cell, self._cell = self._cell, None
            self._finish_cell(cell)

    def _data(self, text: str) -> None:
        if self._builder is not None:
            self._builder.data(text)
        elif self._text is not None:
            self._text.append(text)

    def _capture(self, tag: str, attributes: dict[str, str]) -> None:
        self._builder = new_builder()
        self._depth = 1
        self._builder.start(tag, attributes)

    def _captured(self, element: ET.Element) -> None:
        if self._cell is not None:
            self._cell.rich = element
        elif handler := self._handlers.get(element.tag):
            handler(element)
        else:
            self.others.setdefault(element.tag, []).append(element)

    # --- rows and cells --------------------------------------------------------------------------

    def _start_row(self, attributes: dict[str, str]) -> None:
        row = to_int(attributes.get("r"), self._row + 1)
        self._row, self._column = row, 0
        if not 1 <= row <= MAX_ROW:
            return
        rows = self.sheet.rows
        if is_on(attributes.get("hidden")):
            rows.hidden.add(row)
        height = attributes.get("ht")
        if height is not None and (points := to_float(height, -1)) >= 0:
            rows.sizes[row] = min(points, 409.5)
            if points == 0:
                rows.hidden.add(row)
        elif rows.default_hidden:
            rows.sizes[row] = rows.default
        if is_on(attributes.get("customFormat")):
            style = self._styles.cell(to_int(attributes.get("s")))
            if style.matters_when_empty:
                self.sheet.row_styles[row] = style

    def _start_cell(self, attributes: dict[str, str]) -> None:
        row, column = self._row, self._column + 1
        if match := _REFERENCE.match(attributes.get("r", "")):
            row, column = int(match[2]), column_number(match[1])
        self._column = column
        self._cell = _RawCell(row, column, to_int(attributes.get("s")), attributes.get("t", "n"))

    def _finish_cell(self, raw: _RawCell) -> None:
        row, column = raw.row, raw.column
        if not (1 <= row <= MAX_ROW and 1 <= column <= MAX_COLUMN):
            return
        sheet = self.sheet
        value = "".join(raw.value)
        if not value and raw.formula_attributes is None and raw.rich is None:
            self._add_blank(row, column, raw.style)
            return
        style = self._styles.cell(raw.style)
        if self._is_uncached(raw, value):
            self._uncached += 1
            formula = self._formula_text(raw)
            cell = text_cell(formula, replace(style, number_format="General", shrink=True))
        else:
            cell = self._make_cell(raw, value, style)
        if cell is None:
            sheet.silent.add((row, column))
            self._add_blank(row, column, raw.style)
            return
        sheet.cells[row, column] = cell
        self.over_limit = len(sheet.cells) > self.max_cells

    def _add_blank(self, row: int, column: int, style_index: int) -> None:
        paints = 0 <= style_index < len(self._paints) and self._paints[style_index]
        over_painted = row in self.sheet.row_styles or column in self.sheet.column_styles
        if (paints or over_painted) and len(self.sheet.blanks) < _MAX_BLANKS:
            self.sheet.blanks[row, column] = self._styles.cell(style_index)

    def _is_uncached(self, raw: _RawCell, value: str) -> bool:
        if raw.formula_attributes is None or not ("".join(raw.formula) or raw.formula_attributes.get("si")):
            return False
        if not value:
            return raw.kind != "str" and raw.rich is None
        return self._zero_is_unknown and value == "0" and raw.kind == "n"

    def _formula_text(self, raw: _RawCell) -> str:
        """The formula as Excel would show it; cells that share one get their own references."""
        text = "=" + "".join(raw.formula)
        shared = (raw.formula_attributes or {}).get("si")
        here = f"{get_column_letter(raw.column)}{raw.row}"
        if shared is None:
            return text
        if text != "=":
            self._shared_formulas[shared] = (text, here)
            return text
        origin = self._shared_formulas.get(shared)
        if origin is None:
            return "=?"
        try:
            return Translator(origin[0], origin=origin[1]).translate_formula(here)
        except (ValueError, TypeError, IndexError):
            return origin[0]

    def _make_cell(self, raw: _RawCell, value: str, style: Style) -> Cell | None:
        if raw.formula_attributes is not None and raw.formula and "si" in raw.formula_attributes:
            self._formula_text(raw)  # remembers the master of a shared formula
        match raw.kind:
            case "s":
                index = to_int(value, -1)
                if not 0 <= index < len(self._strings):
                    self._missing_strings += 1
                    return None
                shared = self._strings[index]
                return text_cell(shared.text, self._with_font(raw.style, index, style, shared.font))
            case "inlineStr":
                rich = raw.rich
                shared = read_rich_text(rich, self._styles.palette) if rich is not None else SharedText(value)
                return text_cell(shared.text, replace(style, **shared.font) if shared.font else style)
            case "str":
                return text_cell(unescape(value), style)
            case "b":
                return fixed_cell("boolean", value.strip() not in ("0", "false"), style)
            case "e":
                return fixed_cell("error", value, style)
            case "d":
                serial = iso_to_serial(value, self._date1904)
                return text_cell(value, style) if serial is None else self._number(serial, style)
        try:
            number = float(value)
        except ValueError:
            return text_cell(value, style)
        return self._number(number, style)

    def _number(self, number: float, style: Style) -> Cell | None:
        if number == 0 and not self._show_zeros:
            return None
        return number_cell(number, style, date1904=self._date1904)

    def _with_font(self, style_index: int, string_index: int, style: Style, font: Overlay | None) -> Style:
        if not font:
            return style
        key = (style_index, string_index)
        if key not in self._rich_cache:
            self._rich_cache[key] = replace(style, **font)
        return self._rich_cache[key]

    # --- sheet properties ------------------------------------------------------------------------

    def _read_views(self, element: ET.Element) -> None:
        view = element.find("sheetView")
        if view is not None:
            self.sheet.gridlines = is_on(view.get("showGridLines"), True)
            self.sheet.right_to_left = is_on(view.get("rightToLeft"))
            self._show_zeros = is_on(view.get("showZeros"), True)

    def _read_defaults(self, element: ET.Element) -> None:
        rows, columns = self.sheet.rows, self.sheet.columns
        rows.default = min(409.5, to_float(element.get("defaultRowHeight"), 15.0)) or 15.0
        rows.default_hidden = is_on(element.get("zeroHeight"))
        # Excel writes this attribute, and then also stores every height that is not the default.
        self.sheet.fit_rows = "dyDescent" not in element.attrib
        if (width := element.get("defaultColWidth")) is not None and to_float(width) > 0:
            columns.default = self._column_points(to_float(width))
        else:
            columns.default = self._column_points(None, to_int(element.get("baseColWidth"), 8))

    def _read_columns(self, element: ET.Element) -> None:
        columns = self.sheet.columns
        for item in element.findall("col"):
            first, last = to_int(item.get("min"), 1), to_int(item.get("max"), 1)
            span = range(max(1, first), min(MAX_COLUMN, last) + 1)
            width = to_float(item.get("width"), -1)
            style = self._styles.cell(to_int(item.get("style")))
            if is_on(item.get("hidden")) or width == 0:
                columns.hidden.update(span)
            if width > 0:
                columns.sizes.update(dict.fromkeys(span, self._column_points(min(width, 255.0))))
            if style.matters_when_empty:
                self.sheet.column_styles.update(dict.fromkeys(span, style))

    def _column_points(self, width: float | None, base_characters: int = 8) -> float:
        """A column width in characters of the default font, as points."""
        digit = self._digit
        if width is None:  # room for the base characters, rounded up to a multiple of 8 pixels
            pixels = -(-(base_characters * digit + 5) // 8) * 8
        else:
            pixels = int((256 * width + int(128 / digit)) / 256 * digit)
        return pixels * PIXEL

    def _read_merges(self, element: ET.Element) -> None:
        for item in element.findall("mergeCell"):
            area = Range.parse(item.get("ref", ""))
            if area and (area.top, area.left) != (area.bottom, area.right):
                self.sheet.merges.append(area)


def _without_empty_rows(chunk: bytes) -> bytes:
    """Drop the middle of a piece of XML that is nothing but formatted empty rows.

    Formatting a whole sheet makes Excel write up to a million of them. They are never shown, but
    parsing them one by one would take a quarter of a minute.
    """
    if any(mark in chunk for mark in (b"<v", b"<f", b"<is", b"</sheetData")):
        return chunk
    starts = [match.start() for match in _ROW_START.finditer(chunk)]
    if len(starts) <= 2 * _KEPT_ROWS or len(starts) != chunk.count(b"<row"):
        return chunk
    return chunk[: starts[_KEPT_ROWS]] + chunk[starts[-_KEPT_ROWS] :]


def read_rich_text(element: ET.Element, palette: Palette) -> SharedText:
    """Text of a shared or inline string, and the font that covers most of it."""
    runs = element.findall("r")
    if not runs:
        return SharedText(unescape("".join(t.text or "" for t in element.findall("t"))))
    texts = [unescape("".join(t.text or "" for t in run.findall("t"))) for run in runs]
    weights: Counter[int] = Counter()
    fonts: list[Overlay | None] = []
    for run, text in zip(runs, texts, strict=True):
        properties = run.find("rPr")
        font = None
        if properties is not None:  # a run states its whole font: what it leaves out is off
            plain_font: Overlay = {"bold": False, "italic": False, "underline": False, "strike": False}
            font = plain_font | {"color": None} | read_font(properties, palette)
        if font not in fonts:
            fonts.append(font)
        weights[fonts.index(font)] += len(text.strip())
    return SharedText("".join(texts), fonts[weights.most_common(1)[0][0]])


def unescape(text: str) -> str:
    """Undo ``_x000D_`` style escapes and use plain newlines."""
    if "_x" in text:
        text = _ESCAPED.sub(lambda match: chr(int(match[1], 16)), text)
    return text.replace("\r\n", "\n").replace("\r", "\n") if "\r" in text else text


def column_number(letters: str) -> int:
    number = 0
    for letter in letters.upper():
        number = number * 26 + ord(letter) - 64
    return number


def _target(links: dict[str, Relationship], kind: str) -> str | None:
    return next((link.target for link in links.values() if link.kind == kind and not link.external), None)


def _attribute(root: ET.Element, path: str, name: str) -> str | None:
    element = root.find(path)
    return element.get(name) if element is not None else None
