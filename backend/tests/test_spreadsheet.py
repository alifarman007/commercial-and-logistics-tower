"""Spreadsheets: every expected number format and colour below was read from Microsoft Excel."""

import io
import struct
import time
import zipfile
from pathlib import Path
from types import SimpleNamespace

import openpyxl
import pytest
import xlwt
from openpyxl.chart import BarChart, Reference
from openpyxl.drawing.image import Image as SheetImage
from openpyxl.formatting.rule import CellIsRule, ColorScaleRule, DataBarRule, FormulaRule
from openpyxl.styles import Alignment, Border, Font, PatternFill, Side
from openpyxl.styles.colors import Color
from openpyxl.worksheet.table import Table as SheetTable
from openpyxl.worksheet.table import TableStyleInfo
from PIL import Image

from app.core.errors import ExtractionError
from app.extractors.base import ExtractContext, PageResult
from app.extractors.spreadsheet import extract
from app.extractors.spreadsheet.biff import read_true_colors, scan_sheet
from app.extractors.spreadsheet.colors import blend_light, tinted
from app.extractors.spreadsheet.encoding import decode
from app.extractors.spreadsheet.model import Axis, Range, Sheet, Style, text_cell
from app.extractors.spreadsheet.numfmt import format_value
from app.extractors.spreadsheet.render import MARGIN
from app.extractors.spreadsheet.spill import find_spills
from app.schemas.layout import TextElement

MAIN = "http://schemas.openxmlformats.org/spreadsheetml/2006/main"
REL = "http://schemas.openxmlformats.org/officeDocument/2006/relationships"


# --- helpers -------------------------------------------------------------------------------------


@pytest.fixture
def pages(tmp_path):
    """Extract a file given as bytes, text or an openpyxl workbook."""

    def run(content, name: str = "book.xlsx", **options) -> list[PageResult]:
        source = tmp_path / name
        if isinstance(content, openpyxl.Workbook):
            content.save(source)
        else:
            source.write_bytes(content.encode() if isinstance(content, str) else content)
        found = list(extract(ExtractContext(source=source, work_dir=tmp_path / "work", **options)))
        assert [page.layout.page_number for page in found] == list(range(1, len(found) + 1))
        assert all(page.total_pages == len(found) and not page.needs_vision for page in found)
        assert all(page.image is None for page in found)
        return found

    return run


def texts(page: PageResult) -> list[str]:
    return [e.text for e in page.layout.elements if e.type == "text"]


def element(page: PageResult, text: str) -> TextElement:
    return next(e for e in page.layout.elements if e.type == "text" and e.text == text)


def of_type(page: PageResult, kind: str) -> list:
    return [e for e in page.layout.elements if e.type == kind]


def table_rows(page: PageResult) -> dict[tuple[int, int], str]:
    return {(cell.row, cell.column): cell.text for cell in page.layout.tables[0].cells}


def workbook(*rows) -> openpyxl.Workbook:
    book = openpyxl.Workbook()
    for row in rows:
        book.active.append(row)
    return book


def raw_xlsx(sheet: str, strings: str = "", **parts: str | bytes) -> bytes:
    """A workbook written by hand, for what openpyxl cannot write. ``sheet`` follows <worksheet>."""
    package = "http://schemas.openxmlformats.org/package/2006/relationships"
    files = {
        "_rels/.rels": f'<Relationships xmlns="{package}"><Relationship Id="r" Type="{REL}/officeDocument" Target="xl/workbook.xml"/></Relationships>',
        "xl/workbook.xml": f'<x:workbook xmlns:x="{MAIN}" xmlns:r="{REL}"><x:sheets><x:sheet name="Raw" sheetId="1" r:id="r1"/></x:sheets></x:workbook>',
        "xl/_rels/workbook.xml.rels": f'<Relationships xmlns="{package}"><Relationship Id="r1" Type="{REL}/worksheet" Target="/xl/worksheets/sheet1.xml"/><Relationship Id="r2" Type="{REL}/sharedStrings" Target="sharedStrings.xml"/></Relationships>',
        "xl/sharedStrings.xml": f'<sst xmlns="{MAIN}">{strings}</sst>',
        "xl/worksheets/sheet1.xml": f'<worksheet xmlns="{MAIN}">{sheet}</worksheet>',
    } | parts
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w", zipfile.ZIP_DEFLATED) as archive:
        for name, data in files.items():
            archive.writestr(name, data)
    return buffer.getvalue()


def cell(value: object, kind: str = "Number", style: str = "Default") -> str:
    return f'<Cell ss:StyleID="{style}"><Data ss:Type="{kind}">{value}</Data></Cell>'


def sheet_xml(cells: str, styles: str = "", options: str = "") -> str:
    """An "XML Spreadsheet 2003" with one row."""
    name = "urn:schemas-microsoft-com:office:spreadsheet"
    return (
        f'<?xml version="1.0"?><Workbook xmlns="{name}" xmlns:ss="{name}">{options}<Styles>{styles}</Styles>'
        f'<Worksheet ss:Name="S"><Table><Row>{cells}</Row></Table></Worksheet></Workbook>'
    )


def xls_bytes(book: xlwt.Workbook) -> bytes:
    buffer = io.BytesIO()
    book.save(buffer)
    return buffer.getvalue()


