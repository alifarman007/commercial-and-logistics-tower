"""From readings and measurements to the page layout: ids, places, paint order, tables and fields."""

from dataclasses import replace

import numpy as np
import pytest

from app.export.fonts import text_width
from app.extractors.base import VisionRegion
from app.schemas.layout import BBox, ImageElement, PageLayout, TextElement, TextStyle
from app.vision.assemble import build_fields, build_page, build_region, build_tables, join_texts
from app.vision.image_analysis import Fill, Rule
from app.vision.prompts import ReadField, ReadTable
from tests.scans import entry, picture, placement, scan_of

COLUMNS = {1: (40, 60), 2: (100, 300), 3: (400, 440), 4: (500, 580)}
ROWS = [
    ("Item", "Description", "Qty", "Amount"),
    ("1", "Cotton T-shirts", "1,200", "3,540.00"),
    ("2", "Denim trousers", "450", "4,117.50"),
    ("3", "Knitted sweaters", "300", "2,985.00"),
    ("4", "Leather belts", "80", "396.80"),
]


def table_lines():
    return [
        entry(
            4 * row + column, (x0, 100 + 40 * row, x1, 120 + 40 * row), text,
            cell=f"1.{row + 1}.{column}", style="regular" if row else "bold",
        )
        for row, cells in enumerate(ROWS)
        for (column, (x0, x1)), text in zip(COLUMNS.items(), cells, strict=True)
    ]  # fmt: skip


def base(**changes) -> PageLayout:
    return PageLayout(**({"page_number": 1, "width": 384, "height": 480} | changes))


def test_page_layout_uses_points_and_keeps_references(tmp_path):
    scan = scan_of(
        *table_lines(),
        entry(50, (40, 20, 160, 40), "Invoice No:"),
        entry(51, (180, 20, 260, 40), "INV-7", unsure=True),
        fields=[{"key": "Invoice Number!", "label_ids": [50], "value_ids": [51, 51, 777]}],
        language="bn",
        document_type="invoice",
    )
    layout, assets = build_page(scan, base(name="A", warnings=["from the file"]), 0.48, tmp_path)
    assert (layout.width, layout.height, assets) == (384, 480, [])
    assert (layout.source, layout.name, layout.language, layout.document_type) == (
        "vision",
        "A",
        "bn",
        "invoice",
    )
    assert layout.warnings == ["from the file"]

    texts = {e.id: e for e in layout.elements}
    value = texts["t51"]
    # 180..260 px are the ink. The letters I and 7 keep some room beside them.
    assert value.bbox.x == pytest.approx(86.4 - 9.6 * 0.093, abs=0.01)
    assert value.bbox.width == pytest.approx(38.4 + 9.6 * (0.093 + 0.045), abs=0.01)
    assert (value.bbox.y, value.bbox.height) == (pytest.approx(9.6), pytest.approx(9.6))
    assert (value.region, value.confidence) == ("header", 0.5)
    assert (texts["t1"].role, texts["t1"].region, texts["t1"].style.bold) == ("table_cell", "header", True)

    field = layout.fields[0]
    assert (field.key, field.label, field.value) == ("invoice_number", "Invoice No:", "INV-7")
    assert field.value_element_ids == ["t51"]
    assert field.confidence == 0.5

    table = layout.tables[0]
    assert (table.row_count, table.column_count) == (5, 4)
    assert [[c.text for c in table.cells if c.row == row] for row in range(5)] == [list(row) for row in ROWS]
    assert {c.row for c in table.cells if c.header} == {0}
    assert all(i in texts for cell in table.cells for i in cell.element_ids)


def test_box_of_a_narrow_digit_is_as_wide_as_the_digit_needs(tmp_path):
    """The ink of a "1" is half as wide as the digit. Drawn at the width of its ink, it is squeezed."""
    scan = scan_of(entry(1, (100, 100, 103, 114), "1"), entry(2, (300, 300, 303, 314), "1", angle=90))
    scan.lines[0].placement = replace(placement((100, 100, 105, 114)), font_size=20)
    scan.lines[1].placement = replace(placement((300, 300, 305, 314)), font_size=20)
    layout, _ = build_page(scan, base(), 1, tmp_path)
    upright, turned = layout.elements
    natural = text_width("1", 20)
    assert upright.bbox.width == pytest.approx(natural, rel=0.05)
    assert upright.bbox.x == pytest.approx(100 - 20 * 0.109)
    # Turned clockwise, the end of the line points down.
    middle = (turned.bbox.x + turned.bbox.width / 2, turned.bbox.y + turned.bbox.height / 2)
    assert turned.bbox.width == pytest.approx(natural, rel=0.05)
    assert middle == (pytest.approx(302.5), pytest.approx(307 + 20 * (0.183 - 0.109) / 2))


