"""How the PDF extractor treats special fonts: false weights, letters made by a program, signs, barcodes."""

from collections.abc import Callable

import pytest
from reportlab.pdfbase import pdfmetrics
from reportlab.pdfbase.ttfonts import TTFont

from app.extractors.base import PageResult
from app.schemas.layout import ImageElement, TextElement
from tests.test_pdf import drawn, of_type, raw, stream, texts

__all__ = ["drawn", "raw"]  # Fixtures.

Raw = Callable[..., PageResult]


def with_fonts(**fonts: str) -> str:
    return f"/Resources<</Font<<{''.join(f'/{name} {font}' for name, font in fonts.items())}>>>>"


def named(name: str, *, stem: int = 80, flags: int = 4) -> str:
    return (
        f"<</Type/Font/Subtype/TrueType/BaseFont/{name}/FirstChar 65/LastChar 65/Widths[600]"
        f"/FontDescriptor<</Type/FontDescriptor/FontName/{name}/Flags {flags}/StemV {stem}/ItalicAngle 0"
        "/Ascent 859/Descent -140/CapHeight 683/FontBBox[-8 -145 1000 859]>>>>"
    )


HELVETICA = "<</Type/Font/Subtype/Type1/BaseFont/Helvetica>>"


@pytest.mark.parametrize(("stem", "bold"), [(80, False), (160, True), (367, False), (488, False)])
def test_only_a_possible_weight_makes_text_bold(raw: Raw, stem: int, bold: bool) -> None:
    result = raw("BT /F1 12 Tf 50 200 Td (Invoice) Tj ET", page=with_fonts(F1=named("SimSun", stem=stem)))
    (text,) = of_type(result, TextElement)
    assert text.style.bold is bold


@pytest.mark.parametrize(
    ("matrix", "italic"),
    [
        ("1 0 0 1", False),
        ("1 0 .25 1", True),
        ("0 1 -1 .25", True),  # Turned by 90 degrees.
        ("-1 0 -.25 -1", True),  # Upside down.
        ("0 1 -1 0", False),
        ("1 0 -.25 1", False),  # Leans to the left.
        ("1 0 1 1", False),  # Distorted by a design, not slanted.
        ("-1 0 .25 1", False),  # Mirrored.
    ],
)
def test_letters_slanted_by_the_program_are_italic(raw: Raw, matrix: str, italic: bool) -> None:
    (text,) = of_type(raw(f"BT /F1 12 Tf {matrix} 200 150 Tm (Terms) Tj ET"), TextElement)
    assert (text.style.italic, text.style.bold) == (italic, False)


def test_slanted_and_upright_text_of_one_font_stay_apart(raw: Raw) -> None:
    result = raw("BT /F1 12 Tf 1 0 .2 1 50 200 Tm (Slanted) Tj 1 0 0 1 100 200 Tm (Upright) Tj ET")
    assert [(t.text, t.style.italic) for t in of_type(result, TextElement)] == [
        ("Slanted", True),
        ("Upright", False),
    ]


UNICODE_MAP = "1 beginbfrange <41> <45> <0041> endbfrange"
# Advance width and ink of three letters of Helvetica.
LETTERS = {"A": (667, 0, 0, 668, 718), "B": (667, 74, 0, 627, 718), "E": (667, 86, 0, 616, 718)}


def nameless(letters: str, *, growth: int, wider: int = 0) -> str:
    """A Type 3 font as browsers write it for letters they changed themselves."""
    first, last = min(map(ord, letters)), max(map(ord, letters))
    glyphs, widths = "", []
    for code in range(first, last + 1):
        advance, x0, y0, x1, y1 = LETTERS.get(chr(code), (0, 0, 0, 0, 0))
        x0, y0, x1, y1 = x0 - growth, y0 - growth, x1 + growth, y1 + growth
        widths.append(advance + wider)
        if chr(code) in letters:
            glyphs += f"/{chr(code)} {30 + code} 0 R"
    return (
        f"<</Type/Font/Subtype/Type3/FontBBox[-50 -50 1000 1000]/FontMatrix[.001 0 0 .001 0 0]"
        f"/CharProcs<<{glyphs}>>/Encoding<</Type/Encoding/Differences[{first}"
        f"{''.join(f'/{chr(code)}' for code in range(first, last + 1))}]>>"
        f"/ToUnicode 20 0 R/FirstChar {first}/LastChar {last}/Widths[{' '.join(map(str, widths))}]>>"
    )


def shapes(growth: int, wider: int = 0) -> dict[int, str]:
    return {
        30 + ord(letter): stream(
            f"{advance + wider} 0 {x0 - growth} {y0 - growth} {x1 + growth} {y1 + growth} d1 "
            f"{x0 - growth} {y0 - growth} {x1 - x0 + 2 * growth} {y1 - y0 + 2 * growth} re f"
        )
        for letter, (advance, x0, y0, x1, y1) in LETTERS.items()
    }