# --- number formats ------------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("value", "code", "shown"),
    [
        (0.3333333333333333, "General", "0.333333333"),
        (123456789012, "General", "1.23457E+11"),
        (0.30000000000000004, "General", "0.3"),
        (1.23456789e-05, "General", "1.23457E-05"),
        (99999.995, "General", "99999.995"),
        (2.675, "0.00", "2.68"),
        (1.005, "0.00", "1.01"),
        (2.675, "#,##0", "3"),
        (-24887.4, "#,##0.00", "-24,887.40"),
        (-100, "#,##0.###", "-100."),
        (0.000123456789, "#.##", "."),
        (5.25, "??,??0", "     5"),
        (12, "#,##0,", "0"),
        (12345678901, "0.0,", "12345678.9"),
        (5, "00.00%", "500.00%"),
        (0.0, "0.00\\%", "0.00%"),
        (-0.6666666666666666, "0.00E+00", "-6.67E-01"),
        (-34284326.54222, "##0.00E+00", "-34.28E+06"),
        (99999999999.5, "0 0/0", "99999999999 1/2"),
        (0.14285714285714285, "# ??/??", "  1/7 "),
        (5.25, "# ?/?", "5 1/4"),
        ("00123", "@@", "0012300123"),
        ("00123", '"pre "@', "pre 00123"),
        ("hello", "0;;;", ""),
        (-1, "0.00;;", ""),
        (0.996, "#,##0_);[Red](#,##0)", "1 "),
        (1000, "[$USD] #,##0.00", "USD 1,000.00"),
        (-34284326.54222, "[$₹-4009]\\ #,##0.00", "-₹ 34,284,326.54"),
        (0.000123456789, "৳ #,##0.00", "৳ 0.00"),
        (0.05, "$ #,##0.00;($ #,##0.00)", "$ 0.05"),
        (-0.5, '[>100]"big" 0;[<0]"neg" 0;"mid" 0.0', "neg 1"),
        (0.3333333333333333, "[>100]0.0;0", "0"),
        (0.0, "[$-5000445]#,##0.00", "০.০০"),
        (61, "yyyy/m/d", "1900/3/1"),
        (60, "yyyy/m/d", "1900/2/29"),
        (0, "mm-dd-yy", "01-00-00"),
        (24626.25043645146, 'm/d/yyyy;-0;"none"', "6/3/1967"),
        (22898.696448825158, "mmmmm-yy", "S-62"),
        (46000.000005787, "dd mmm yyyy, hh:mm", "09 Dec 2025, 00:00"),
        (0.9999999, "h:mm AM/PM", "12:00 AM"),
        (46381.99999, "mm:ss", "59:59"),
        (57708.85553079188, "h:mm:ss.0 AM/PM", "8:31:57.9 PM"),
        (366, "[mm]:ss", "527040:00"),
        (57708.85553079188, '[h] "hrs" mm "min"', "1385012 hrs 31 min"),
        (44927.999, "yyyy-mm-dd\\Thh:mm:ss\\Z", "2023-01-01T23:58:34Z"),
        (45351.5, "dddd", "Thursday"),
        (2958465, "[$-40C]dddd d mmmm yyyy", "vendredi 31 décembre 9999"),
        (0, "[$-845]dddd d mmmm", "শনিবার 0 জানুয়ারী"),
        (46381.123456789, "[$-F800]dddd\\,\\ mmmm\\ dd\\,\\ yyyy", "Friday, December 25, 2026"),
    ],
)
def test_number_formats_match_excel(value, code, shown):
    assert format_value(value, code).text == shown


@pytest.mark.parametrize(
    ("value", "code", "shown"),
    [
        # a format that is only for text leaves numbers as they are
        (5, '@" text"', "5"),
        (5, '"x "@', "5"),
        (5, "0 PCS", "5 PCS"),
        # who writes the minus: Excel, or the section itself
        (-1234, "[>=0]#,##0;(#,##0)", "(1,234)"),
        (-5, "[<=0]0;0", "-5"),
        (-7, "[<=-5]0;0.0", "7"),
        # elapsed time alone can be negative
        (30.5 / 24, '[h]" hrs"', "30 hrs"),
        (-1.5, "[h]", "-36"),
        # minutes or months
        (45000.52, 'h "h" m "min"', "12 h 28 min"),
        (45000.52, "m:ss", "28:48"),
        (45000.52, "h:mm m", "12:28 3"),
        (45000.52, "h:mm a/p", "12:28 p"),
        # calendars, eras and languages
        (45000, "[$-411]aaaa", "水曜日"),
        (45000, '[$-411]ggge"年"m"月"d"日"', "令和5年3月15日"),
        (30000, "[$-411]ge.m.d", "S57.2.18"),
        (45000, "[$-107041E]d mmm yyyy", "15 มี.ค. 2566"),
        (45000, "[$-845]d mmmm yyyy", "15 মার্চ 2023"),
        (45000, "[$-415]d mmmm yyyy", "15 marzec 2023"),
        (45000, "[$-D000000]0", "๔๕๐๐๐"),
    ],
)
def test_rare_number_formats_match_excel(value, code, shown):
    assert format_value(value, code).text == shown


def test_format_colour_and_1904_dates():
    assert format_value(-5, "0;[Red]-0").color == "#ff0000"
    assert format_value(0, "yyyy-mm-dd", date1904=True).text == "1904-01-01"


@pytest.mark.parametrize("code", ["[", '"', "0" * 5000, "\\", "[$-", "yyyy[h", "0/0/0", "*", ";;;;;;"])
def test_nonsense_formats_never_fail(code):
    format_value(12.5, code)
    format_value("text", code)


# --- colours -------------------------------------------------------------------------------------


def test_tints_and_shades_match_excel():
    assert tinted("#4f81bd", 0.7999816888943144) == "#dce6f1"
    assert tinted("#4f81bd", -0.249977111117893) == "#366092"
    assert blend_light("#4f81bd", "#000000", 0.15) == "#1c334e"
    assert blend_light("#ffffff", "#000000", 0.5) == "#bcbcbc"


# --- layout --------------------------------------------------------------------------------------


def test_column_widths_row_heights_and_hidden_parts(pages):
    book = workbook(["a", "b", "c"], ["gone"], ["d"])
    sheet = book.active
    sheet.column_dimensions["A"].width = 20.7109375  # what Excel stores for a width of 20
    sheet.column_dimensions["B"].hidden = True
    sheet.row_dimensions[1].height = 30
    sheet.row_dimensions[2].hidden = True
    page = pages(book)[0]
    first, third, below = element(page, "a").bbox, element(page, "c").bbox, element(page, "d").bbox
    assert (first.width, first.height) == (108.75, 30)  # 145 pixels
    assert third.x == pytest.approx(first.x + first.width)
    assert third.width == 48  # 64 pixels
    assert (below.y, below.height) == (first.y + 30, 15)
    assert not {"b", "gone"} & set(texts(page))


