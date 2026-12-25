"""How characters become texts: table lines, columns without lines, and one character per box."""

from collections.abc import Callable
from pathlib import Path

import pytest
from reportlab.lib.colors import white
from reportlab.pdfgen import canvas

from app.extractors.base import ExtractContext, PageResult
from app.extractors.pdf import extract
from app.schemas.layout import TextElement

Page = canvas.Canvas
LONG = "Meghna Textiles Ltd., Plot 14, Agrabad"


@pytest.fixture
def drawn(tmp_path: Path) -> Callable[[Callable[[Page], None]], PageResult]:
    def make(draw: Callable[[Page], None]) -> PageResult:
        path = tmp_path / "drawn.pdf"
        page = Page(str(path), pagesize=(400, 300))
        page.setFont("Helvetica", 10)
        draw(page)
        page.save()
        return next(iter(extract(ExtractContext(source=path, work_dir=tmp_path))))

    return make


def texts(result: PageResult) -> list[str]:
    return [element.text for element in result.layout.elements if isinstance(element, TextElement)]


def grid(page: Page) -> None:
    page.grid([20, 80, 140, 200, 260, 320], [200, 216, 232, 248])


def test_text_may_run_over_the_borders_of_empty_cells(drawn):
    def draw(page):
        grid(page)
        for y, name in ((237, "Shipper"), (221, "Vessel"), (205, "Date")):
            page.drawString(22, y, name)
        page.drawString(82, 237, LONG)
        page.drawRightString(318, 221, LONG)
        page.drawString(82, 205, "24.12.2026")
        page.drawString(142, 205, "Total")

    result = drawn(draw)
    assert texts(result).count(LONG) == 2
    cells = {(cell.row, cell.column): cell.text for cell in result.layout.tables[0].cells}
    assert cells[0, 1] == LONG
    assert cells[1, 4] == LONG
    assert (cells[2, 1], cells[2, 2]) == ("24.12.2026", "Total")


def test_words_drawn_one_by_one_stay_together_across_a_border(drawn):
    def draw(page):
        grid(page)
        x = 82
        for word in LONG.split():
            page.drawString(x, 237, word + " ")
            x += page.stringWidth(word + " ")

    assert LONG in texts(drawn(draw))


def test_a_border_through_the_last_letter_still_parts_two_cells(drawn):
    def draw(page):
        page.grid([20, 71, 140], [200, 216, 232, 248])
        for y, left, right in ((237, "24.12.2026", "Total"), (221, "Gross", "Net"), (205, "Item", "Pieces")):
            page.drawString(22, y, left)
            page.drawString(76, y, right)

    assert {"24.12.2026", "Total"} <= set(texts(drawn(draw)))


def test_lines_below_a_later_opaque_area_do_not_count(drawn):
    def draw(page):
        grid(page)
        page.setFillColor(white)
        page.rect(30, 190, 280, 70, stroke=0, fill=1)
        page.setFillGray(0)
        x = 40
        for word in LONG.split():  # The gaps are wide enough for a border to count.
            page.drawString(x, 221, word)
            x += page.stringWidth(word) + 4

    def visible(page):
        grid(page)
        page.drawString(76, 237, "left")
        page.drawString(76 + page.stringWidth("left") + 3, 237, "right")

    def aligned(page):
        page.line(97, 200, 97, 248)
        page.setFillColor(white)
        page.rect(30, 190, 280, 70, stroke=0, fill=1)
        page.setFillGray(0)
        page.drawString(76, 221, "Total")
        page.drawString(101, 221, "sum")

    assert LONG in texts(drawn(draw))
    assert "Total sum" in texts(drawn(aligned))
    assert "left right" in texts(drawn(visible))


def test_amounts_of_neighbouring_columns_are_not_one_text(drawn):
    def draw(page):
        page.drawRightString(150, 250, "7,606,478.68")
        page.drawString(151, 250, "59,880,201.45")
        page.drawString(151 + page.stringWidth("59,880,201.45") + 5, 250, "0.00")

    assert texts(drawn(draw)) == ["7,606,478.68", "59,880,201.45", "0.00"]