@pytest.mark.parametrize(("growth", "wider", "bold"), [(18, 0, True), (0, 0, False), (18, 40, False)])
def test_letters_thickened_by_the_program_are_bold(raw: Raw, growth: int, wider: int, bold: bool) -> None:
    font = nameless("ABE", growth=growth, wider=wider)
    content = "BT /F1 12 Tf 50 200 Td (ABE) Tj /T3 12 Tf 0 -40 Td (EBA) Tj ET"
    fonts = with_fonts(F1=HELVETICA, T3=font)
    result = raw(content, page=fonts, unicode_map=UNICODE_MAP, more=shapes(growth, wider))
    plain, thick = of_type(result, TextElement)
    assert not plain.style.bold
    assert thick.style.bold is bold
    assert (thick.style.font_family == plain.style.font_family) is bold


def test_a_word_joins_the_parts_of_a_thickened_font(raw: Raw) -> None:
    fonts = with_fonts(F1=HELVETICA, T3=nameless("AB", growth=18), T4=nameless("E", growth=18))
    content = "BT /F1 12 Tf 50 200 Td (AB) Tj /T3 12 Tf 0 -40 Td (AB) Tj /T4 12 Tf (E) Tj ET"
    result = raw(content, page=fonts, unicode_map=UNICODE_MAP, more=shapes(18))
    _, thick = of_type(result, TextElement)
    assert (thick.text, thick.style.bold) == ("ABE", True)


@pytest.mark.parametrize(
    ("font", "typed", "signs"),
    [
        ("Wingdings2", "P", "\u2713"),
        ("Wingdings2", "R", "\u2611"),
        ("Wingdings2", "S", "\u2612"),
        ("Wingdings2", "\\243", "\u25a1"),
        ("Wingdings3", "g", "\u2192"),
        ("Webdings", "a", "\u2713"),
        ("ABCDEF+Webdings", "c", "\u25a1"),
        ("Wingdings-Regular", "\\374", "\u2713"),
    ],
)
def test_signs_are_not_read_as_letters(raw: Raw, font: str, typed: str, signs: str) -> None:
    result = raw(f"BT /F1 12 Tf 50 200 Td ({typed}) Tj ET", page=with_fonts(F1=named(font, stem=200)))
    (text,) = of_type(result, TextElement)
    assert (text.text, text.style.bold) == (signs, False)


def test_an_unknown_sign_becomes_a_picture(raw: Raw) -> None:
    result = raw("BT /F1 12 Tf 50 200 Td (!) Tj ET", page=with_fonts(F1=named("Webdings")))
    assert (texts(result), len(of_type(result, ImageElement))) == ([], 1)


def barcode_font(name: str) -> str:
    font = TTFont(name, "Vera.ttf")  # Comes with reportlab. Only the name matters here.
    font.face.name = font.face.familyName = name.encode()
    pdfmetrics.registerFont(font)
    return name


@pytest.mark.parametrize(
    ("font", "typed", "says"),
    [
        ("Free3of9", "*DO-2026-004517*", "DO-2026-004517"),
        ("IDAutomationHC39M", "*MSKU1234567*", "MSKU1234567"),
        ("LibreBarcodeEAN13Text", "4006381333931", "4006381333931"),
        ("Code128", "\u00ccPJJ123CW\u00ce", "PJJ123C"),
        ("Code-128", "\u00cd,Br\u00ce", "1234"),
        ("Code128", "\u00ccPJJ123CX\u00ce", "\u00ccPJJ123CX\u00ce"),  # Its check digit is wrong.
    ],
)
def test_a_barcode_font_becomes_a_picture_of_its_bars(drawn: Raw, font: str, typed: str, says: str) -> None:
    def draw(page) -> None:
        page.drawString(40, 250, "Delivery order")
        page.setFont(barcode_font(font), 24)
        page.drawString(40, 200, typed)

    result = drawn(draw)
    (image,) = of_type(result, ImageElement)
    assert (image.kind, image.text, texts(result)) == ("barcode", says, ["Delivery order"])
    assert not result.regions
    assert not result.needs_vision


@pytest.mark.parametrize("font", ["AngsanaUPC", "SourceCodePro", "Code2000", "OCRB"])
def test_other_fonts_are_not_barcodes(drawn: Raw, font: str) -> None:
    def draw(page) -> None:
        page.setFont(barcode_font(font), 12)
        page.drawString(40, 200, "Invoice 128")

    assert texts(drawn(draw)) == ["Invoice 128"]