def test_styles_and_alignment(pages):
    book = workbook(["Title", None, None], ["text", 12.5, True], ["#", "indent", "wrap me please now"])
    sheet = book.active
    sheet["A1"].font = Font(name="Times New Roman", size=20, bold=True, italic=True, underline="single")
    sheet["A2"].font = Font(color=Color(theme=4, tint=0.7999816888943144), strike=True)
    sheet["A2"].fill = PatternFill("solid", fgColor="FF112233")
    sheet["B3"].alignment = Alignment(horizontal="left", vertical="top", indent=1)
    sheet["C3"].alignment = Alignment(wrap_text=True, vertical="center")
    page = pages(book)[0]
    title = element(page, "Title")
    assert title.role == "title" and title.fit == "box"
    assert (title.style.font_family, title.style.font_size) == ("Times New Roman", 20)
    assert title.style.font_category == "serif"
    assert title.style.bold and title.style.italic and title.style.underline
    assert element(page, "text").style.color == "#dce6f1" and element(page, "text").style.strikethrough
    assert [r.fill for r in of_type(page, "rect")] == ["#112233"]
    aligned = {text: element(page, text).style.align for text in ("text", "12.5", "TRUE")}
    assert aligned == {"text": "left", "12.5": "right", "TRUE": "center"}
    assert element(page, "indent").bbox.x > 60 and element(page, "indent").style.vertical_align == "top"
    assert element(page, "wrap me please now").wrap
    assert element(page, "wrap me please now").style.vertical_align == "middle"


def test_merged_cells_borders_and_gridlines(pages):
    book = workbook([None, None, None, None], [None, "merged"], [], [], [None, "x"])
    sheet = book.active
    sheet.merge_cells("B2:C3")
    red, thick = Side("thin", color="FFFF0000"), Side("thick", color="FF0000FF")
    for row in sheet["B2:C3"]:
        for cell in row:
            cell.border = Border(left=red, right=red, top=red, bottom=red)
    sheet["B4"].border = Border(top=thick)  # stronger than the red line it shares
    page = pages(book)[0]
    lines = of_type(page, "line")
    box = element(page, "merged").bbox
    assert (box.width, box.height) == (96, 30)
    cell = next(c for c in page.layout.tables[0].cells if c.text == "merged")
    assert (cell.row_span, cell.column_span) == (2, 2)
    assert cell.element_ids == [element(page, "merged").id]
    inside = [
        line for line in lines
        if box.x < min(line.x1, line.x2) + 1 and line.y1 == line.y2 == box.y + 15 and line.x1 < box.x + 90
    ]  # fmt: skip
    assert not inside
    bottom = {(line.color, line.width) for line in lines if line.y1 == line.y2 == box.y + 30}
    assert ("#0000ff", 2.25) in bottom and ("#ff0000", 0.75) in bottom
    assert any(line.color == "#d9d9d9" and line.width == 0.5 for line in lines)

    sheet.sheet_view.showGridLines = False
    assert not [line for line in of_type(pages(book)[0], "line") if line.color == "#d9d9d9"]


def test_long_text_spills_over_empty_cells_and_is_cut_by_full_ones(pages):
    long = "A long remark that does not fit into one column"
    page = pages(workbook([long], [long, "stop"], [None, None, None, None, "end"]))[0]
    free, cut = (e for e in of_type(page, "text") if e.text == long)
    assert free.bbox.width > 200 and not free.clip
    assert cut.bbox.width == 48 and cut.clip


@pytest.mark.parametrize("nothing", ['""', "zero"])
def test_a_cell_that_shows_nothing_still_stops_a_long_text(pages, nothing):
    second = '<c r="B1" t="str"><f>""</f><v></v></c>' if nothing != "zero" else '<c r="B1"><v>0</v></c>'
    page = pages(
        raw_xlsx(
            '<sheetViews><sheetView showZeros="0" workbookViewId="0"/></sheetViews><sheetData><row r="1">'
            f'<c r="A1" t="inlineStr"><is><t>Much too long for one column</t></is></c>{second}'
            '<c r="E1"><v>1</v></c></row></sheetData>'
        )
    )[0]
    shown = element(page, "Much too long for one column")
    assert shown.bbox.width == 48 and shown.clip


def test_a_long_text_hides_the_borders_it_crosses(pages):
    book = workbook(["Much too long for one column"], ["x"])
    for cell in book.active["A1:D1"][0]:
        cell.border = Border(left=Side("thin"), right=Side("thin"))
    page = pages(book)[0]
    box = element(page, "Much too long for one column").bbox
    inside = [
        e for e in of_type(page, "line") if box.x < e.x1 == e.x2 < box.x + box.width and e.y1 < box.y + 1
    ]
    assert box.width > 100 and not inside


def test_text_that_does_not_fit_its_row_shows_its_beginning(pages):
    book = workbook(["first second third fourth fifth sixth"], ["tall"], ["one two"])
    sheet = book.active
    sheet["A1"].alignment = sheet["A3"].alignment = Alignment(wrapText=True)
    sheet["A2"].font = Font(size=40)
    sheet.row_dimensions[1].height = sheet.row_dimensions[2].height = 20
    sheet.row_dimensions[3].height = 15
    sheet.column_dimensions["A"].width = 8.2
    page = pages(book)[0]
    long, tall, close = of_type(page, "text")
    assert long.clip and long.style.vertical_align == "top"
    assert tall.clip
    assert not close.clip


def test_general_alignment_of_turned_text(pages):
    """Excel puts text that rises at the left and text that falls at the right, numbers too."""
    book = workbook(["w"] * 4, [7] * 4)
    for row in book.active["A1:D2"]:
        for cell, angle in zip(row, (45, 90, 135, 180), strict=True):
            cell.alignment = Alignment(textRotation=angle)
    shown = of_type(pages(book)[0], "text")
    for rising, up, falling, down in (shown[:4], shown[4:]):
        assert rising.bbox.x < MARGIN + 12 and falling.bbox.x > MARGIN + 2 * 48 + 24
        # The bottom of a line that runs up is at its right, of one that runs down at its left.
        assert up.rotation == -90 and up.style.vertical_align == "bottom"
        assert down.rotation == 90 and down.style.vertical_align == "bottom"


