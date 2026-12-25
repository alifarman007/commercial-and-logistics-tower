"""HTML and plain text made from page layouts."""

import re
from itertools import count

import pytest

from app.export import text as text_export
from app.export.fonts import font_category, text_width
from app.export.html import render_html, render_missing_page
from app.export.text import render_text
from app.schemas.layout import (
    BBox,
    ImageElement,
    LineElement,
    PageLayout,
    RectElement,
    TextElement,
    TextStyle,
)

_ids = count(1)


def text(x, y, value, size=10.0, *, width=None, rotation=0.0, **style) -> TextElement:
    width = text_width(value, size, bold=style.get("bold", False)) if width is None else width
    return TextElement(
        id=f"t{next(_ids)}",
        bbox=BBox(x=x, y=y, width=width, height=size * 1.15),
        text=value,
        rotation=rotation,
        style=TextStyle(font_size=size, **style),
    )


def cell(x, y, width, height, value, *, wrap=False, rotation=0.0, **style) -> TextElement:
    return TextElement(
        id=f"c{next(_ids)}",
        bbox=BBox(x=x, y=y, width=width, height=height),
        text=value,
        fit="box",
        wrap=wrap,
        rotation=rotation,
        style=TextStyle(font_size=10, **style),
    )


def picture(x, y, width, height, words=None, **values) -> ImageElement:
    box = BBox(x=x, y=y, width=width, height=height)
    return ImageElement(id=f"i{next(_ids)}", bbox=box, asset_id="0" * 32, text=words, **values)


def page(*elements, width=595.0, height=842.0, number=1) -> PageLayout:
    return PageLayout(page_number=number, width=width, height=height, elements=list(elements))


def lines_of(*elements, **size) -> list[str]:
    return [" ".join(line.split()) for line in render_text(page(*elements, **size)).splitlines() if line]


def html_of(*elements, load=lambda element: "data:,", **size) -> str:
    return render_html([page(*elements, **size)], title="Invoice", load_image=load)


# --- plain text ---------------------------------------------------------------------------------


@pytest.mark.parametrize("size", [24, 32, 40])
def test_title_does_not_tie_two_lines_together(size):
    for offset in range(int(size * 1.15) - 8):
        lines = lines_of(
            text(40, 40, "INVOICE", size),
            text(400, 40 + offset, "Invoice No:"),
            text(470, 40 + offset, "1042"),
            text(400, 52 + offset, "Date:"),
            text(470, 52 + offset, "12.12.2025"),
        )
        assert any(line.endswith("Invoice No: 1042") for line in lines), (offset, lines)
        assert any(line.endswith("Date: 12.12.2025") for line in lines), (offset, lines)


def test_inner_spaces_of_a_line_are_kept():
    row = "MSKU7654321                 18,000       2,250"
    assert render_text(page(text(20, 20, row))) == row


def test_small_print_keeps_its_word_spaces():
    source = text(40, 300, "Source:", 5)
    bank = text(40 + source.bbox.width + 1.4, 300, "World Bank, 2025", 5)
    body = [text(40, 40 + 30 * n, "Exports grew in every quarter", 28) for n in range(4)]
    assert lines_of(*body, source, bank)[-1] == "Source: World Bank, 2025"


def test_parts_of_one_word_stay_together():
    first = text(40, 40, "H", 12)
    second = text(40 + first.bbox.width, 43, "2", 8)
    third = text(40 + first.bbox.width + second.bbox.width, 40, "O", 12)
    assert lines_of(first, second, third) == ["H2O"]


def test_wrapped_cell_keeps_its_row_in_the_columns():
    head = [
        cell(x, 10, w, 15, name)
        for x, w, name in [(10, 120, "Description"), (130, 40, "Qty"), (170, 60, "Price")]
    ]
    row = [
        cell(10, 25, 120, 39, "Hexagon bolts M8 x 40 mm, grade 8.8, cartons of 100", wrap=True),
        cell(170, 25, 60, 39, "1.50", vertical_align="top"),
    ]
    lines = render_text(page(*head, *row)).splitlines()
    assert lines[1].startswith("Hexagon bolts M8")
    assert abs(lines[1].index("1.50") - lines[0].index("Price")) <= 1
    assert " ".join(" ".join(lines[1:]).replace("1.50", "").split()).endswith("cartons of 100")