def test_columns_are_found_by_the_edges_that_lines_share(drawn):
    names = ("Nordlicht GmbH", "Van Dijk", "Harrods Office", "Aarhus Garn")

    def draw(page):
        start = 40 + max(map(page.stringWidth, names)) + 5
        for y, (name, city) in enumerate(
            zip(names, ("Hamburg", "Rotterdam", "London", "Aarhus"), strict=True)
        ):
            page.drawString(40, 250 - 14 * y, name)
            page.drawString(start, 250 - 14 * y, city)

    assert {*names, "Hamburg", "London"} <= set(texts(drawn(draw)))


@pytest.mark.parametrize("font", ["Helvetica", "Times-Roman"])
def test_justified_sentences_drawn_word_by_word_stay_whole(drawn, font):
    words = ["The", "goods", "are", "carried", "from", "the", "port", "of", "loading", "to", "the", "port", "of", "discharge", "at", "the", "risk", "of", "the", "shipper", "and", "the", "carrier", "is", "not", "liable", "for", "12.50", "or", "any", "loss", "of", "the", "goods"] * 4  # fmt: skip
    lines = [words[start : start + 11] for start in range(0, 121, 11)]

    def draw(page):
        page.setFont(font, 9)
        for number, line in enumerate(lines):
            gap = (300 - sum(page.stringWidth(word) for word in line)) / (len(line) - 1)
            x = 40.0
            for word in line:
                page.drawString(x, 270 - 11 * number, word)
                x += page.stringWidth(word) + min(gap, 6)

    assert texts(drawn(draw)) == [" ".join(line) for line in lines]


def test_check_boxes_part_the_options(drawn):
    def draw(page):
        x = 40
        for word in ("Service:", "FCL/FCL", "LCL/LCL", "Door"):
            page.drawString(x, 200, word + "  ")
            x += page.stringWidth(word) + 4
            if word != "Door":
                page.rect(x, 199, 8, 8)
            x += 12

    assert texts(drawn(draw)) == ["Service:", "FCL/FCL", "LCL/LCL", "Door"]


def comb(page: Page, y: float, text: str, *, lines: bool) -> None:
    if lines:
        page.grid([100 + 16 * number for number in range(len(text) + 1)], [y - 4, y + 12])
    for number, char in enumerate(text):
        if char != " ":
            page.drawCentredString(108 + 16 * number, y, char)


def test_one_character_per_box_is_one_text(drawn):
    def draw(page):
        comb(page, 250, "0024517890123", lines=True)
        comb(page, 220, "MSKU1234567", lines=True)
        comb(page, 190, "RAHMAN CO", lines=True)
        comb(page, 160, "458712369012", lines=False)

    result = drawn(draw)
    assert texts(result) == ["0024517890123", "MSKU1234567", "RAHMAN CO", "458712369012"]
    first = next(element for element in result.layout.elements if isinstance(element, TextElement))
    assert first.style.letter_spacing == pytest.approx(16 - 5.56, abs=0.05)


def test_single_digits_in_a_table_or_on_a_scale_stay_apart(drawn):
    def draw(page):
        page.grid([100 + 16 * number for number in range(8)], [206, 220, 234, 248])
        for row, digits in enumerate(("5310264", "1840275", "6093471")):
            for column, digit in enumerate(digits):
                page.drawCentredString(108 + 16 * column, 238 - 14 * row, digit)
        for column in range(7):
            page.drawCentredString(108 + 20 * column, 100, str(column))

    assert all(len(text) == 1 for text in texts(drawn(draw)))


def test_a_currency_stays_with_its_amount(drawn):
    def draw(page):
        for y, amount in ((250, "64,180.55"), (236, "1,925.42"), (222, "120.00")):
            page.drawRightString(300, y, amount)
        page.drawRightString(300, 208, "66,105.97")
        page.drawRightString(300 - page.stringWidth("66,105.97") - 3.5, 208, "USD")

    assert texts(drawn(draw))[-1] == "USD 66,105.97"


def test_a_border_between_two_headings_cuts_although_the_first_ends_with_a_space(drawn):
    def draw(page):
        page.grid([20, 82, 140], [200, 216, 232])
        page.drawRightString(81.5 + page.stringWidth(" "), 221, "Description ")
        page.drawString(82.6, 221, "Qty")

    assert texts(drawn(draw)) == ["Description", "Qty"]