def test_long_turned_text_is_cut_off_at_its_cell(pages):
    long = "Freight charges for the containers of this voyage"
    book = workbook([long, "Date", long])
    for column, wrap in (("A", False), ("B", False), ("C", True)):
        book.active[f"{column}1"].alignment = Alignment(textRotation=90, wrapText=wrap)
        book.active.column_dimensions[column].width = 40
    book.active.row_dimensions[1].height = 60
    cut, short, wrapped = of_type(pages(book)[0], "text")
    assert cut.rotation == -90 and cut.clip
    assert not short.clip and not wrapped.clip


def test_stacked_letters_make_their_row_taller(pages):
    style = '<Style ss:ID="v"><Alignment ss:VerticalText="1"/></Style>'
    page = pages(sheet_xml(cell("LETTERS", "String", "v"), style), "stacked.xls")[0]
    assert element(page, "\n".join("LETTERS")).bbox.height > 7 * 12


def test_number_too_wide_for_its_column_shrinks_and_is_never_hashes(pages):
    book = workbook([1234567890.12])
    book.active["A1"].number_format = "#,##0.00"
    shown = element(pages(book)[0], "1,234,567,890.12")
    assert shown.style.font_size < 11


def test_accounting_format_keeps_the_currency_at_the_left_edge(pages):
    book = workbook([1234.5])
    book.active["A1"].number_format = '_($* #,##0.00_);_($* (#,##0.00);_($* "-"??_);_(@_)'
    book.active.column_dimensions["A"].width = 20
    page = pages(book)[0]
    assert element(page, "$").style.align == "left" and element(page, "1,234.50").style.align == "right"
    assert table_rows(page)[0, 0] == "$ 1,234.50"


def test_rotated_text(pages):
    book = workbook(["up", "down", "ab"])
    for column, angle in (("A", 90), ("B", 180), ("C", 255)):
        book.active[f"{column}1"].alignment = Alignment(textRotation=angle)
    page = pages(book)[0]
    assert element(page, "up").rotation == -90 and element(page, "down").rotation == 90
    assert element(page, "a\nb").rotation == 0


def test_right_to_left_sheet(pages):
    book = workbook(["first", 2])
    book.active.sheet_view.rightToLeft = True
    page = pages(book)[0]
    assert element(page, "first").bbox.x > element(page, "2").bbox.x
    assert table_rows(page) == {(0, 0): "first", (0, 1): "2"}


def test_built_in_table_style(pages):
    book = workbook(["Item", "Qty"], ["a", 1], ["b", 2])
    table = SheetTable(displayName="Goods", ref="A1:B3")
    table.tableStyleInfo = TableStyleInfo(name="TableStyleMedium2", showRowStripes=True)
    book.active.add_table(table)
    page = pages(book)[0]
    fills = [rect.fill for rect in of_type(page, "rect")]
    assert fills == ["#4f81bd", "#dce6f1"]
    assert element(page, "Item").style.color == "#ffffff" and element(page, "Item").style.bold
    assert [cell.text for cell in page.layout.tables[0].cells if cell.header] == ["Item", "Qty"]


def test_conditional_formatting(pages):
    book = workbook([5, 1, 0], [50, 2, 0], [500, 3, 0])
    sheet = book.active
    red = PatternFill("solid", bgColor="FFFFC7CE")
    sheet.conditional_formatting.add("A1:A3", CellIsRule(operator="greaterThan", formula=["100"], fill=red))
    sheet.conditional_formatting.add("A1:A3", FormulaRule(formula=["$B1=2"], font=Font(color="FF00B050")))
    sheet.conditional_formatting.add(
        "B1:B3", ColorScaleRule("min", None, "FFFF0000", None, None, None, "max", None, "FF0000FF")
    )
    sheet.conditional_formatting.add("C1:C3", DataBarRule("min", None, "max", None, "FF638EC6"))
    page = pages(book)[0]
    fills = [rect.fill for rect in of_type(page, "rect")]
    assert "#ffc7ce" in fills and "#ff0000" in fills and "#0000ff" in fills
    assert element(page, "50").style.color == "#00b050"
    assert any("dataBar" in warning or "data bar" in warning for warning in page.layout.warnings)


# --- content of .xlsx files ----------------------------------------------------------------------


def test_shared_strings_rich_text_and_cell_kinds(pages):
    """Excel stores texts in a shared part; openpyxl, which writes the other samples, may not."""
    page = pages(
        raw_xlsx(
            '<sheetData><row r="1"><c r="A1" t="s"><v>0</v></c><c r="B1" t="s"><v>1</v></c>'
            '<c r="C1" t="b"><v>0</v></c><c r="D1" t="e"><v>#N/A</v></c></row>'
            '<row r="2"><c r="A2" t="str"><f>A1</f><v>result</v></c><c r="B2" t="s"><v>99</v></c>'
            '<c r="C2" t="inlineStr"><is><t>in line</t></is></c><c r="D2"><v>007</v></c></row></sheetData>',
            "<si><t>Zeile_x000D_&#10;zwei</t></si>"
            '<si><r><t>no. </t></r><r><rPr><b/><sz val="14"/><rFont val="Arial"/></rPr><t>IMPORTANT</t></r></si>',
        )
    )[0]
    shown = table_rows(page)
    assert shown[0, 1] == "no. IMPORTANT" and element(page, "no. IMPORTANT").style.bold
    assert element(page, "no. IMPORTANT").style.font_size == 14
    assert "Zeile" in shown[0, 0] and "zwei" in shown[0, 0] and "_x000D_" not in shown[0, 0]
    assert (shown[0, 2], shown[0, 3]) == ("FALSE", "#N/A")
    assert (shown[1, 0], shown[1, 2], shown[1, 3]) == ("result", "in line", "7")
    assert any("1 cell(s) is damaged" in warning for warning in page.layout.warnings)


def test_formulas_without_a_result_are_shown_and_reported(pages):
    page = pages(workbook([2, "=A1*2"], [3, "=SUM(A1:A2)"]))[0]
    assert texts(page) == ["2", "=A1*2", "3", "=SUM(A1:A2)"]
    assert any(warning.startswith("2 formula cell(s)") for warning in page.layout.warnings)