def test_merged_cell_beside_several_rows():
    lines = lines_of(
        cell(10, 10, 80, 60, "Consignee"),
        cell(90, 30, 100, 20, "ACME Ltd"),
        cell(190, 30, 60, 20, "BIN 001"),
        cell(90, 50, 100, 20, "Dhaka"),
        cell(190, 50, 60, 20, "TIN 77"),
    )
    assert lines == ["Consignee ACME Ltd BIN 001", "Dhaka TIN 77"]


def test_right_aligned_numbers_end_in_one_column():
    amounts = ["5.00", "1,250.00", "12,345,678.90"]
    rows = [cell(200, 20 * n, 100, 20, value, align="right") for n, value in enumerate(amounts)]
    names = [cell(10, 20 * n, 190, 20, f"Item {n}") for n in range(3)]
    lines = render_text(page(*names, *rows)).splitlines()
    assert len({len(line) for line in lines}) == 1


def test_words_of_pictures_are_included():
    lines = lines_of(
        picture(40, 20, 160, 40, "OCEAN FREIGHT\nLTD"),
        text(40, 100, "Invoice No: 1042"),
        picture(400, 90, 100, 30, "RECEIVED 12 DEC 2025"),
    )
    assert lines == ["OCEAN FREIGHT", "LTD", "Invoice No: 1042 RECEIVED 12 DEC 2025"]


@pytest.mark.parametrize("rotation", [90, 270, 180, -90])
def test_turned_table_reads_like_an_upright_one(rotation):
    rows = [("Container", "Seal", "Gross kg"), ("MSKU1234567", "A12345", "24,500")]
    elements = []
    for r, row in enumerate(rows):
        for c, value in enumerate(row):
            # Place each cell upright around the origin, then turn the whole table about its centre.
            width = text_width(value, 10)
            x, y = -150 + c * 100 + width / 2, r * 20
            turn = rotation % 360
            cx, cy = {90: (-y, x), 180: (-x, -y), 270: (y, -x)}[turn]
            elements.append(
                text(300 + cx - width / 2, 400 + cy - 5.75, value, width=width, rotation=rotation)
            )
    upright = text(40, 40, "Annex to the bill of lading")
    assert lines_of(*elements, upright) == [
        "Annex to the bill of lading",
        "Container Seal Gross kg",
        "MSKU1234567 A12345 24,500",
    ]


def test_turned_header_cell_does_not_tear_its_row():
    lines = lines_of(
        cell(10, 10, 100, 40, "Item"),
        cell(100, 20, 40, 20, "Hazardous", rotation=270),
        cell(150, 10, 60, 40, "Qty"),
        cell(210, 10, 60, 40, "Price"),
    )
    assert lines == ["Item Qty Price", "Hazardous"]


def test_text_over_text_does_not_share_a_row():
    lines = lines_of(text(40, 40, "Payment due within 30 days"), text(60, 42, "PAID", 14))
    assert sorted(lines) == ["PAID", "Payment due within 30 days"]


def test_very_wide_row_does_not_compare_every_pair_of_cells(monkeypatch):
    collide, compared = text_export._collide, count()

    def counted(one, other):
        next(compared)
        return collide(one, other)

    monkeypatch.setattr(text_export, "_collide", counted)
    cells = [cell(60 * n, 10, 58, 14, f"C{n}") for n in range(2000)]
    assert lines_of(*cells, width=120_000) == [" ".join(f"C{n}" for n in range(2000))]
    assert next(compared) < 5000


def test_page_without_text():
    assert render_text(page(picture(0, 0, 10, 10), text(5, 5, "  ", width=4))) == ""


# --- HTML ---------------------------------------------------------------------------------------


def test_every_line_is_a_block_so_copied_fields_stay_apart():
    html = html_of(text(10, 10, "Qty"), text(60, 10, "Price"))
    blocks = re.findall(
        r'<div class="t" data-id="[^"]+" style="[^"]*"><div><svg[^>]*><text[^>]*>(\w+)<', html
    )
    assert blocks == ["Qty", "Price"]


def test_text_is_stretched_to_its_measured_width_including_spacing():
    html = html_of(text(10, 10, "TOTAL", width=80, letter_spacing=4, word_spacing=2.5, opacity=0.3))
    assert 'letter-spacing="4" word-spacing="2.5" textLength="84"' in html
    assert 'fill-opacity="0.3"' in html