def test_uncertain_places_are_counted(tmp_path):
    scan = scan_of(entry(1, (0, 0, 50, 20), "a"), entry(2, (0, 30, 50, 50), "b"), lost=["b"])
    layout, _ = build_page(scan, base(), 0.48, tmp_path)
    assert layout.warnings == ["The exact place of 1 pieces of text is uncertain. They are marked."]
    assert [e.confidence for e in layout.elements] == [0.98, 0.3]


def test_paint_order(tmp_path):
    """Areas first, then a watermark, pictures, ruling lines, and the text on top of everything."""
    scan = scan_of(
        entry(1, (100, 400, 700, 560), "DRAFT", angle=315),
        entry(2, (300, 460, 420, 480), "Total USD"),
        entry(3, (300, 500, 420, 520), "11,039.30"),
        entry(4, (20, 20, 90, 40), "Invoice"),
        pictures=[picture((500, 20, 600, 120), text="ACME", description="A blue ship")],
    )
    scan.lines[0].placement = placement((100, 400, 700, 560))
    scan.pictures[0].box = (500, 20, 600, 120)
    scan.analysis.fills = [
        Fill(box=(0, 0, 800, 60), color="#1f4e79"),
        Fill(box=(510, 30, 590, 110), color="#ff0000"),  # a part of the logo
    ]
    scan.analysis.rules = [
        Rule(x1=0, y1=700, x2=800, y2=700, width=2, color="#000000"),
        Rule(x1=520, y1=90, x2=580, y2=90, width=2, color="#000000"),  # another part of it
    ]
    layout, assets = build_page(scan, base(), 0.5, tmp_path)
    assert [e.id for e in layout.elements] == ["r1", "t1", "i1", "l1", "t2", "t3", "t4"]
    logo = layout.elements[2]
    assert (logo.kind, logo.text, logo.description) == ("logo", "ACME", "A blue ship")
    assert (logo.asset_id, logo.bbox) == (assets[0].id, BBox(x=250, y=10, width=50, height=50))
    assert (tmp_path / assets[0].path).stat().st_size > 0
    line = layout.elements[3]
    assert (line.x2, line.y1, line.width, line.color) == (400, 350, 1, "#000000")


def test_text_on_a_picture_is_removed_from_its_cut_out(tmp_path):
    scan = scan_of(
        entry(1, (300, 420, 420, 440), "4,500.00"),
        entry(2, (20, 20, 90, 40), "Invoice"),
        pictures=[picture((280, 400, 480, 500), "stamp", "PAID")],
    )
    scan.pictures[0].box = (280, 400, 480, 500)
    build_page(scan, base(), 0.5, tmp_path)
    assert scan.analysis.erased == [(300, 420, 420, 440)]


def test_region_of_a_digital_page_is_replaced(tmp_path):
    scan = scan_of(*table_lines(), pictures=[picture((600, 700, 700, 800), "signature")])
    scan.pictures[0].box = (600, 700, 700, 800)
    region = VisionRegion(element_id="i7", asset_id="a7", bbox=BBox(x=100, y=200, width=400, height=250))
    elements, tables, assets = build_region(scan, region, 842, tmp_path)
    assert (elements[0].id, elements[0].bbox, elements[0].fill) == ("i7-paper", region.bbox, "#ffffff")
    assert all(e.id.startswith("i7-") for e in elements)
    assert tables[0].id == "i7-table1"
    assert elements[1].asset_id == assets[0].id
    first = next(e for e in elements if e.type == "text")
    assert (first.bbox.x, first.bbox.y) == (pytest.approx(120, abs=1), 225)
    assert (first.bbox.width, first.bbox.height) == (pytest.approx(10, abs=2), 5)
    assert first.region == "body"


def element(number, x, y, text, rotation=0, width=60, height=10) -> TextElement:
    return TextElement(
        id=f"t{number}",
        bbox=BBox(x=x, y=y, width=width, height=height),
        text=text,
        rotation=rotation,
        style=TextStyle(font_size=10),
    )


def test_join_texts_follows_the_page():
    address = [
        element(1, 0, 24, "Dhaka 1212"),
        element(2, 0, 0, "ACME Ltd"),
        element(3, 80, 13, "Road 7"),
        element(4, 0, 12, "House 5"),
    ]
    assert join_texts(address) == "ACME Ltd\nHouse 5 Road 7\nDhaka 1212"
    assert join_texts([]) == ""


