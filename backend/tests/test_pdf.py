"""The PDF extractor, checked against small PDFs that are built here."""

import errno
import io
import itertools
from collections.abc import Callable
from pathlib import Path

import numpy as np
import pypdfium2 as pdfium
import pytest
from PIL import Image
from reportlab.lib.colors import Color
from reportlab.lib.utils import ImageReader
from reportlab.pdfgen import canvas

from app.core.errors import ExtractionError
from app.extractors.base import ExtractContext, PageResult
from app.extractors.pdf import extract
from app.extractors.pdf_text import clean_font_name
from app.schemas.layout import ImageElement, LineElement, PathElement, RectElement, TextElement

SIZE = (400, 300)
Draw = Callable[[canvas.Canvas], None]


def read(path: Path, **options: object) -> list[PageResult]:
    work_dir = path.parent / "work"
    work_dir.mkdir(exist_ok=True)
    return list(extract(ExtractContext(source=path, work_dir=work_dir, **options)))


@pytest.fixture
def drawn(tmp_path: Path) -> Callable[..., PageResult]:
    """Draw one page with reportlab and read it."""

    def make(draw: Draw, **options: object) -> PageResult:
        path = tmp_path / "drawn.pdf"
        page = canvas.Canvas(str(path), pagesize=SIZE)
        page.setFont("Helvetica", 12)
        draw(page)
        page.save()
        return read(path, **options)[0]

    return make


RESOURCES = (
    "/Resources<</Font<</F1<</Type/Font/Subtype/Type1/BaseFont/Helvetica>>"
    "/F2<</Type/Font/Subtype/Type1/BaseFont/Helvetica-Bold>>"
    "/C1<</Type/Font/Subtype/Type1/BaseFont/Courier>>"
    "/U1<</Type/Font/Subtype/Type1/BaseFont/Helvetica/ToUnicode 20 0 R>>"
    "/MJ<</Type/Font/Subtype/Type1/BaseFont/SutonnyMJ>>>>"
    "/ExtGState<</Multiply<</BM/Multiply>>/Half<</ca .5>>>>"
    "/Properties<</Off 21 0 R>>/Pattern<</Fade 22 0 R/Tiles 23 0 R>>>>"
)


def stream(data: str, extra: str = "") -> str:
    return f"<<{extra}/Length {len(data)}>>\nstream\n{data}\nendstream"


@pytest.fixture
def raw(tmp_path: Path) -> Callable[..., PageResult]:
    """Build a one-page PDF from page content, for what reportlab cannot draw, and read it."""

    def make(content: str, *, unicode_map: str = "", page: str = "", more: dict | None = None) -> PageResult:
        objects = {
            1: "<</Type/Catalog/Pages 2 0 R/OCProperties<</OCGs[21 0 R]/D<</OFF[21 0 R]>>>>>>",
            2: f"<</Type/Pages/Kids[3 0 R]/Count 1/MediaBox[0 0 {SIZE[0]} {SIZE[1]}]>>",
            3: f"<</Type/Page/Parent 2 0 R/Contents 4 0 R{RESOURCES}{page}>>",
            4: stream(content),
            20: stream(
                "/CIDInit /ProcSet findresource begin 12 dict begin begincmap /CMapName /X def\n"
                "1 begincodespacerange <00> <FF> endcodespacerange\n"
                f"{unicode_map}\nendcmap end end"
            ),
            21: "<</Type/OCG/Name(Off)>>",
            22: "<</Type/Pattern/PatternType 2/Shading<</ShadingType 2/ColorSpace/DeviceRGB"
            "/Coords[50 0 150 0]/Function<</FunctionType 2/Domain[0 1]/C0[1 0 0]/C1[0 0 1]/N 1>>>>>>",
            23: stream(
                "1 0 0 rg 0 0 3 3 re f",
                "/Type/Pattern/PatternType 1/PaintType 1/TilingType 1/BBox[0 0 6 6]/XStep 6/YStep 6"
                "/Resources<<>>",
            ),
            **(more or {}),
        }
        data, offsets = b"%PDF-1.7\n", {}
        for number, body in objects.items():
            offsets[number] = len(data)
            data += f"{number} 0 obj\n{body}\nendobj\n".encode("latin-1")
        start, size = len(data), max(objects) + 1
        rows = (
            f"{offsets[n]:010d} 00000 n \n" if n in offsets else "0000000000 65535 f \n" for n in range(size)
        )
        data += f"xref\n0 {size}\n{''.join(rows)}trailer<</Size {size}/Root 1 0 R>>\n".encode()
        path = tmp_path / "raw.pdf"
        path.write_bytes(data + f"startxref\n{start}\n%%EOF".encode())
        return read(path)[0]

    return make


def of_type[T](result: PageResult, kind: type[T]) -> list[T]:
    return [element for element in result.layout.elements if isinstance(element, kind)]


def texts(result: PageResult) -> list[str]:
    return [element.text for element in of_type(result, TextElement)]


def picture(result: PageResult, root: Path) -> np.ndarray:
    assert result.image
    return np.asarray(Image.open(root / "work" / result.image.path).convert("RGB")).astype(int)


def noise(width: int, height: int) -> ImageReader:
    pixels = np.random.default_rng(1).integers(0, 255, (height, width, 3), dtype=np.uint8)
    return ImageReader(Image.fromarray(pixels))


# Geometry


@pytest.mark.parametrize("rotation", [0, 90, 180, 270])
def test_positions_match_the_picture_on_rotated_and_cropped_pages(tmp_path: Path, rotation: int) -> None:
    buffer = io.BytesIO()
    page = canvas.Canvas(buffer, pagesize=(500, 700))
    page.setFillColorRGB(1, 0, 0)
    page.rect(100.2, 300.4, 151.3, 80.6, fill=1, stroke=0)
    page.setFillColorRGB(0, 0, 0)
    page.setFont("Helvetica-Bold", 40)
    page.drawString(120, 500, "HHH")
    page.save()
    pdf = pdfium.PdfDocument(buffer.getvalue())
    pdf[0].set_rotation(rotation)
    pdf[0].set_mediabox(-13.3, -21.7, 500, 800)
    pdf[0].set_cropbox(30.5, 100.25, 480.1, 650.6)
    path = tmp_path / "turned.pdf"
    pdf.save(path)
    pdf.close()

    result = read(path, preview_dpi=288)[0]
    layout, pixels = result.layout, picture(result, tmp_path)
    expected = (449.6, 550.35) if rotation % 180 == 0 else (550.35, 449.6)
    assert (layout.width, layout.height) == pytest.approx(expected, abs=0.01)
    to_x, to_y = layout.width / pixels.shape[1], layout.height / pixels.shape[0]

    rows, columns = np.where((pixels[..., 0] > 128) & (pixels[..., 1] < 128))
    box = of_type(result, RectElement)[0].bbox
    seen = (columns.min() * to_x, rows.min() * to_y, (columns.max() + 1) * to_x, (rows.max() + 1) * to_y)
    assert (box.x, box.y, box.x + box.width, box.y + box.height) == pytest.approx(seen, abs=0.5)

    rows, columns = np.where(pixels.max(axis=2) < 128)
    text = of_type(result, TextElement)[0]
    assert text.rotation == rotation
    # The ink of capitals starts on the baseline, so its middle lies above the middle of the box.
    half_cap = 0.5 * 0.716 * 40
    offset = text.baseline - half_cap - text.bbox.height / 2
    dx, dy = {0: (0, 1), 90: (-1, 0), 180: (0, -1), 270: (1, 0)}[rotation]
    middle_x = text.bbox.x + text.bbox.width / 2 + dx * offset
    middle_y = text.bbox.y + text.bbox.height / 2 + dy * offset
    assert middle_x == pytest.approx((columns.min() + columns.max() + 1) / 2 * to_x, abs=0.5)
    assert middle_y == pytest.approx((rows.min() + rows.max() + 1) / 2 * to_y, abs=0.5)