def test_words_of_a_logo_can_be_selected_but_are_not_drawn():
    html = html_of(picture(10, 10, 100, 40, "ACME\nTrading"))
    assert re.findall(r'fill-opacity="0">(\w+)<', html) == ["ACME", "Trading"]


def test_shapes_share_a_drawing_until_one_covers_text():
    def box(x, y):
        return RectElement(id=f"r{next(_ids)}", bbox=BBox(x=x, y=y, width=90, height=18), fill="#ffffff")

    grid = [e for n in range(20) for e in (box(10, 20 * n), text(12, 20 * n + 3, f"Row {n}"))]
    assert html_of(*grid).count('viewBox="0 0 595 842"') == 1
    covered = html_of(text(12, 23, "Old price"), box(10, 20), text(12, 23, "New price"))
    assert covered.index("Old price") < covered.index("<rect") < covered.index("New price")


def test_drawing_that_covers_an_earlier_text_stays_above_it():
    stamp = picture(10, 20, 80, 30)
    html = html_of(
        LineElement(id="l1", x1=0, y1=5, x2=500, y2=5),
        text(12, 25, "Signed by"),
        LineElement(id="l2", x1=0, y1=300, x2=500, y2=300),
        stamp,
    )
    assert html.count('viewBox="0 0 595 842"') == 2
    assert html.index("Signed by") < html.index("<image")


def test_each_page_is_printed_on_its_own_sheet_size():
    pages = [page(text(1, 1, "a")), page(text(1, 1, "b"), width=1220, height=842, number=2)]
    html = render_html(pages, title="x", load_image=lambda element: None)
    assert "@page p1{size:595pt 842pt;margin:0}" in html
    assert "@page p2{size:1220pt 842pt;margin:0}" in html
    assert '.page[data-page="2"]{page:p2}' in html


def test_right_to_left_text_keeps_its_own_direction():
    html = html_of(text(10, 10, "رقم الفاتورة: INV-1042"), cell(10, 40, 100, 20, "شركة ABC للتجارة"))
    assert html.count("unicode-bidi:plaintext") == 2


def test_dashes_thin_lines_and_opacity():
    html = html_of(
        LineElement(id="a", x1=0, y1=0, x2=9, y2=0, width=1, dash=[6, 2, 1, 2], style="dashed"),
        LineElement(id="b", x1=0, y1=9, x2=9, y2=9, width=0.2, opacity=0.5),
    )
    assert 'stroke-dasharray="6 2 1 2"' in html
    assert 'stroke-width="0.25" class="thin" opacity="0.5"' in html


def test_markup_in_text_is_escaped():
    evil = '<script>alert(1)</script>"&'
    html = html_of(text(10, 10, evil), cell(10, 40, 90, 20, evil), picture(10, 80, 90, 20, evil))
    assert "<script" not in html
    assert html.count("&lt;script&gt;") == 3


def test_missing_page_keeps_its_place():
    html = render_missing_page(4, "Page 4 could not be read: <damaged>")
    assert 'data-page="4"' in html
    assert "&lt;damaged&gt;" in html


# --- fonts --------------------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("category", "names"),
    [
        ("sans-serif", ["Gotham Book", "AvenirLTStd-Book", "Century Gothic", "HelveticaNeueLTStd-Roman", ""]),
        ("serif", ["TimesNewRomanPSMT", "Bookman Old Style", "Book Antiqua", "ITCCenturyStd-Book", "SimSun"]),
        ("monospace", ["Courier New", "DejaVu Sans Mono", "OCR-B", "Letter Gothic"]),
        ("cursive", ["Monotype Corsiva", "Segoe Script", "Comic Sans MS"]),
    ],
)
def test_font_category(category, names):
    assert {name: font_category(name) for name in names} == dict.fromkeys(names, category)


@pytest.mark.parametrize(
    ("line", "category", "width"),
    [
        ("10–12", "sans-serif", 4 * 0.556 + 0.556),
        ("“Total”", "serif", 0.444 + 0.611 + 0.5 + 0.278 + 0.444 + 0.278 + 0.444),
        ("☐ Yes", "sans-serif", 0.861 + 0.278 + 0.667 + 0.556 + 0.5),
        ("১২,৫০০", "sans-serif", 0.515 + 0.668 + 0.278 + 0.747 + 2 * 0.651),
        ("a – b", "monospace", 5 * 0.6),
    ],
)
def test_width_of_a_line_with_special_characters(line, category, width):
    assert text_width(line, 10, category=category) == pytest.approx(10 * width, abs=0.01)
