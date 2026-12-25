"""Reader for "XML Spreadsheet 2003", another format that systems export with an .xls name."""

from dataclasses import replace
from pathlib import Path
from xml.etree import ElementTree as ET

from app.extractors.spreadsheet.colors import from_hex
from app.extractors.spreadsheet.dates import iso_to_serial
from app.extractors.spreadsheet.errors import damaged, too_many_pages
from app.extractors.spreadsheet.model import (
    MAX_COLUMN,
    MAX_ROW,
    Axis,
    Cell,
    Edge,
    Range,
    Sheet,
    Style,
    Workbook,
    fixed_cell,
    number_cell,
    text_cell,
)
from app.extractors.spreadsheet.package import is_on, parse_xml, to_float, to_int

_FORMATS = {
    "General Number": "General", "General Date": "m/d/yyyy h:mm", "Long Date": "dddd, mmmm d, yyyy",
    "Medium Date": "d-mmm-yy", "Short Date": "m/d/yyyy", "Long Time": "h:mm:ss AM/PM",
    "Medium Time": "h:mm AM/PM", "Short Time": "h:mm", "Currency": '"$"#,##0.00_);[Red]("$"#,##0.00)',
    "Euro Currency": '[$€-2] #,##0.00_);[Red]([$€-2] #,##0.00)', "Fixed": "0.00", "Standard": "#,##0.00",
    "Percent": "0.00%", "Scientific": "0.00E+00",
    "Yes/No": '"Yes";"Yes";"No"', "True/False": '"True";"True";"False"', "On/Off": '"On";"On";"Off"',
}  # fmt: skip
_LINES = {"Continuous": ("hair", "thin", "medium", "thick"), "Dash": ("dashed", "dashed", "mediumDashed", "mediumDashed"),
          "Dot": ("dotted",) * 4, "DashDot": ("dashDot", "dashDot", "mediumDashDot", "mediumDashDot"),
          "DashDotDot": ("dashDotDot", "dashDotDot", "mediumDashDotDot", "mediumDashDotDot"),
          "SlantDashDot": ("slantDashDot",) * 4, "Double": ("double",) * 4}  # fmt: skip
_HORIZONTAL = {"Left": "left", "Center": "center", "Right": "right", "Fill": "fill", "Justify": "justify",
               "CenterAcrossSelection": "centerContinuous", "Distributed": "distributed"}  # fmt: skip
_VERTICAL = {"Top": "top", "Center": "center", "Bottom": "bottom", "Justify": "justify"}


def read_spreadsheetml(path: Path, max_cells: int, max_pages: int) -> Workbook:
    try:
        root = parse_xml(path.read_bytes())
    except (ET.ParseError, ValueError) as error:
        raise damaged() from error
    styles = _read_styles(root)
    date1904 = root.find("ExcelWorkbook/Date1904") is not None
    workbook = Workbook(sheets=[])
    for number, item in enumerate(root.findall("Worksheet"), 1):
        name = item.get("Name") or f"Sheet{number}"
        if item.findtext("WorksheetOptions/Visible") in ("SheetHidden", "SheetVeryHidden"):
            workbook.hidden_sheets.append(name)
            continue
        sheet = _read_sheet(item, name, styles, date1904)
        max_cells -= len(sheet.cells)
        if max_cells < 0:
            raise too_many_pages(max_pages)
        workbook.sheets.append(sheet)
    if not workbook.sheets:
        raise damaged("This file contains no visible sheet.")
    return workbook


def _read_styles(root: ET.Element) -> dict[str, Style]:
    styles: dict[str, Style] = {"Default": Style(font_name="Arial", font_size=10)}
    for item in root.findall("Styles/Style"):
        base = styles.get(item.get("Parent", "Default"), styles["Default"])
        styles[item.get("ID", "")] = _read_style(item, base)
    return styles


def _read_style(item: ET.Element, base: Style) -> Style:
    changes: dict[str, object] = {}
    if (font := item.find("Font")) is not None:
        changes |= {
            "font_name": font.get("FontName", base.font_name),
            "font_size": max(1.0, min(409.0, to_float(font.get("Size"), base.font_size))),
            "bold": is_on(font.get("Bold")),
            "italic": is_on(font.get("Italic")),
            "underline": font.get("Underline", "None") != "None",
            "strike": is_on(font.get("StrikeThrough")),
            "color": from_hex(font.get("Color")),
        }
    if (interior := item.find("Interior")) is not None and interior.get("Pattern", "None") != "None":
        changes["fill"] = from_hex(interior.get("Color"))
    for border in item.findall("Borders/Border"):
        side = border.get("Position", "").lower()
        kinds = _LINES.get(border.get("LineStyle", "None"))
        edge = None
        if kinds:
            weight = max(0, min(3, to_int(border.get("Weight"), 1)))
            edge = Edge(kinds[weight], from_hex(border.get("Color")) or "#000000")
        if side in ("left", "right", "top", "bottom"):
            changes[side] = edge
        elif side in ("diagonalleft", "diagonalright"):
            changes["diagonal_down" if side == "diagonalleft" else "diagonal_up"] = edge
    if (align := item.find("Alignment")) is not None:
        turn = to_int(align.get("Rotate"))
        changes |= {
            "horizontal": _HORIZONTAL.get(align.get("Horizontal", ""), "general"),
            "vertical": _VERTICAL.get(align.get("Vertical", ""), "bottom"),
            "wrap": is_on(align.get("WrapText")),
            "shrink": is_on(align.get("ShrinkToFit")),
            "indent": max(0, to_int(align.get("Indent"))),
            "rotation": 255 if is_on(align.get("VerticalText")) else turn if turn >= 0 else 90 - turn,
        }
    if (number_format := item.find("NumberFormat")) is not None:
        code = number_format.get("Format", "General")
        changes["number_format"] = _FORMATS.get(code, code[:1000])
    return replace(base, **changes)