def test_form_values_and_stamps_are_read_without_moving_the_page(raw) -> None:
    result = raw(
        "BT /F1 12 Tf 20 250 Td (HS code) Tj ET",
        page="/Annots[5 0 R 6 0 R]",
        more={
            1: "<</Type/Catalog/Pages 2 0 R/AcroForm<</NeedAppearances true/DA(/Helv 0 Tf 0 g)/DR<</Font<<"
            "/Helv<</Type/Font/Subtype/Type1/BaseFont/Helvetica>>>>>>/Fields[5 0 R]>>>>",
            5: "<</Type/Annot/Subtype/Widget/FT/Tx/T(a)/V(6205.20)/Rect[120 245 300 265]/F 4/DA(/Helv 12 Tf 0 g)>>",
            6: "<</Type/Annot/Subtype/Stamp/Rect[250 100 350 140]/F 4/AP<</N 7 0 R>>>>",
            7: stream(
                "0 0 1 RG 3 w 2 2 96 36 re S BT /F1 14 Tf 10 12 Td (PAID) Tj ET",
                f"/Type/XObject/Subtype/Form/BBox[0 0 100 40]{RESOURCES}",
            ),
        },
    )
    assert (result.layout.width, result.layout.height) == SIZE  # inherited size survives flattening
    found = {t.text: t.bbox for t in of_type(result, TextElement)}
    assert set(found) == {"HS code", "6205.20", "PAID"}
    assert 120 <= found["6205.20"].x <= 124
    assert found["PAID"].x == pytest.approx(260, abs=0.1)
    assert of_type(result, RectElement)[0].stroke == "#0000ff"


# Text


def test_label_and_value_are_separate_but_words_stay_together(drawn) -> None:
    def draw(page: canvas.Canvas) -> None:
        page.setFont("Helvetica-Bold", 10)
        page.drawString(20, 250, "Invoice No:")
        page.setFont("Helvetica", 10)
        page.drawString(80, 250, "INV-2026-1042")
        page.drawString(20, 200, "Quantity")
        page.drawString(120, 200, "Price")
        spaced = page.beginText(20, 150)
        spaced.setWordSpace(9)
        spaced.textOut("justified lines have wide but even gaps")
        page.drawText(spaced)
        heading = page.beginText(20, 100)
        heading.setWordSpace(0)  # would otherwise carry over from the line above
        heading.setCharSpace(6)
        heading.textOut("PACKING LIST")
        page.drawText(heading)

    result = drawn(draw)
    assert texts(result) == [
        "Invoice No:", "INV-2026-1042", "Quantity", "Price",
        "justified lines have wide but even gaps", "PACKING LIST",
    ]  # fmt: skip
    label, value = of_type(result, TextElement)[:2]
    assert label.style.bold
    assert not value.style.bold
    assert label.style.font_family == "Helvetica"
    assert label.bbox.width == pytest.approx(page_width("Invoice No:", "Helvetica-Bold", 10), abs=0.05)
    assert label.bbox.y + label.baseline == pytest.approx(50, abs=0.01)


def page_width(text: str, font: str, size: float) -> float:
    return canvas.Canvas(io.BytesIO()).stringWidth(text, font, size)


def test_a_word_is_not_split_where_a_ruling_passes(drawn) -> None:
    def draw(page: canvas.Canvas) -> None:
        page.setFont("Courier", 10)
        page.drawString(20, 200, "12345678")
        page.line(44, 190, 44, 215)

    assert texts(drawn(draw)) == ["12345678"]


def test_text_printed_twice_is_bold_and_appears_once(drawn) -> None:
    def draw(page: canvas.Canvas) -> None:
        page.drawString(20, 200, "TOTAL DUE")
        page.drawString(20.3, 200, "TOTAL DUE")
        page.drawString(20, 150, "plain")

    total, plain = of_type(drawn(draw), TextElement)
    assert (total.text, total.style.bold) == ("TOTAL DUE", True)
    assert not plain.style.bold


def test_special_characters(raw) -> None:
    result = raw(
        "BT /U1 20 Tf 20 250 Td (oAce) Tj 0 -50 Td (coBop) Tj 0 -50 Td (xCy) Tj 0 -50 Td (D) Tj ET",
        unicode_map="4 beginbfchar <41> <006600660069> <42> <00AD> <43> <00A0> <44> <D83DDE00> endbfchar",
    )
    assert texts(result) == ["office", "co-op", "x y", "\U0001f600"]


def test_right_to_left_text_is_in_typing_order(raw) -> None:
    # On paper, from left to right: 2 4 space C B A, where A is typed first.
    result = raw(
        "BT /U1 20 Tf 20 250 Td (24 CBA) Tj ET",
        unicode_map="3 beginbfchar <41> <0631> <42> <0642> <43> <0645> endbfchar",
    )
    assert texts(result) == ["\u0631\u0642\u0645 24"]


def test_a_date_after_arabic_runs_leftwards_like_the_letters(raw) -> None:
    # Typed as "<letter> 31-12-2026"; readers and browsers show 2026-12-31 to the left of the letter.
    result = raw(
        "BT /U1 20 Tf 20 250 Td (2026-12-31 A) Tj ET", unicode_map="1 beginbfchar <41> <0645> endbfchar"
    )
    assert texts(result) == ["\u0645 31-12-2026"]


def test_letters_joined_in_one_arabic_glyph_keep_their_order(raw) -> None:
    # "la ilah": the first glyph from the right stands for the two letters lam and alef.
    result = raw(
        "BT /U1 20 Tf 20 250 Td (DCB A) Tj ET",
        unicode_map="4 beginbfchar <41> <06440627> <42> <0625> <43> <0644> <44> <0647> endbfchar",
    )
    assert texts(result) == ["\u0644\u0627 \u0625\u0644\u0647"]