def test_pictures_and_charts(pages, tmp_path):
    picture = tmp_path / "logo.png"
    Image.new("RGB", (40, 20), "red").save(picture)
    book = workbook(["a", 1], ["b", 2])
    book.active.add_image(SheetImage(picture), "B3")
    chart = BarChart()
    chart.add_data(Reference(book.active, min_col=2, min_row=1, max_row=2))
    book.active.add_chart(chart, "D1")
    page = pages(book)[0]
    image = of_type(page, "image")[0]
    assert (image.bbox.x, image.bbox.y) == (54, 36)
    assert (image.bbox.width, image.bbox.height) == (30, 15)
    asset = page.assets[0]
    assert asset.id == image.asset_id
    assert Image.open(tmp_path / "work" / asset.path).convert("RGB").getpixel((5, 5)) == (255, 0, 0)
    assert any("1 chart" in warning for warning in page.layout.warnings)


def test_shapes_keep_their_offset_and_groups_their_parts(pages):
    drawing = f"""<d:wsDr xmlns:d="urn:d" xmlns:a="urn:a" xmlns:r="{REL}"><d:twoCellAnchor>
      <d:from><d:col>0</d:col><d:colOff>127000</d:colOff><d:row>1</d:row><d:rowOff>63500</d:rowOff></d:from>
      <d:to><d:col>4</d:col><d:colOff>127000</d:colOff><d:row>5</d:row><d:rowOff>63500</d:rowOff></d:to>
      <d:grpSp><d:nvGrpSpPr/><d:grpSpPr><a:xfrm><a:chOff x="0" y="0"/><a:chExt cx="400" cy="100"/></a:xfrm></d:grpSpPr>
        <d:sp><d:spPr><a:xfrm><a:off x="0" y="0"/><a:ext cx="100" cy="100"/></a:xfrm><a:prstGeom prst="rect"/>
          <a:solidFill><a:srgbClr val="00FF00"/></a:solidFill></d:spPr></d:sp>
        <d:sp><d:spPr><a:xfrm><a:off x="200" y="50"/><a:ext cx="200" cy="50"/></a:xfrm><a:prstGeom prst="rect"/></d:spPr>
          <d:txBody><a:bodyPr/><a:p><a:r><a:rPr sz="900" b="1"/><a:t>Note</a:t></a:r></a:p></d:txBody></d:sp>
      </d:grpSp></d:twoCellAnchor></d:wsDr>"""
    links = f'<Relationships xmlns="urn:p"><Relationship Id="r9" Type="{REL}/drawing" Target="../drawings/d.xml"/></Relationships>'
    page = pages(
        raw_xlsx(
            f'<sheetData><row r="1"><c r="A1"><v>1</v></c></row></sheetData><drawing xmlns:r="{REL}" r:id="r9"/>',
            **{"xl/drawings/d.xml": drawing, "xl/worksheets/_rels/sheet1.xml.rels": links},
        )
    )[0]
    square = next(rect.bbox for rect in of_type(page, "rect") if rect.fill == "#00ff00")
    assert (square.x, square.y, square.width, square.height) == (16, 26, 48, 60)
    note = element(page, "Note")
    assert note.style.bold and note.style.font_size == 9
    assert 112 < note.bbox.x < 125 and 56 < note.bbox.y < 65


# --- pages ---------------------------------------------------------------------------------------


def test_one_page_per_visible_sheet(pages):
    book = workbook(["one"])
    book.create_sheet("Empty")
    book.create_sheet("Secret").append(["hidden"])
    book["Secret"].sheet_state = "hidden"
    book.create_sheet("Two").append(["two"])
    found = pages(book)
    assert [page.layout.name for page in found] == ["Sheet", "Two"]
    assert "Secret" in " ".join(found[0].layout.warnings) and not found[1].layout.warnings


def test_empty_workbook_gives_one_empty_page(pages):
    found = pages(workbook())
    assert len(found) == 1 and not found[0].layout.elements


def test_long_sheets_are_split_without_cutting_merged_cells(pages):
    book = workbook(*([row] for row in range(1, 701)))
    book.active.merge_cells("B298:C305")
    book.active["B298"] = "whole"
    found = pages(book)
    assert [p.layout.name for p in found] == [
        "Sheet (rows 1-297)",
        "Sheet (rows 298-597)",
        "Sheet (rows 598-700)",
    ]
    merged = next(cell for cell in found[1].layout.tables[0].cells if cell.text == "whole")
    assert (merged.row, merged.row_span) == (0, 8)
    numbers = [text for page in found for text in texts(page) if text != "whole"]
    assert numbers == [str(number) for number in range(1, 701)]
    with pytest.raises(ExtractionError) as error:
        pages(book, max_pages=2)
    assert error.value.code == "too_many_pages"


def test_formatting_down_to_the_last_row_costs_nothing(pages):
    empty = "".join(f'<row r="{r}" s="0"><c r="A{r}" s="0"/></row>' for r in range(2, 300_001))
    started = time.perf_counter()
    found = pages(
        raw_xlsx(
            f'<sheetData><row r="1"><c r="A1"><v>1</v></c></row>{empty}'
            '<row r="300001"><c r="A300001"><v>2</v></c></row></sheetData>'
        )
    )
    assert [texts(page) for page in found] == [["1"], ["2"]]
    assert time.perf_counter() - started < 6


def test_an_empty_form_stays_whole_beside_stray_formatting(pages):
    book = workbook(["Name", "Date"])
    line = Side("thin")
    for row in book.active["A2:B30"]:
        for cell in row:
            cell.border = Border(line, line, line, line)
    book.active["B900"].fill = book.active["AZ3"].fill = PatternFill("solid", fgColor="FFFF00")
    table = pages(book)[0].layout.tables[0]
    assert (table.row_count, table.column_count) == (30, 2)


def test_merged_text_is_kept_when_its_first_row_and_column_are_hidden(pages):
    book = workbook(["a", None, None, None, "b"], [], [], ["c", None, None, None, "d"])
    sheet = book.active
    sheet["B2"] = "merged"
    sheet.merge_cells("B2:D3")
    sheet.row_dimensions[2].hidden = sheet.column_dimensions["B"].hidden = True
    page = pages(book)[0]
    assert table_rows(page) == {(0, 0): "a", (0, 3): "b", (1, 1): "merged", (2, 0): "c", (2, 3): "d"}
    assert element(page, "merged").bbox.width == 96