def test_bounds_of_turned_text_are_where_it_is_seen():
    turned = element(1, 100, 200, "WEIGHT", rotation=270)
    assert turned.bounds == BBox(x=125, y=175, width=10, height=60)
    assert element(1, 1, 2, "x").bounds == BBox(x=1, y=2, width=60, height=10)
    field = build_fields([ReadField(key="w", label_ids=[], value_ids=[1])], {1: turned})[0]
    assert field.bbox == turned.bounds


def test_field_without_a_printed_value_is_left_out():
    fields = [
        ReadField(key="vessel", label_ids=[1], value_ids=[]),
        ReadField(key="???", label_ids=[9], value_ids=[2]),
    ]
    built = build_fields(fields, {1: element(1, 0, 0, "Vessel:"), 2: element(2, 80, 0, "EVER GIVEN")})
    assert [(f.id, f.key, f.label, f.value) for f in built] == [("f1", "field", None, "EVER GIVEN")]


@pytest.mark.parametrize(
    ("printed", "label", "value"),
    [
        ("Tel: +880 31-670145", "Tel:", "+880 31-670145"),
        ("তারিখ: ২৫ ডিসেম্বর", "তারিখ:", "২৫ ডিসেম্বর"),
        ("発行日：2026年12月25日", "発行日：", "2026年12月25日"),
        ("Terms: CIF Hamburg.\nPayment in 30 days", "Terms:", "CIF Hamburg.\nPayment in 30 days"),
        ("Tel: 670145\nFax: 670146", None, "Tel: 670145\nFax: 670146"),  # a block that belongs together
        ("ACME Ltd\nTel: 670145", None, "ACME Ltd\nTel: 670145"),
        ("https://example.com", None, "https://example.com"),
        ("17: 30", None, "17: 30"),
        ("Total:", None, "Total:"),
    ],
)
def test_label_and_value_in_one_piece_of_text(printed, label, value):
    texts = {n: element(n, 0, 20 * n, line) for n, line in enumerate(printed.split("\n"), start=1)}
    # The model can only point at the whole piece, sometimes as the label and the value.
    for label_ids in ([], [1]):
        field = build_fields([ReadField(key="x", label_ids=label_ids, value_ids=list(texts))], texts)[0]
        assert (field.label, field.value) == (label, value)
        assert (field.label_element_ids, field.value_element_ids) == ([], [e.id for e in texts.values()])


def test_words_of_a_picture_can_be_a_value():
    box = BBox(x=100, y=0, width=80, height=12)
    words = ImageElement(id="i1", bbox=box, asset_id="0" * 32, text="আমদানি পণ্য চালান")
    texts = {1: element(1, 0, 0, "Goods:"), 2: words}
    field = build_fields([ReadField(key="goods", label_ids=[1], value_ids=[2])], texts)[0]
    assert (field.label, field.value, field.bbox) == ("Goods:", "আমদানি পণ্য চালান", box)
    assert (field.value_element_ids, field.confidence) == (["i1"], None)


def test_tables_of_a_digital_page_from_rows_of_ids():
    texts = {
        number: element(number, 100 * column, 20 * row, text)
        for number, (row, column, text) in enumerate(
            [(0, 0, "Item"), (0, 1, "Amount"), (1, 0, "Bolts"), (1.6, 0, "M8, zinc"), (1, 1, "15.00")],
            start=1,
        )
    }
    table = build_tables([ReadTable(rows=["1|2", "3,4|5", "|77"])], texts)[0]
    assert (table.row_count, table.column_count) == (2, 2)
    assert [(c.row, c.column, c.text) for c in table.cells] == [
        (0, 0, "Item"), (0, 1, "Amount"), (1, 0, "Bolts\nM8, zinc"), (1, 1, "15.00"),
    ]  # fmt: skip
    assert table.bbox == BBox(x=0, y=0, width=160, height=42)
    assert build_tables([ReadTable(rows=["1|2|3"])], texts) == []


@pytest.mark.parametrize("kind", ["signature", "stamp", "logo"])
def test_only_ink_over_text_is_cut_out_transparent(tmp_path, kind):
    asked = []
    scan = scan_of(entry(1, (20, 20, 90, 40), "Invoice"), pictures=[picture((280, 400, 480, 500), kind)])

    def cut_out(box, erase=(), transparent=False):
        asked.append(transparent)
        return np.zeros((9, 9, 4), np.uint8)

    scan.analysis.cut_out = cut_out
    build_page(scan, base(), 0.5, tmp_path)
    assert asked == [kind != "logo"]