def test_a_gap_that_stands_for_a_space_becomes_exactly_one(raw) -> None:
    result = raw("BT /F1 12 Tf 20 200 Td [(W)80(A)70(VE)-278(two)-250(three)-200(four)] TJ ET")
    assert texts(result) == ["WAVE two three four"]


def test_a_space_drawn_as_its_own_object_is_kept_in_tight_text(raw) -> None:
    result = raw(
        "BT /F1 12 Tf 20 200 Td (Net) Tj ET BT /F1 12 Tf 38.7 200 Td ( ) Tj ET "
        "BT /F1 12 Tf 40 200 Td (weight) Tj ET BT /F1 12 Tf 74.7 200 Td (s) Tj ET"
    )
    assert texts(result) == ["Net weights"]


def test_a_wide_glyph_of_a_narrow_letter_adds_no_space(raw) -> None:
    # Small capitals: both glyphs are the letter "i". The font lists the narrow one, the page shows the wide one.
    result = raw(
        "BT /U1 20 Tf 20 200 Td (MnMnM) Tj ET", unicode_map="2 beginbfchar <6E> <0069> <69> <0069> endbfchar"
    )
    (text,) = of_type(result, TextElement)
    assert text.text == "MiMiM"
    assert text.bbox.width == pytest.approx(page_width("MnMnM", "Helvetica", 20), abs=0.1)


def test_a_glyph_from_another_font_does_not_split_a_word(raw) -> None:
    result = raw("BT /F1 12 Tf 20 200 Td (Al) Tj /C1 12 Tf (-) Tj /F1 12 Tf (Noor Textiles) Tj ET")
    (text,) = of_type(result, TextElement)
    assert (text.text, text.style.font_family) == ("Al-Noor Textiles", "Helvetica")


def test_letters_keep_their_order_on_an_upside_down_page(raw) -> None:
    # PDFium takes it for right-to-left text and swaps letters that are painted one by one.
    sentence, x, content = "Terms and conditions overleaf original", 20.0, ""
    for letter in sentence:
        content += f"BT /F1 9 Tf {x:.2f} 200 Td ({letter}) Tj ET "
        x += page_width(letter, "Helvetica", 9)
    (text,) = of_type(raw(content, page="/Rotate 180"), TextElement)
    assert (text.text, text.rotation) == (sentence, 180)


def test_a_lowered_character_painted_later_still_separates_the_text(raw) -> None:
    result = raw("BT /F1 12 Tf 20 200 Td [(H) -360 (O and more)] TJ /F1 7 Tf 8.8 -2 Td (2) Tj ET")
    assert texts(result) == ["H", "2", "O and more"]


def test_text_around_a_narrow_bold_character_is_not_joined(raw) -> None:
    result = raw("BT /F1 12 Tf 20 200 Td (Total) Tj /F2 12 Tf (:) Tj /F1 12 Tf (123) Tj ET")
    assert texts(result) == ["Total", ":", "123"]


def test_reading_order(raw) -> None:
    result = raw(
        "BT /F1 12 Tf 20 280 Td (Volume 25 m) Tj 5 Ts /F1 7 Tf (3) Tj 0 Ts /F1 12 Tf ( net) Tj ET "
        "BT /F1 9 Tf 20 240 Td (Total) Tj 100 0 Td (USD) Tj /F2 16 Tf 100 0 Td (99) Tj ET "
        "BT /F1 10 Tf 20 200 Td (-) Tj 25 0 Td (first) Tj -25 -14 Td (-) Tj 25 0 Td (second) Tj ET "
        "BT /F1 10 Tf 20 150 Td (Underlined) Tj ET 20 152 50 .5 re f"
    )
    assert texts(result) == [
        "Volume 25 m", "3", "net", "Total", "USD", "99", "-", "first", "-", "second", "Underlined",
    ]  # fmt: skip
    assert result.layout.elements[-1].type == "line"  # still painted on top of the text


def test_turned_text(drawn) -> None:
    def draw(page: canvas.Canvas) -> None:
        page.translate(100, 100)
        page.rotate(90)
        page.drawString(0, 0, "Form BL-7")

    text = of_type(drawn(draw), TextElement)[0]
    assert text.text == "Form BL-7"
    assert text.rotation == 270
    assert text.bbox.y + text.bbox.height / 2 == pytest.approx(200 - text.bbox.width / 2, abs=0.05)


@pytest.mark.parametrize(
    ("name", "expected"),
    [
        ("ABCDEF+Arial-BoldMT", ("Arial", True, False)),
        ("TimesNewRomanPS-BoldItalicMT", ("Times New Roman", True, True)),
        ("Arial,Bold", ("Arial", True, False)),
        ("Calibri-Light", ("Calibri Light", False, False)),
        ("CIDFont+F1", (None, False, False)),
        ("Helvetica-Oblique", ("Helvetica", False, True)),
    ],
)
def test_font_names(name: str, expected: tuple[str | None, bool, bool]) -> None:
    assert clean_font_name(name) == expected


# Letter and word spacing


def spacing(result: PageResult) -> list[tuple[float, float]]:
    """Letter and word spacing of every text."""
    return [(text.style.letter_spacing, text.style.word_spacing) for text in of_type(result, TextElement)]


@pytest.mark.parametrize(
    ("operators", "expected"),
    [
        ("4 Tc", (4, 0)),  # a spaced-out heading
        ("5 Tw", (0, 5)),  # a justified line
        ("2 Tc 5 Tw", (2, 5)),
        # The replica draws condensed letters at full width and then squeezes them, and the spacing with them.
        ("80 Tz 1 Tc", (1, 0)),
        ("80 Tz 5 Tw", (0, 5)),
    ],
)
def test_letter_and_word_spacing(raw, operators: str, expected: tuple[float, float]) -> None:
    result = raw(f"BT /F1 12 Tf {operators} 20 200 Td (goods in the hands of a bank) Tj ET")
    assert texts(result) == ["goods in the hands of a bank"]
    assert spacing(result) == [pytest.approx(expected, abs=0.01)]


def test_ordinary_text_gets_no_spacing(raw) -> None:
    lines = [
        "4 Tc (PACKING LIST) Tj",
        "0 Tc (Invoice INV-2026/1042 of 12.12.2026) Tj",
        "[(W)80(A)70(VE two)-278(three)] TJ",  # kerned, as the font of the replica does on its own
        "80 Tz (condensed letters without spacing) Tj",
    ]
    result = raw("BT /F1 12 Tf 20 260 Td " + " 0 -30 Td ".join(lines) + " ET")
    assert spacing(result) == [(4, 0), (0, 0), (0, 0), (0, 0)]


def test_a_space_that_the_file_leaves_out_counts_for_the_word_spacing(raw) -> None:
    result = raw("BT /F1 12 Tf 20 200 Td [(two)-600(hundred)-600(boxes)] TJ 0 -30 Td [(two)-278(more)] TJ ET")
    assert texts(result) == ["two hundred boxes", "two more"]
    assert spacing(result) == [(0, pytest.approx((0.6 - 0.278) * 12, abs=0.01)), (0, 0)]