def test_very_wide_sheets_get_short_pages(pages, monkeypatch):
    monkeypatch.setattr("app.extractors.spreadsheet.paging.MAX_PAGE_AREA", 1000)
    book = workbook(list(range(100)), *([row] for row in range(24)))
    assert [page.layout.tables[0].row_count for page in pages(book)] == [10, 10, 5]


def test_rows_merged_to_the_last_column_cost_nothing():
    style = Style()
    sheet = Sheet("wide", Axis(15), Axis(48))
    for row in range(1, 3001):
        sheet.cells[row, 1] = text_cell("a text that is too long for its column", style)
        sheet.merges.append(Range(row, 1, row, 16384))
    sheet.cells[3001, 1] = sheet.cells[1, 1]
    started = time.perf_counter()
    assert list(find_spills(sheet)) == [(3001, 1)]
    assert time.perf_counter() - started < 1


def test_text_of_a_page_follows_the_table(pages):
    assert pages(workbook(["Item", "Qty"], ["Bolt", 5]))[0].layout.text.split() == [
        "Item",
        "Qty",
        "Bolt",
        "5",
    ]


# --- .xls ----------------------------------------------------------------------------------------


def test_xls(pages, tmp_path):
    book = xlwt.Workbook()
    sheet = book.add_sheet("Old", cell_overwrite_ok=True)
    head = xlwt.easyxf(
        "font: bold on, colour white; pattern: pattern solid, fore_colour black; borders: bottom thick"
    )
    sheet.write(0, 0, "Name", head)
    sheet.write(1, 0, 1234.5, xlwt.easyxf(num_format_str="#,##0.00"))
    sheet.write(1, 1, 45000, xlwt.easyxf(num_format_str="dd/mm/yyyy"))
    sheet.write(2, 0, xlwt.Formula("A2*2"))
    sheet.write_merge(3, 4, 0, 2, "merged")
    sheet.col(1).width = 20 * 256
    picture = tmp_path / "logo.bmp"
    Image.new("RGB", (30, 10), "blue").save(picture)
    sheet.insert_bitmap(str(picture), 6, 1)
    book.add_sheet("Hidden").visibility = 1
    page = pages(xls_bytes(book), "old.xls")[0]
    assert texts(page) == ["Name", "1,234.50", "15/03/2023", "=A2*2", "merged"]
    assert element(page, "Name").style.color == "#ffffff" and element(page, "Name").style.bold
    assert of_type(page, "rect")[0].fill == "#000000"
    assert any(line.width == 2.25 for line in of_type(page, "line"))
    assert element(page, "merged").bbox.height == 2 * element(page, "Name").bbox.height
    assert Image.open(tmp_path / "work" / page.assets[0].path).convert("RGB").getpixel((3, 3)) == (0, 0, 255)
    warnings = " ".join(page.layout.warnings)
    assert "Hidden" in warnings and "1 formula cell(s)" in warnings


def test_xls_shows_the_currency_its_file_defines(pages):
    book = xlwt.Workbook()
    sheet = book.add_sheet("UK")
    sheet.write(0, 0, 1234.5, xlwt.easyxf(num_format_str='"$"#,##0_);("$"#,##0)'))  # number 5
    sheet.write(1, 0, 45000, xlwt.easyxf(num_format_str="£#,##0"))
    data = xls_bytes(book)
    start = data.index("£#,##0".encode("latin-1")) - 5
    data = data[:start] + struct.pack("<H", 5) + data[start + 2 :]  # as Excel in Britain defines number 5
    assert texts(pages(data, "uk.xls")[0])[0] == "£1,235"


def test_xml_spreadsheet_with_1904_dates_and_named_formats(pages):
    styles = (
        '<Style ss:ID="d"><NumberFormat ss:Format="yyyy\\-mm\\-dd"/></Style>'
        '<Style ss:ID="y"><NumberFormat ss:Format="Yes/No"/></Style>'
    )
    cells = cell("2024-02-03T00:00:00.000", "DateTime", "d") + cell(43863, style="d")
    options = '<ExcelWorkbook xmlns="urn:schemas-microsoft-com:office:excel"><Date1904/></ExcelWorkbook>'
    page = pages(sheet_xml(cells + cell(1, style="y") + cell(0, style="y"), styles, options), "mac.xls")[0]
    assert texts(page) == ["2024-02-03", "2024-02-03", "Yes", "No"]


def _record(kind: int, body: bytes) -> bytes:
    return struct.pack("<HH", kind, len(body)) + body


def _escher(kind: int, body: bytes, options: int = 0) -> bytes:
    return struct.pack("<HHI", options, kind, len(body)) + body


def test_xls_drawing_that_goes_on_after_an_object():
    """Excel continues a long drawing behind the records of the objects in it."""
    anchor = _escher(0xF010, struct.pack("<9H", 0, 0, 0, 0, 0, 2, 0, 2, 0))

    def shape(kind: int, tail: bytes) -> bytes:
        return _escher(0xF004, _escher(0xF00A, bytes(8), kind << 4) + anchor + tail, 15)

    box = shape(1, _escher(0xF011, b"") + _escher(0xF00D, b""))
    line = shape(20, _escher(0xF011, b""))
    group = _escher(0xF003, shape(0, b"") + box + line, 15)
    drawing = _escher(0xF002, group, 15)
    cut = drawing.index(line)
    text = struct.pack("<HHHHHHHI", 2 << 1 | 1 << 4, 0, 0, 0, 0, 2, 16, 0)
    mem = b"".join(
        (
            _record(0x0809, bytes(16)),
            _record(0x00EC, drawing[:cut]),
            _record(0x005D, struct.pack("<3H", 0x15, 18, 6)),
            _record(0x01B6, text),
            _record(0x003C, b"\x00Hi"),
            _record(0x003C, struct.pack("<8H", 0, 5, 0, 0, 2, 0, 0, 0)),
            _record(0x003C, drawing[cut:]),
            _record(0x005D, struct.pack("<3H", 0x15, 18, 1)),
            _record(0x000A, b""),
        )
    )
    found = scan_sheet(SimpleNamespace(biff_version=80, mem=mem, _sh_abs_posn=[0]), 0).shapes
    assert [(s.kind, s.object_type, s.text, s.font) for s in found] == [(1, 6, "Hi", 5), (20, 1, "", -1)]
    assert found[0].horizontal == "center"