def _read_sheet(item: ET.Element, name: str, styles: dict[str, Style], date1904: bool) -> Sheet:
    table = item.find("Table")
    options = item.find("WorksheetOptions")
    sheet = Sheet(
        name,
        Axis(to_float(table.get("DefaultRowHeight"), 12.75) if table is not None else 12.75),
        Axis(to_float(table.get("DefaultColumnWidth"), 48.0) if table is not None else 48.0),
        gridlines=options is None or options.find("DoNotDisplayGridlines") is None,
        right_to_left=is_on(item.get("RightToLeft")),
        fit_rows=True,
        date1904=date1904,
    )
    if table is None:
        return sheet
    column = 0
    for entry in table.findall("Column"):
        column = to_int(entry.get("Index"), column + 1)
        last = min(MAX_COLUMN, column + max(0, to_int(entry.get("Span"))))
        for index in range(max(1, column), last + 1):
            if entry.get("Width"):
                sheet.columns.sizes[index] = min(1500.0, max(0.0, to_float(entry.get("Width"))))
            if is_on(entry.get("Hidden")):
                sheet.columns.hidden.add(index)
            _add_axis_style(sheet.column_styles, index, styles.get(entry.get("StyleID", "")))
        column = last
    row = 0
    for entry in table.findall("Row"):
        row = to_int(entry.get("Index"), row + 1)
        last = min(MAX_ROW, row + max(0, min(100_000, to_int(entry.get("Span")))))
        for index in range(max(1, row), last + 1):
            if entry.get("Height"):
                sheet.rows.sizes[index] = min(409.5, max(0.0, to_float(entry.get("Height"))))
            if is_on(entry.get("Hidden")):
                sheet.rows.hidden.add(index)
            _add_axis_style(sheet.row_styles, index, styles.get(entry.get("StyleID", "")))
        if 1 <= row <= MAX_ROW:
            _read_row(sheet, entry, row, styles)
        row = last
    return sheet


def _add_axis_style(target: dict[int, Style], index: int, style: Style | None) -> None:
    if style and style.matters_when_empty:
        target[index] = style


def _read_row(sheet: Sheet, entry: ET.Element, row: int, styles: dict[str, Style]) -> None:
    column = 0
    for item in entry.findall("Cell"):
        column = to_int(item.get("Index"), column + 1)
        if not 1 <= column <= MAX_COLUMN:
            break
        inherited = entry.get("StyleID") or "Default"
        style = styles.get(item.get("StyleID") or inherited, styles["Default"])
        across = max(0, min(MAX_COLUMN - column, to_int(item.get("MergeAcross"))))
        down = max(0, min(MAX_ROW - row, to_int(item.get("MergeDown"))))
        if across or down:
            area = Range(row, column, row + down, column + across)
            sheet.merges.append(area)
            if style.matters_when_empty and (across + 1) * (down + 1) <= 100_000:
                sheet.blanks.update(dict.fromkeys(area.cells(), style))
        data = item.find("Data")
        if cell := _read_value(data, style, sheet.date1904):
            sheet.cells[row, column] = cell
        else:
            if data is not None:
                sheet.silent.add((row, column))
            if style.matters_when_empty:
                sheet.blanks[row, column] = style
        column += across


def _read_value(data: ET.Element | None, style: Style, date1904: bool) -> Cell | None:
    if data is None:
        return None
    text = "".join(data.itertext()).replace("\r\n", "\n").replace("\r", "\n")
    match data.get("Type"):
        case "Number":
            try:
                return number_cell(float(text), style, date1904=date1904)
            except ValueError:
                return text_cell(text, style)
        case "DateTime":
            serial = iso_to_serial(text, date1904)
            if serial is None:
                return text_cell(text, style)
            return number_cell(serial, style, date1904=date1904)
        case "Boolean":
            return fixed_cell("boolean", text.strip() == "1", style)
        case "Error":
            return fixed_cell("error", text, style)
    return text_cell(text, style)