def test_a_spaced_out_word_stands_apart_from_its_line(raw) -> None:
    result = raw("BT /F1 12 Tf 20 200 Td (Total ) Tj 4 Tc (AMOUNT) Tj 0 Tc ( due) Tj ET")
    assert texts(result) == ["Total", "AMOUNT", "due"]
    assert spacing(result) == [(0, 0), (4, 0), (0, 0)]


@pytest.mark.parametrize(
    ("letters", "expected"),
    [
        ("0061 0062 0063", 4),
        ("05D0 05D1 05DC", 4),  # Hebrew letters stand alone
        ("0633 0644 0645", 0),  # Arabic letters are joined
        ("09F3 09E7 09E8", 4),  # the taka sign and Bengali digits stand alone
    ],
)
def test_letters_that_are_joined_are_not_torn_apart(raw, letters: str, expected: float) -> None:
    pairs = " ".join(
        f"<{code}> <{letter}>" for code, letter in zip((41, 42, 43), letters.split(), strict=True)
    )
    result = raw(
        "BT /U1 12 Tf 4 Tc 20 200 Td (ABC CAB) Tj 0 Tc 6 Tw 0 -30 Td (ABC CAB) Tj ET",
        unicode_map=f"3 beginbfchar {pairs} endbfchar",
    )
    spaced, justified = spacing(result)
    assert (spaced[0], justified) == (expected, (0, 6))


def test_a_spaced_out_bengali_word_stays_a_picture(raw) -> None:
    english = "The carrier is not liable for loss or delay of the goods."
    result = raw(
        f"BT /F1 9 Tf 20 250 Td 2 Tc ({english}) Tj 0 -30 Td /U1 9 Tf (ABAB) Tj ET",
        unicode_map="2 beginbfchar <41> <0995> <42> <09BF> endbfchar",
    )
    assert (texts(result), spacing(result)) == ([english], [(2, 0)])
    assert len(of_type(result, ImageElement)) == 1


# Reading order of lists and columns


def read_columns(drawn: Callable[..., PageResult], *columns: tuple[float, str]) -> list[str]:
    """Read a page with columns of text. Each is an x position and lines, where a line can be empty."""
    lines = [(260 - 12 * row, x, text) for x, column in columns for row, text in enumerate(column.split("|"))]

    def draw(page: canvas.Canvas) -> None:
        page.setFont("Helvetica", 9)
        for y, x, text in sorted(lines):  # the order in the file is no help: from the bottom to the top
            page.drawString(x, y, text)

    return texts(drawn(draw))


def by_row(*columns: tuple[float, str]) -> list[str]:
    rows = itertools.zip_longest(*(column.split("|") for _, column in columns), fillvalue="")
    return [text for row in rows for text in row if text]


def by_column(*columns: tuple[float, str]) -> list[str]:
    return [text for _, column in columns for text in column.split("|") if text]


VALUES = "MSC Anna|Chittagong|Hamburg|CIF"


@pytest.mark.parametrize(
    ("labels", "values"),
    [
        ("Vessel:|Port of loading:|Port of discharge:|Terms:", VALUES),
        ("Vessel|Port of loading|Port of discharge|Terms", VALUES),
        ("Vessel|Port of loading|Port of discharge|Terms", ": " + VALUES.replace("|", "|: ")),
        (
            "Shipper:|||Consignee:||Vessel:",
            "ACME Ltd|12 Main Street|Dhaka 1212|XYZ GmbH|20457 Hamburg|MSC Anna",
        ),
        ("Vessel:|Notify party:|Port of loading:|Terms:", "MSC Anna||Chittagong|CIF"),
    ],
    ids=["colons", "no colons", "colons before the values", "values that wrap", "a missing value"],
)
def test_every_label_is_followed_by_its_value(drawn, labels: str, values: str) -> None:
    columns = (30, labels), (150, values)
    assert read_columns(drawn, *columns) == by_row(*columns)


def test_two_lists_side_by_side_are_read_one_after_the_other(drawn) -> None:
    left = (30, "Vessel:|Port of loading:|Terms:"), (120, "MSC Anna|Chittagong|CIF")
    right = (220, "Voyage:|Date:|Seal:"), (300, "124W|12 Dec 2026|BD4711")
    assert read_columns(drawn, *left, *right) == by_row(*left) + by_row(*right)


@pytest.mark.parametrize(
    ("gutter", "columns"),
    [
        (
            9,
            [
                "The carrier shall not be liable for loss|of or damage to the goods arising from|fire, unless "
                "caused by its actual fault.||Nor is it liable for perils of the sea,|act of God, act of war, or "
                "strikes.",
                "Claims for visible defects must be|made in writing within eight days.||Hidden defects must be "
                "notified within|eight days after their discovery, failing|which the goods are accepted.",
            ],
        ),
        (
            30,
            [
                "1. The carrier shall not be liable for|loss of or damage to the goods.||2. Payment is due within "
                "thirty days|after the date of the invoice.",
                "3. Defects must be notified in writing|within eight days after receipt.||4. The courts of "
                "Chittagong have sole|jurisdiction over all disputes.",
            ],
        ),
    ],
    ids=["newspaper", "terms and conditions"],
)
def test_text_in_columns_is_read_column_by_column(drawn, gutter: float, columns: list[str]) -> None:
    left, right = columns
    edge = 30 + max(page_width(line, "Helvetica", 9) for line in left.split("|"))
    placed = (30, left), (edge + gutter, right)
    assert read_columns(drawn, *placed) == by_column(*placed)


def test_addresses_side_by_side_stay_whole_above_a_list(drawn) -> None:
    addresses = (
        (30, "Shipper:|ACME Ltd|12 Main Street|Dhaka 1212"),
        (210, "Consignee:|XYZ GmbH|Hafenstrasse 5|20457 Hamburg"),
    )
    details = (30, "Vessel:|Port of loading:|Terms:"), (150, "MSC Anna|Chittagong|CIF")
    below = [(x, "||||||" + column) for x, column in details]
    assert read_columns(drawn, *addresses, *below) == by_column(*addresses) + by_row(*details)


# What can be seen


def test_hidden_text_does_not_reappear(drawn) -> None:
    def draw(page: canvas.Canvas) -> None:
        page.drawString(20, 250, "Secret account 9988")
        page.rect(18, 245, 150, 18, fill=1, stroke=0)
        page.drawString(20, 200, "Old price 100")
        page.setFillColorRGB(1, 1, 1)
        page.rect(18, 195, 150, 18, fill=1, stroke=0)
        page.drawString(20, 150, "white on white")
        page.setFillColorRGB(0, 0, 0)
        page.drawString(20, 200, "New price 250")
        page.drawString(20, 340, "above the page")
        invisible = page.beginText(20, 100)
        invisible.setTextRenderMode(3)
        invisible.textOut("invisible layer")
        page.drawText(invisible)

    assert texts(drawn(draw)) == ["New price 250"]