def test_xls_exact_colours():
    """Newer Excel versions add the true colour beside the nearest one of the old palette."""
    rgb = struct.pack("<HH", 4, 20) + struct.pack("<Hh", 2, 0) + bytes.fromhex("0b5394ff") + bytes(8)
    extension = bytes(14) + struct.pack("<HHHH", 1, 0, 0, 1)[:6] + rgb
    count = bytes(14) + struct.pack("<H", 2) + bytes(4)
    mem = b"".join(
        (
            _record(0x0809, bytes(16)),
            _record(0x087C, count),
            _record(0x087D, extension),
            _record(0x000A, b""),
        )
    )
    book = SimpleNamespace(biff_version=80, mem=mem, base=0, xf_list=[None, None])
    colours, _ = read_true_colors(book)
    assert colours[1][4][0].kind == 2 and colours[1][4][0].value[:3].hex() == "0b5394"
    book.xf_list.append(None)  # somebody changed the styles without knowing these records
    assert read_true_colors(book)[0] == {}


# --- text files and web pages that call themselves spreadsheets ----------------------------------


@pytest.mark.parametrize(
    ("content", "expected"),
    [
        ("a,b\n1,2\n", [["a", "b"], ["1", "2"]]),
        ("Name;Preis\nMüller;1,5\nGröße;2,25\n".encode("cp1252"), [["Name", "Preis"], ["Müller", "1,5"], ["Größe", "2,25"]]),
        ("a\tb\n1\t\"x\ny\"\n2\tz\textra\n".encode("utf-16"), [["a", "b"], ["1", "x\ny"], ["2", "z", "extra"]]),
        ('id|name\n007|"a|b"\n', [["id", "name"], ["007", "a|b"]]),
        ("\ufeffনাম,পরিমাণ\nচট্টগ্রাম,12\n", [["নাম", "পরিমাণ"], ["চট্টগ্রাম", "12"]]),
        ("sep=;\na;b,c\n", [["a", "b,c"]]),
        ("just\nlines\n", [["just"], ["lines"]]),
        ('a,b\n"open,1\n2,3\n', [["a", "b"], ['"open', "1"], ["2", "3"]]),
        ("0012,1.50,1e5,+3 %\n", [["0012", "1.50", "1e5", "+3 %"]]),
    ],
)  # fmt: skip
def test_delimited_text_keeps_every_value(pages, content, expected):
    shown = table_rows(pages(content, "data.xls")[0])
    assert shown == {
        (row, column): " ".join(value.split("\n")) if "\n" not in shown.get((row, column), "") else value
        for row, values in enumerate(expected)
        for column, value in enumerate(values)
    }


def test_a_decimal_comma_is_not_the_delimiter(pages):
    page = pages("Item\tPrice\tTotal\nA\t1,5\t3,25\nB\t2,5\t4,75\n", "data.xls")[0]
    assert table_rows(page)[2, 2] == "4,75"


@pytest.mark.parametrize(
    ("encoding", "text"),
    [
        ("cp1252", "Name,City\nJosé,Málaga\n"),
        ("cp1252", "Item,Desc\nA1,10 – 20 “best” quality’s £5\n"),
        ("cp1252", "x,£100\n"),
        ("cp1250", "Nazwa;Cena\nŁódź żółty płaszcz, część zamienna;12\n"),
        ("cp1251", "Товар;Цена\nКреветки;12\n"),
        ("cp1253", "Προϊόν;Τιμή\nΓαρίδες κατεψυγμένες;12\n"),
        ("cp1254", "Ürün;Fiyat\nDondurulmuş karides, kırmızı gömlek, Işık İzmir;12\n"),
        ("cp1256", "الصنف;السعر\nفاتورة تجارية;12\n"),
        ("gb18030", "商品,价格\n冷冻虾,12\n棉质衬衫,14\n"),
        ("big5", "商品,價格\n冷凍蝦,12\n棉質襯衫,14\n"),
        ("cp932", "品名,価格\n冷凍エビ,12\nシャツ,14\n"),
        ("cp949", "상품,가격\n냉동새우,12\n면셔츠,14\n"),
        ("utf-16-le", "Item,Qty\nমাছ,12\n"),
    ],
)
def test_old_encodings_are_recognised(encoding, text):
    assert decode(text.encode(encoding)) == text


def test_one_damaged_byte_does_not_garble_the_rest():
    text = "নাম,পরিমাণ\nচট্টগ্রাম,12\n" * 5
    assert decode(text.encode() + b"caf\xe9\n") == text + "café\n"


def test_numbers_in_text_files_stand_right_and_codes_left(pages):
    page = pages("1200.50,00123,8801712345678901,(5)\n", "data.csv")[0]
    sides = [e.style.align for e in of_type(page, "text")]
    assert sides == ["right", "left", "left", "right"]


def test_html_table(pages):
    page = pages(
        "<html><head><style>.h{background:#003366;color:#fff}</style></head><body><h2>Stock</h2>"
        "<table border=1><tr class=h><th>Item<th>Qty</tr><tr><td>00123<td align=right>5"
        "<tr><td colspan=2 style='text-align:center'><b>Bolt &amp; nut</b></table><p>End</p>",
        "report.xls",
    )[0]
    assert texts(page) == ["Stock", "Item", "Qty", "00123", "5", "Bolt & nut", "End"]
    assert element(page, "Item").style.color == "#ffffff" and element(page, "5").style.align == "right"
    assert element(page, "Bolt & nut").style.bold and element(page, "Bolt & nut").style.align == "center"
    assert next(c for c in page.layout.tables[0].cells if c.text == "Bolt & nut").column_span == 2
    assert [cell.text for cell in page.layout.tables[0].cells if cell.header] == ["Item", "Qty"]


