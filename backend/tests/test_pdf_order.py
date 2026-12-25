"""Reading order of tables without lines, text in bitmap fonts, and letters on a background picture."""

from collections.abc import Callable
from pathlib import Path

import numpy as np
import pytest
from PIL import Image, ImageDraw
from reportlab.lib.utils import ImageReader
from reportlab.pdfgen import canvas

from app.extractors.base import ExtractContext, PageResult
from app.extractors.pdf import extract
from app.schemas.layout import TextElement

SIZE = (500, 400)
Draw = Callable[[canvas.Canvas], None]


@pytest.fixture
def drawn(tmp_path: Path) -> Callable[[Draw], PageResult]:
    """Draw one page and read it."""

    def make(draw: Draw) -> PageResult:
        path = tmp_path / "drawn.pdf"
        page = canvas.Canvas(str(path), pagesize=SIZE)
        page.setFont("Helvetica", 10)
        draw(page)
        page.save()
        return read(path, tmp_path)

    return make


def read(path: Path, work_dir: Path) -> PageResult:
    return next(iter(extract(ExtractContext(source=path, work_dir=work_dir))))


def texts(result: PageResult) -> list[TextElement]:
    return [element for element in result.layout.elements if isinstance(element, TextElement)]


def words(result: PageResult) -> list[str]:
    return " ".join(element.text for element in texts(result)).split()


# Tables without lines


def test_a_typed_report_is_read_line_by_line(drawn) -> None:
    lines = [
        "ACCOUNT NO : 0012-4455       CURRENCY : USD      PERIOD : DECEMBER",
        "-" * 70,
        "DATE        PARTICULARS         REF          DEBIT        BALANCE",
        "=" * 70,
        "01.12.2026  OPENING BALANCE                             1,250,000.00",
        "02.12.2026  TT TO NORDLICHT     TT/2217  48,250.00      1,201,750.00",
        "05.12.2026  RETIREMENT          LC/0077   9,120.50      1,192,629.50",
        "11.12.2026  SWIFT CHARGE        SW/991       25.00      1,192,604.50",
        "-" * 70,
        "TOTAL                                    57,395.50         98,400.00",
    ]

    def draw(page: canvas.Canvas) -> None:
        page.setFont("Courier", 8)
        for number, line in enumerate(lines):
            page.drawString(30, 350 - 11 * number, line)

    assert words(drawn(draw)) == " ".join(lines).split()


def draw_table(page: canvas.Canvas, rows: list[list[str]], top: float = 350) -> None:
    for number, row in enumerate(rows):
        for column, text in enumerate(row):
            if column < 2:
                page.drawString(30 + 50 * column, top - 10.5 * number, text)
            else:
                page.drawRightString(170 + 70 * column, top - 10.5 * number, text)


def test_a_dense_table_is_read_row_by_row(drawn) -> None:
    rows = [
        ["Code Account", "Opening Debit", "Opening Credit", "Period Debit", "Period Credit", "Closing Debit"],
        ["1010 Cash in hand", "1,250,000.00", "0.00", "18,455,120.75", "18,020,900.50", "1,684,220.25"],
        [
            "1120 City Bank Ltd.",
            "112,480,350.10",
            "98,230,450.00",
            "248,120,900.00",
            "239,870,115.35",
            "0.00",
        ],
        ["2010 Freight payable", "0.00", "45,220,100.00", "120,450,000.00", "131,220,455.90", "0.00"],
        ["2015 Customs duty payable", "0.00", "7,310,200.25", "11,000,000.00", "10,120,350.10", "0.00"],
    ]

    def draw(page: canvas.Canvas) -> None:
        page.setFont("Helvetica", 9)
        for number, row in enumerate(rows):
            y = 350 - 12.4 * number
            page.drawString(30, y, row[0])
            for right, text in zip((218, 286, 352, 418, 484), row[1:], strict=True):
                page.drawRightString(right, y, text)

    assert words(drawn(draw)) == " ".join(" ".join(row) for row in rows).split()


def test_a_cell_of_two_lines_stays_whole(drawn) -> None:
    rows = [
        ["Code", "Goods", "Pieces", "Price", "Amount"],
        ["1", "Cotton shirts for men,", "1,200", "4.50", "5,400.00"],
        ["", "HS code 6205.20", "", "", ""],
        ["2", "Denim trousers", "800", "7.25", "5,800.00"],
        ["3", "Leather belts", "100", "2.10", "210.00"],
    ]
    result = [element.text for element in texts(drawn(lambda page: draw_table(page, rows)))]
    assert result[result.index("HS code 6205.20") - 1] == "Cotton shirts for men,"
    assert result.index("4.50") > result.index("HS code 6205.20")