def test_text_cut_off_at_the_edge_of_its_cell_does_not_reappear(raw) -> None:
    # Excel clips long text where the next cell begins, and the next cell paints there.
    cell = "q {} 200 60 14 re W n BT /F1 10 Tf {} 203 Td ({}) Tj ET Q "
    result = raw(cell.format(20, 22, "Cotton shirts for men") + cell.format(80, 82, "MMMMMMM"))
    assert texts(result) == ["Cotton shirts", "MMMMMMM"]


def test_text_below_a_round_panel_does_not_reappear_under_new_text(raw) -> None:
    panel = (
        "1 g 40 205 m 40 235 40 235 50 235 c 170 235 l 180 235 180 235 180 225 c 180 190 l 40 190 l h f 0 g "
    )
    text = "BT /F1 12 Tf 50 205 Td ({}) Tj ET "
    result = raw(text.format("OLD PRICE 100") + panel + text.format("NEW PRICE 250"))
    assert texts(result) == ["NEW PRICE 250"]


def test_highlight_keeps_the_lines_below_it_visible(raw, tmp_path: Path) -> None:
    result = raw(
        "0 200 m 400 200 l S BT /F1 12 Tf 30 190 Td (Marked) Tj ET /Multiply gs 1 1 0 rg 10 170 200 60 re f"
    )
    assert texts(result) == ["Marked"]
    (marked,) = of_type(result, ImageElement)
    pixels = np.asarray(Image.open(tmp_path / "work" / result.assets[0].path).convert("RGB")).astype(int)
    line = pixels[round((100 - marked.bbox.y) / marked.bbox.height * len(pixels)), 50]
    assert line.max() < 100


def test_highlight_does_not_cover_its_text(raw) -> None:
    result = raw("BT /F1 20 Tf 50 250 Td (Marked) Tj ET /Multiply gs 1 1 0 rg 45 245 90 22 re f")
    rect, text = result.layout.elements
    assert (rect.type, rect.fill) == ("rect", "#ffff00")
    assert text.text == "Marked"


def test_a_layer_that_is_switched_off_is_left_out(raw) -> None:
    result = raw(
        "/OC /Off BDC 0 1 0 rg 100 100 50 50 re f BT /F1 12 Tf 100 160 Td (Hidden) Tj ET EMC "
        "BT /F1 12 Tf 20 20 Td (Shown) Tj ET"
    )
    assert [e.type for e in result.layout.elements] == ["text"]
    assert texts(result) == ["Shown"]


# Lines, boxes, shapes


def test_lines_and_boxes(drawn) -> None:
    def draw(page: canvas.Canvas) -> None:
        page.setStrokeColorRGB(1, 0, 0)
        page.setLineWidth(2)
        page.setDash(6, 4)
        page.line(20, 250, 200, 250)
        page.setDash(1, 2)
        page.setLineWidth(1)
        page.line(20, 240, 200, 240)
        page.setDash()
        page.setFillColorRGB(0, 0, 1)
        page.rect(20, 200, 180, 0.6, fill=1, stroke=0)
        page.rect(20, 100, 100, 50, fill=1, stroke=1)
        page.circle(300, 200, 30)

    result = drawn(draw)
    dashed, dotted, thin = of_type(result, LineElement)
    assert (dashed.x1, dashed.y1, dashed.x2, dashed.y2) == (20, 50, 200, 50)
    assert (dashed.width, dashed.color, dashed.style) == (2, "#ff0000", "dashed")
    assert dotted.style == "dotted"
    assert (thin.y1, thin.width, thin.color) == (99.7, 0.6, "#0000ff")
    box = of_type(result, RectElement)[0]
    assert (box.bbox.y, box.fill, box.stroke, box.stroke_width) == (150, "#0000ff", "#ff0000", 1)
    circle = of_type(result, PathElement)[0]
    assert "C" in circle.d
    assert (circle.fill, circle.stroke) == (None, "#ff0000")


def test_dash_patterns_are_exact(raw) -> None:
    shapes = "20 {0} m 220 {0} l S 240 {0} 60 30 re S 320 {0} m 330 {1} 350 {1} 360 {0} c S "
    dashed, solid = shapes.format(220, 260), shapes.format(20, 60)
    scaled = "10 60 m 110 60 l S 120 60 30 15 re S 160 60 m 165 80 175 80 180 60 c S"
    result = raw(f"[8 3 2 3] 0 d {dashed} q 2 0 0 2 0 0 cm [4 1.5 1 1.5] 0 d {scaled} Q [] 0 d {solid}")
    assert [element.type for element in result.layout.elements] == ["line", "rect", "path"] * 3
    assert [element.dash for element in result.layout.elements] == [[8, 3, 2, 3]] * 6 + [None] * 3


def test_dashes_stand_where_the_source_has_them(raw) -> None:
    result = raw(
        "2 w [8 4] 3 d 20 250 m 220 250 l S "  # begins 3 pt after the start of a dash
        "[.1 4] 0 d 1 J 20 200 m 220 200 l S "  # round dots: half a line width longer at both ends
        "[3 0] 0 d 0 J 20 150 m 220 150 l S"  # no gaps
    )
    assert [(line.x1, line.x2, line.style, line.dash) for line in of_type(result, LineElement)] == [
        (20, 25, "solid", None),
        (29, 220, "dashed", [8, 4]),
        (19, 221, "dotted", [2.1, 2]),
        (20, 220, "solid", None),
    ]


def test_see_through_lines_and_text_keep_their_own_colour(drawn) -> None:
    def draw(page: canvas.Canvas) -> None:
        page.grid([20, 120, 220], [180, 200, 220, 240])
        for row, column in itertools.product(range(3), range(2)):
            page.drawString(24 + 100 * column, 226 - 20 * row, f"r{row}c{column}")
        page.setStrokeColor(Color(1, 0, 0, alpha=0.5))
        page.line(20, 100, 220, 100)
        page.line(20, 20, 120, 80)
        page.translate(120, 200)
        page.rotate(30)
        page.setFillColor(Color(0.8, 0, 0, alpha=0.25))
        page.setFont("Helvetica-Bold", 40)
        page.drawCentredString(0, 0, "DRAFT COPY")

    result = drawn(draw)
    level, slanted = of_type(result, LineElement)[-2:]
    assert (level.y1, level.y2, level.color, level.opacity) == (200, 200, "#ff0000", 0.5)
    assert (slanted.y1, slanted.y2, slanted.color, slanted.opacity) == (280, 220, "#ff0000", 0.5)
    mark = result.layout.elements[-1]  # painted over the table
    assert isinstance(mark, TextElement)
    assert (mark.text, mark.rotation) == ("DRAFT COPY", 330)
    assert (mark.style.color, mark.style.opacity) == ("#cc0000", 0.25)
    (table,) = result.layout.tables
    assert [cell.text for cell in table.cells] == ["r0c0", "r0c1", "r1c0", "r1c1", "r2c0", "r2c1"]