def test_html_leaves_out_what_a_browser_hides(pages):
    page = pages(
        '<table><tr><td>a<span style="display:none">SECRET</span></td><td style="display:none">x</td>'
        '<td>b<input type="hidden" value="TOKEN"></td></tr><tr style="display:none"><td>gone</td></tr>'
        "<tfoot><tr><td>Total</td><td>3</td></tr></tfoot><tr><td>1</td><td>2</td></tr></table>",
        "hidden.xls",
    )[0]
    assert texts(page) == ["a", "b", "1", "2", "Total", "3"]


def test_html_in_the_encoding_it_declares(pages):
    body = "<table><tr><td>قطن</td></tr></table>"
    data = f'<html><head><meta charset="windows-1256"></head>{body}</html>'.encode("cp1256")
    assert texts(pages(data, "arabic.xls")[0]) == ["قطن"]


def test_html_sheet_name_is_unescaped(pages):
    name = "<x:ExcelWorksheet><x:Name>Rates &amp; Fees</x:Name></x:ExcelWorksheet>"
    page = pages(f"<html><xml>{name}</xml><table><tr><td>1</td></tr></table></html>", "named.xls")[0]
    assert page.layout.name == "Rates & Fees"


def test_mhtml_from_excel(pages):
    def part(name: str, kind: str, body: str) -> str:
        return f"--B\nContent-Location: file:///C:/x/{name}\nContent-Type: {kind}\n\n{body}\n"

    long = "Terms: payment by irrevocable letter of credit"
    page = pages(
        'MIME-Version: 1.0\nContent-Type: multipart/related; boundary="B"\n\n'
        + part("a.htm", "text/html", '<meta name="Excel Workbook Frameset"><x:Name>Invoice</x:Name><table></table>')
        + part("s.css", "text/css", ".xl1 {background:#0B5394; font-weight:700} td {white-space:nowrap}")
        + part("tabstrip.htm", "text/html", "<table><tr><td>Invoice</td></tr></table>")
        + part(
            "sheet001.htm",
            "text/html",
            f"<table><col width=40><col width=80><tr><td class=xl1>No</td><td>1</td></tr>"
            f"<tr><td colspan=2 style='mso-ignore:colspan'>{long}</td></tr>"
            "<tr><td><table><tr><td></td></tr></table></td><td>x</td></tr></table>",
        )
        + "--B--\n",
        "archive.xls",
    )  # fmt: skip
    assert [p.layout.name for p in page] == ["Invoice"]
    assert texts(page[0]) == ["No", "1", long, "x"]
    assert element(page[0], "No").style.bold and of_type(page[0], "rect")[0].fill == "#0b5394"
    assert not element(page[0], long).wrap  # it runs over the empty cells beside it


# --- damaged and unsuitable files ----------------------------------------------------------------


def _zip(name: str, content: str = "x") -> bytes:
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w") as archive:
        archive.writestr(name, content)
    return buffer.getvalue()


OLE = b"\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1"


@pytest.mark.parametrize(
    ("content", "code"),
    [
        (b"", "empty_document"),
        (b" \r\n\r\n", "empty_document"),
        (b"PK\x03\x04 cut off", "damaged_file"),
        (_zip("word/document.xml"), "damaged_file"),
        (_zip("xl/workbook.xml", "<workbook><sheets>"), "damaged_file"),
        (_zip("xl/workbook.bin"), "damaged_file"),
        (OLE + b"\x01" * 4000, "damaged_file"),
        (OLE + bytes(600) + "EncryptedPackage".encode("utf-16-le") + bytes(900), "password_protected"),
        (bytes(range(256)) * 20, "damaged_file"),
        ('<html><meta name="Excel Workbook Frameset"></html>', "damaged_file"),
    ],
)
def test_unreadable_files_are_named(pages, content, code):
    with pytest.raises(ExtractionError) as error:
        pages(content, "file.xls")
    assert error.value.code == code


def test_damaged_parts_do_not_lose_the_rest(pages, tmp_path):
    book = workbook(["kept", 1])
    book.create_sheet("Cut")
    for row in range(200):
        book["Cut"].append([row, "text"])
    source: Path = tmp_path / "whole.xlsx"
    book.save(source)
    buffer = io.BytesIO()
    with zipfile.ZipFile(source) as old, zipfile.ZipFile(buffer, "w") as new:
        for name in old.namelist():
            data = old.read(name)
            damage = name in ("xl/worksheets/sheet2.xml", "xl/styles.xml")
            new.writestr(name, data[: len(data) // 2] if damage else data)
    whole, cut = pages(buffer.getvalue())
    assert texts(whole) == ["kept", "1"]
    assert len(texts(cut)) > 50 and any("damaged" in warning for warning in cut.layout.warnings)


def test_a_file_that_unpacks_to_too_much_is_refused(pages, monkeypatch):
    monkeypatch.setattr("app.extractors.spreadsheet.xlsx.MAX_SHEET_BYTES", 100)
    with pytest.raises(ExtractionError) as error:
        pages(workbook(["a"] * 50))
    assert error.value.code == "damaged_file"


@pytest.mark.parametrize(
    ("content", "expected"),
    [
        ("<table><![\x89f !x]><tr><td>a<![endif]></table>", ["a"]),
        (f'<?xml version="1.0"?><Workbook xmlns="urn:schemas-microsoft-com:office:spreadsheet" xmlns:s="urn:schemas-microsoft-com:office:spreadsheet"><Worksheet s:Name="S"><Table><Row><Cell><Data s:Type="Number">{"9" * 400}</Data></Cell><Cell><Data s:Type="String">b</Data></Cell></Row></Table></Worksheet></Workbook>', ["#NUM!", "b"]),
    ],
)  # fmt: skip
def test_malformed_content_never_fails(pages, content, expected):
    assert texts(pages(content, "odd.xls")[0]) == expected


def test_the_uploaded_file_is_not_left_open(pages, tmp_path):
    with pytest.raises(ExtractionError):
        pages(OLE + b"\x01" * 4000, "bad.xls")
    (tmp_path / "bad.xls").unlink()  # Windows refuses this while the file is open