# Bitmap fonts


def bitmap_font_page(tmp_path: Path, matrix: str, text_matrix: str, *, known: bool) -> PageResult:
    """The word HHHHH in a font whose only glyph is a box of 60 by 60 dots."""
    glyph = "70 0 0 0 60 60 d1 0 0 60 60 re f"
    content = f"BT /T 1 Tf {text_matrix} 50 300 Tm (HHHHH) Tj ET"
    table = "begincmap 1 begincodespacerange <00> <FF> endcodespacerange 1 beginbfchar <48> <0048> endbfchar"
    dots = "0 0 60 60"
    objects = [
        "<</Type/Catalog/Pages 2 0 R>>",
        "<</Type/Pages/Kids[3 0 R]/Count 1/MediaBox[0 0 400 400]>>",
        "<</Type/Page/Parent 2 0 R/Contents 4 0 R/Resources<</Font<</T 5 0 R>>>>>>",
        f"<</Length {len(content)}>>stream\n{content}\nendstream",
        f"<</Type/Font/Subtype/Type3/FontBBox[{dots}]/FontMatrix[{matrix} 0 0]/FirstChar 72/LastChar 72"
        "/Widths[70]/Encoding<</Differences[72/box]>>/CharProcs<</box 6 0 R>>/Resources<<>>"
        f"{'/ToUnicode 7 0 R' if known else ''}>>",
        f"<</Length {len(glyph)}>>stream\n{glyph}\nendstream",
        f"<</Length {len(table)}>>stream\n{table}\nendstream",
    ]
    data = b"%PDF-1.4\n" + b"".join(f"{n} 0 obj\n{o}\nendobj\n".encode() for n, o in enumerate(objects, 1))
    path = tmp_path / "bitmap.pdf"
    path.write_bytes(data + b"trailer<</Size 8/Root 1 0 R>>\n%%EOF")
    return read(path, tmp_path)


@pytest.mark.parametrize(
    ("matrix", "text_matrix"),
    [("1 0 0 1", ".12 0 0 .12"), (".12 0 0 .12", "1 0 0 1"), ("1 0 0 1", "0 .12 -.12 0")],
)
def test_bitmap_fonts_have_the_size_of_their_ink(tmp_path: Path, matrix: str, text_matrix: str) -> None:
    result = bitmap_font_page(tmp_path, matrix, text_matrix, known=True)
    (text,) = texts(result)
    assert text.text == "HHHHH"
    assert text.style.font_size == pytest.approx(10, abs=0.2)  # Capitals 7.2 pt high.


def test_text_that_cannot_be_read_is_never_dropped_in_silence(tmp_path: Path, monkeypatch) -> None:
    assert bitmap_font_page(tmp_path, "1 0 0 1", ".12 0 0 .12", known=False).needs_vision
    monkeypatch.setattr("app.extractors.pdf_text.TextReader.read", lambda self: [])
    result = bitmap_font_page(tmp_path, "1 0 0 1", ".12 0 0 .12", known=True)
    assert (result.needs_vision, result.vision_reason) == (True, "unreadable_text_layer")


# Pictures behind the page


def paper(written: bool) -> ImageReader:
    """A pale pattern in a dark frame, with or without a scanned letter on it."""
    picture = Image.new("RGB", (1000, 800), "ivory")
    pen = ImageDraw.Draw(picture)
    for start in range(-800, 1000, 40):
        pen.line((start, 0, start + 800, 800), fill=(236, 228, 200), width=2)
    pen.rectangle((30, 30, 970, 770), outline=(140, 110, 30), width=8)
    if written:
        for number in range(12):
            pen.text((100, 100 + 40 * number), "Received in good order", fill=(90, 90, 90), font_size=20)
    noise = np.random.default_rng(1).integers(-3, 4, (800, 1000, 1))
    return ImageReader(Image.fromarray(np.clip(np.asarray(picture) + noise, 0, 255).astype(np.uint8)))


@pytest.mark.parametrize("written", [False, True])
def test_only_a_picture_without_writing_is_a_background(drawn, written: bool) -> None:
    def draw(page: canvas.Canvas) -> None:
        page.drawImage(paper(written), 0, 0, *SIZE)
        page.drawString(60, 330, "Certificate of origin No. DCCI/2026/11872")
        page.drawString(60, 300, "Consigned to Nordlicht GmbH, Hamburg")

    result = drawn(draw)
    assert result.needs_vision is written
    if not written:
        assert "DCCI/2026/11872" in words(result)