def test_clip_and_nested_forms(drawn) -> None:
    def draw(page: canvas.Canvas) -> None:
        page.beginForm("inner")
        page.rect(0, 0, 30, 10, fill=1, stroke=0)
        page.drawString(0, 20, "inner")
        page.endForm()
        page.beginForm("outer")
        page.translate(10, 10)
        page.scale(2, 2)
        page.doForm("inner")
        page.endForm()
        page.saveState()
        page.translate(100, 100)
        page.doForm("outer")
        page.restoreState()
        clip = page.beginPath()
        clip.rect(200, 50, 40, 40)
        page.clipPath(clip, stroke=0)
        page.rect(180, 60, 200, 10, fill=1, stroke=0)
        page.rect(300, 60, 20, 20, fill=1, stroke=0)

    result = drawn(draw)
    nested, clipped = (e.bbox for e in of_type(result, RectElement))
    assert (nested.x, nested.y, nested.width, nested.height) == (110, 170, 60, 20)
    assert (clipped.x, clipped.width) == (200, 40)
    text = of_type(result, TextElement)[0]
    assert text.bbox.x == pytest.approx(110)
    assert text.bbox.y + text.baseline == pytest.approx(150, abs=0.01)


def test_a_row_of_dots_becomes_one_line(drawn) -> None:
    def draw(page: canvas.Canvas) -> None:
        for index in range(50):
            page.rect(20 + index * 2, 100, 0.8, 0.8, fill=1, stroke=0)

    (line,) = drawn(draw).layout.elements
    assert (line.type, line.style) == ("line", "dotted")
    assert (line.x1, line.x2) == (20, 118.8)


@pytest.mark.parametrize("pattern", ["Fade", "Tiles"])
def test_patterns_become_a_picture_without_the_text(raw, tmp_path: Path, pattern: str) -> None:
    result = raw(f"/Pattern cs /{pattern} scn 50 100 100 50 re f 0 g BT /F1 20 Tf 60 115 Td (Title) Tj ET")
    image, text = result.layout.elements
    assert isinstance(image, ImageElement)
    assert (image.bbox.x, image.bbox.width) == pytest.approx((50, 100), abs=0.4)
    assert text.text == "Title"
    pixels = np.asarray(Image.open(tmp_path / "work" / result.assets[0].path).convert("RGB"))
    assert pixels.max(axis=2).min() > 100  # no black letters in the picture


def test_a_drawing_with_too_many_shapes_becomes_a_picture(drawn) -> None:
    def draw(page: canvas.Canvas) -> None:
        path = page.beginPath()
        path.moveTo(50, 50)
        for index in range(5000):
            path.lineTo(50 + index % 200, 50 + (index * 7) % 150)
        page.drawPath(path)
        page.drawString(20, 270, "Site map")

    result = drawn(draw)
    assert [e.type for e in result.layout.elements] == ["image", "text"]


# Pictures


def test_pictures_keep_place_transparency_and_direction(drawn, tmp_path: Path) -> None:
    logo = Image.new("RGBA", (100, 50), (0, 0, 0, 0))
    logo.paste((255, 0, 0, 255), (0, 0, 50, 50))

    def draw(page: canvas.Canvas) -> None:
        page.drawImage(ImageReader(logo), 50, 100, 100, 50, mask="auto")
        page.saveState()
        page.translate(300, 100)
        page.scale(-1, 1)
        page.drawImage(ImageReader(logo), 0, 0, 100, 50, mask="auto")
        page.restoreState()
        page.drawImage(ImageReader(Image.new("RGB", (1, 1), "white")), 10, 10, 1, 1)
        page.drawImage(ImageReader(Image.new("RGB", (1, 1), "blue")), 20, 50, 300, 1)

    result = drawn(draw)
    first, second = of_type(result, ImageElement)
    assert (first.bbox.x, first.bbox.y, first.bbox.width, first.bbox.height) == (50, 150, 100, 50)
    assert second.bbox.x == 200
    files = {asset.id: tmp_path / "work" / asset.path for asset in result.assets}
    left, right = (Image.open(files[e.asset_id]).convert("RGBA") for e in (first, second))
    assert left.getpixel((10, 25)) == (255, 0, 0, 255)
    assert left.getpixel((90, 25))[3] == 0
    assert right.getpixel((10, 25))[3] == 0
    assert right.getpixel((90, 25)) == (255, 0, 0, 255)
    (rule,) = of_type(result, LineElement)
    assert (rule.color, rule.width) == ("#0000ff", 1)


def test_large_pictures_are_offered_for_reading(drawn) -> None:
    def draw(page: canvas.Canvas) -> None:
        page.drawImage(noise(600, 300), 50, 100, 200, 100)
        page.drawImage(noise(60, 60), 300, 100, 30, 30)
        page.drawString(20, 270, "A page with one large and one small picture on it")

    result = drawn(draw)
    large = of_type(result, ImageElement)[0]
    assert [region.element_id for region in result.regions] == [large.id]
    assert result.regions[0].asset_id == large.asset_id


# Pages for the AI model


def test_scan_with_hidden_text_layer_needs_vision(drawn, tmp_path: Path) -> None:
    def draw(page: canvas.Canvas) -> None:
        layer = page.beginText(20, 280)
        layer.setTextRenderMode(3)
        for _ in range(15):
            layer.textLine("hidden text layer of a scanner, long enough to count")
        page.drawText(layer)
        page.drawImage(noise(400, 300), 0, 0, *SIZE)

    result = drawn(draw)
    assert (result.needs_vision, result.vision_reason) == (True, "scanned")
    assert result.layout.elements == []
    assert result.layout.source == "vision"
    assert result.image
    assert result.image.mime_type == "image/jpeg"
    assert (result.image.width, result.image.height) == (1667, 1250)  # 300 dpi


def test_a_stretched_pixel_is_a_background_and_not_a_scan(drawn) -> None:
    def draw(page: canvas.Canvas) -> None:
        page.drawImage(ImageReader(Image.new("RGB", (1, 1), "ivory")), 0, 0, *SIZE)
        page.drawString(20, 200, "Certificate")

    result = drawn(draw)
    assert not result.needs_vision
    assert texts(result) == ["Certificate"]


def test_forced_vision(drawn) -> None:
    result = drawn(lambda page: page.drawString(20, 200, "Plain"), mode="vision")
    assert (result.vision_reason, result.layout.elements) == ("forced", [])


def test_unreadable_fonts_need_vision(raw) -> None:
    line = "BT /{} 12 Tf 20 {} Td (ABAB BABA ABAB) Tj ET "
    private = "2 beginbfchar <41> <E012> <42> <E013> endbfchar"
    bengali = "2 beginbfchar <41> <0995> <42> <09BF> endbfchar"
    assert raw(line.format("U1", 200), unicode_map=private).vision_reason == "broken_text_layer"
    assert raw(line.format("U1", 200), unicode_map=bengali).vision_reason == "complex_script"
    assert raw(line.format("MJ", 200)).vision_reason == "complex_script"


def test_a_few_bengali_words_become_a_picture_for_the_model(raw) -> None:
    english = "The carrier is not liable for loss or delay of the goods in transit. "
    result = raw(
        f"BT /F1 9 Tf 20 250 Td ({english}) Tj 0 -20 Td ({english}) Tj /U1 9 Tf 0 -20 Td (ABAB) Tj ET",
        unicode_map="2 beginbfchar <41> <0995> <42> <09BF> endbfchar",
    )
    assert not result.needs_vision
    assert texts(result) == [english.strip()] * 2
    (word,) = of_type(result, ImageElement)
    assert [region.element_id for region in result.regions] == [word.id]


def test_taka_sign_and_digits_stay_text(raw) -> None:
    result = raw(
        "BT /U1 12 Tf 20 200 Td (A BB) Tj ET", unicode_map="2 beginbfchar <41> <09F3> <42> <09E7> endbfchar"
    )
    assert texts(result) == ["\u09f3 \u09e7\u09e7"]


def test_outlined_text_needs_vision(drawn) -> None:
    def draw(page: canvas.Canvas) -> None:
        for index in range(60):
            path = page.beginPath()
            x, y = 20 + index % 20 * 8, 200 - index // 20 * 15
            path.moveTo(x, y)
            path.curveTo(x + 2, y + 9, x + 4, y + 9, x + 6, y)
            path.lineTo(x + 4, y)
            path.curveTo(x + 3, y + 6, x + 2, y + 6, x + 2, y)
            path.close()
            page.drawPath(path, fill=1, stroke=0)

    assert drawn(draw).vision_reason == "outlined_text"


# Tables


def test_ruled_table_with_merged_cell_and_open_corner(drawn) -> None:
    def draw(page: canvas.Canvas) -> None:
        page.rect(10, 10, 380, 280)  # a page border is not a table
        columns, rows = [20, 80, 140, 200], [250, 230, 210, 190]
        for y in rows:
            page.line(20 if y > 200 else 80, y, 200, y)
        for x in columns:
            page.line(x, 250 if x != 80 else 230, x, 190 if x > 20 else 210)
        page.setFont("Helvetica-Bold", 9)
        page.drawString(25, 236, "Goods and packing")
        page.drawString(145, 236, "Weight")
        page.setFont("Helvetica", 9)
        for x, y, text in [
            (25, 216, "Shirts"),
            (85, 216, "20"),
            (145, 216, "4.5"),
            (85, 196, "Total"),
            (145, 196, "9"),
        ]:
            page.drawString(x, y, text)

    result = drawn(draw)
    (table,) = result.layout.tables
    assert (table.row_count, table.column_count) == (3, 3)
    found = {(c.row, c.column): (c.text, c.column_span, c.header) for c in table.cells}
    assert found == {
        (0, 0): ("Goods and packing", 2, True),
        (0, 2): ("Weight", 1, True),
        (1, 0): ("Shirts", 1, False),
        (1, 1): ("20", 1, False),
        (1, 2): ("4.5", 1, False),
        (2, 1): ("Total", 1, False),
        (2, 2): ("9", 1, False),
    }
    by_id = {e.id: e for e in of_type(result, TextElement)}
    assert all(by_id[i].text in cell.text for cell in table.cells for i in cell.element_ids)


def test_a_table_printed_sideways_is_read_the_way_its_text_runs(drawn) -> None:
    def draw(page: canvas.Canvas) -> None:
        page.translate(300, 0)
        page.rotate(90)
        page.grid([20, 90, 150, 210], [220, 240, 260, 280])
        for row in range(3):
            for column in range(3):
                page.drawString([24, 94, 154][column], 266 - 20 * row, f"r{row}c{column}")

    result = drawn(draw)
    (table,) = result.layout.tables
    names = [f"r{row}c{column}" for row in range(3) for column in range(3)]
    assert [cell.text for cell in table.cells] == names
    assert [(cell.row, cell.column) for cell in table.cells] == [(int(n[1]), int(n[3])) for n in names]
    assert texts(result) == names


def test_raised_text_stays_on_its_line_in_a_cell(drawn) -> None:
    def draw(page: canvas.Canvas) -> None:
        page.grid([20, 100, 180], [200, 220, 240])
        for x, y in ((24, 226), (104, 226), (24, 206)):
            page.drawString(x, y, "Area")
        page.drawString(104, 206, "3 m")
        page.setFont("Helvetica", 6)
        page.drawString(124.1, 211, "2")

    (table,) = drawn(draw).layout.tables
    assert table.cells[-1].text == "3 m2"


@pytest.mark.parametrize("rotation", [0, 90])
def test_shading_inside_a_cell_adds_no_columns(raw, rotation: int) -> None:
    # Word paints the cell and, inside its margins, the paragraph.
    lines = "".join(f"20 {y} m 220 {y} l S " for y in (200, 220, 240))
    lines += "".join(f"{x} 200 m {x} 240 l S " for x in (20, 120, 220))
    fills = "".join(f"{x} {y} {w} {h} re f " for x, y, w, h in ((20, 220, 100, 20), (25.4, 220, 89.2, 20)))
    words = "".join(f"BT /F1 9 Tf {x} {y} Td ({x}-{y}) Tj ET " for x in (30, 130) for y in (206, 226))
    result = raw(f".8 g {fills}0 g {lines}{words}", page=f"/Rotate {rotation}")
    (table,) = result.layout.tables
    assert [cell.text for cell in table.cells] == ["30-226", "130-226", "30-206", "130-206"]


@pytest.mark.parametrize("rows", [4, 5])
def test_striped_table_includes_its_uncoloured_rows(drawn, rows: int) -> None:
    def draw(page: canvas.Canvas) -> None:
        for row in range(rows):
            for column in range(3):
                x, y = 20 + column * 100, 250 - row * 20
                if row % 2 == 0:
                    page.setFillColorRGB(0.8, 0.9, 1)
                    page.rect(x, y, 100, 20, fill=1, stroke=0)
                page.setFillColorRGB(0, 0, 0)
                page.drawString(x + 4, y + 6, f"r{row}c{column}")

    (table,) = drawn(draw).layout.tables
    assert (table.row_count, table.column_count) == (rows, 3)
    assert table.cells[-1].text == f"r{rows - 1}c2"


@pytest.mark.parametrize(
    "bordered", [(0, 2), (0,), ()], ids=["one row open", "two rows open", "no side border"]
)
def test_a_cell_without_a_side_border_keeps_its_text(drawn, bordered: tuple[int, ...]) -> None:
    # Excel leaves out the border that a long text crosses.
    remark = "keep away from heat and water, handle with care"

    def draw(page: canvas.Canvas) -> None:
        page.setFont("Helvetica", 9)
        for y in (180, 200, 220, 240):
            page.line(20, y, 220, y)
        for x in (20, 120):
            page.line(x, 180, x, 240)
        for row in bordered:
            page.line(220, 240 - 20 * row, 220, 220 - 20 * row)
        for row, text in enumerate(("Remarks", remark, "none")):
            page.drawString(24, 226 - 20 * row, f"C-{row}")
            page.drawString(124, 226 - 20 * row, text)
        page.drawString(250, 186, "beside the table")
        page.drawString(190, 170, "below the table")

    result = drawn(draw)
    (table,) = result.layout.tables
    assert [cell.text for cell in table.cells] == ["C-0", "Remarks", "C-1", remark, "C-2", "none"]
    ends = [cell.bbox.x + cell.bbox.width for cell in table.cells]
    assert ends == [120, 220] * 3  # not longer than the table
    assert texts(result)[:6] == [cell.text for cell in table.cells]


def test_a_text_that_only_ends_in_a_table_does_not_belong_to_it(drawn) -> None:
    def draw(page: canvas.Canvas) -> None:
        page.setFont("Helvetica", 9)
        for y in (180, 200, 220, 240):
            page.line(200, y, 380, y)
        for x in (290, 380):
            page.line(x, 180, x, 240)
        page.line(200, 220, 200, 240)
        for row, text in enumerate(("Weight", "4.5", "9")):
            page.drawString(294, 226 - 20 * row, text)
        page.drawString(204, 226, "Goods")
        page.drawRightString(286, 206, "cotton shirts for men and women")  # runs out to the left
        page.drawString(100, 186, "Sum of all goods and boxes")  # begins to the left of the table

    result = drawn(draw)
    (table,) = result.layout.tables
    found = {(cell.row, cell.column): cell.text for cell in table.cells}
    assert found == {
        (0, 0): "Goods",
        (0, 1): "Weight",
        (1, 0): "cotton shirts for men and women",
        (1, 1): "4.5",
        (2, 1): "9",
    }
    assert "Sum of all goods and boxes" in texts(result)


# Documents


def test_every_page_has_a_picture_and_an_empty_page_is_native(tmp_path: Path) -> None:
    path = tmp_path / "two.pdf"
    page = canvas.Canvas(str(path), pagesize=SIZE)
    page.drawString(20, 200, "First")
    page.showPage()
    page.showPage()
    page.save()
    first, second = read(path)
    assert (first.total_pages, first.layout.page_number, second.layout.page_number) == (2, 1, 2)
    assert (second.needs_vision, second.layout.elements) == (False, [])
    for result, name in ((first, "pages/page-0001.png"), (second, "pages/page-0002.png")):
        assert result.image
        assert (result.image.path, result.image.width, result.image.height) == (name, 800, 600)


def test_large_pages_stay_inside_the_limits_of_the_model(tmp_path: Path) -> None:
    path = tmp_path / "poster.pdf"
    page = canvas.Canvas(str(path), pagesize=(5000, 3000))
    page.showPage()
    page.save()
    image = read(path, mode="vision")[0].image
    assert image
    assert -(-image.width // 32) * -(-image.height // 32) <= 10_000
    assert max(image.width, image.height) <= 8_000


def test_errors_say_what_is_wrong(tmp_path: Path) -> None:
    def code(data: bytes, **options: object) -> str:
        path = tmp_path / "bad.pdf"
        path.write_bytes(data)
        with pytest.raises(ExtractionError) as caught:
            read(path, **options)
        return caught.value.code

    def document(pages: int, **options: object) -> bytes:
        buffer = io.BytesIO()
        page = canvas.Canvas(buffer, **options)
        for _ in range(pages):
            page.drawString(20, 200, "x")
            page.showPage()
        page.save()
        return buffer.getvalue()

    assert code(b"") == "damaged_file"
    assert code(b"%PDF-1.7 nothing here") == "damaged_file"
    assert code(document(1, encrypt="secret")) == "password_protected"
    assert code(document(3), max_pages=2) == "too_many_pages"
    assert code(document(0)) == "empty_document"


def test_one_bad_page_does_not_stop_the_document(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    path = tmp_path / "pages.pdf"
    page = canvas.Canvas(str(path), pagesize=SIZE)
    for name in ("one", "two"):
        page.drawString(20, 200, name)
        page.showPage()
    page.save()
    calls = []

    def fail_once(*_: object) -> list:
        calls.append(1)
        if len(calls) == 1:
            raise ValueError("broken")
        return []

    monkeypatch.setattr("app.extractors.pdf.find_grids", fail_once)
    first, second = read(path)
    assert (first.needs_vision, first.vision_reason) == (True, "unreadable_text_layer")
    assert first.layout.elements == []
    assert texts(second) == ["two"]


def test_a_damaged_page_is_reported_and_the_others_are_read(raw, tmp_path: Path) -> None:
    # The file lists two pages that it does not hold.
    raw(
        "BT /F1 12 Tf 20 200 Td (Good) Tj ET",
        more={2: "<</Type/Pages/Kids[30 0 R 3 0 R 31 0 R]/Count 3/MediaBox[0 0 400 300]>>"},
    )
    first, second, third = read(tmp_path / "raw.pdf")
    for number, damaged in ((1, first), (3, third)):
        assert damaged.error
        assert damaged.error.code == "damaged_page"
        assert (damaged.layout.page_number, damaged.layout.elements, damaged.image) == (number, [], None)
        assert not damaged.needs_vision
    assert (texts(second), second.error, second.total_pages) == (["Good"], None, 3)


def test_only_what_is_wrong_with_the_page_is_blamed_on_it(drawn, monkeypatch) -> None:
    def read_with(error: Exception) -> PageResult:
        def fail(*_: object) -> None:
            raise error

        monkeypatch.setattr("app.extractors.pdf.find_grids", fail)
        return drawn(lambda page: page.drawString(20, 200, "Good"))

    # Pillow says this about a damaged picture. It has no errno, unlike the errors of the system.
    result = read_with(OSError("broken data stream when reading image file"))
    assert (result.vision_reason, result.error) == ("unreadable_text_layer", None)
    for error in (OSError(errno.ENOSPC, "No space left on device"), MemoryError()):
        with pytest.raises(type(error)) as caught:
            read_with(error)
        assert caught.value is error


def test_gradient_band_keeps_its_white_title(drawn) -> None:
    def draw(page: canvas.Canvas) -> None:
        band = page.beginPath()
        band.rect(0, 240, 400, 60)
        page.saveState()
        page.clipPath(band, stroke=0)
        page.linearGradient(0, 240, 400, 240, (Color(0.1, 0.2, 0.4), Color(0.3, 0.6, 0.9)))
        page.restoreState()
        page.setFillColorRGB(1, 1, 1)
        page.drawString(20, 265, "Freight Ltd")

    image, text = drawn(draw).layout.elements
    assert (image.type, image.bbox.y, image.bbox.height) == ("image", 0, pytest.approx(60, abs=0.4))
    assert (text.text, text.style.color, text.region) == ("Freight Ltd", "#ffffff", "header")
