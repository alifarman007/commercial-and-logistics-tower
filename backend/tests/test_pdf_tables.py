"""Tables whose borders are not plain thin lines, and pictures of one row or column of pixels."""

import itertools
from collections.abc import Callable
from pathlib import Path

import numpy as np
import pytest
from PIL import Image
from reportlab.lib.utils import ImageReader
from reportlab.pdfgen import canvas

from app.extractors.base import ExtractContext, PageResult
from app.extractors.pdf import extract
from app.schemas.layout import ImageElement, RectElement

COLUMNS = (20, 100, 200, 300)
ROWS = (100, 120, 140, 160, 180)
Draw = Callable[[canvas.Canvas], None]


@pytest.fixture
def drawn(tmp_path: Path) -> Callable[[Draw], PageResult]:
    """Draw one page with reportlab and read it."""

    def make(draw: Draw) -> PageResult:
        path = tmp_path / "drawn.pdf"
        page = canvas.Canvas(str(path), pagesize=(400, 300))
        page.setFont("Helvetica", 9)
        draw(page)
        page.save()
        return next(iter(extract(ExtractContext(source=path, work_dir=tmp_path))))

    return make


def bar(page: canvas.Canvas, x0: float, y0: float, x1: float, y1: float, width: float) -> None:
    """A line drawn as a filled rectangle, the way Excel and Chrome do it."""
    half = width / 2
    if y0 == y1:
        page.rect(x0 - half, y0 - half, x1 - x0 + width, width, fill=1, stroke=0)
    else:
        page.rect(x0 - half, y0 - half, width, y1 - y0 + width, fill=1, stroke=0)


def write_cells(page: canvas.Canvas) -> None:
    page.setFillGray(0)
    for row, y in enumerate(reversed(ROWS[:-1])):
        for column, x in enumerate(COLUMNS[:-1]):
            page.drawString(x + 5, y + 6, f"r{row}c{column}")


def shape(result: PageResult) -> list[tuple[int, int, int]]:
    return [(table.row_count, table.column_count, len(table.cells)) for table in result.layout.tables]


@pytest.mark.parametrize("thick", [1.68, 2.25, 3.75])
def test_thick_borders_bound_the_first_and_the_last_row(drawn, thick: float) -> None:
    def draw(page: canvas.Canvas) -> None:
        for y in ROWS:
            bar(page, COLUMNS[0], y, COLUMNS[-1], y, 0.5 if y in ROWS[1:-2] else thick)
        for x in COLUMNS:
            bar(page, x, ROWS[0], x, ROWS[-1], 0.5 if x in COLUMNS[1:-1] else thick)
        write_cells(page)

    result = drawn(draw)
    assert shape(result) == [(4, 3, 12)]
    assert result.layout.tables[0].cells[-1].text == "r3c2"
    # A thick border is still drawn as the rectangle that it is.
    assert sum(isinstance(element, RectElement) for element in result.layout.elements) == 5


def test_dashed_borders_that_are_one_path_of_open_pieces(drawn) -> None:
    def dashes(page: canvas.Canvas, x0: float, y0: float, x1: float, y1: float) -> None:
        path = page.beginPath()
        flat = y0 == y1
        for step in range(int((x1 - x0 if flat else y1 - y0) // 5)):
            x, y = (x0 + step * 5, y0) if flat else (x0, y0 + step * 5)
            wide, high = (3, 0.75) if flat else (0.75, 3)
            path.moveTo(x, y)
            path.lineTo(x + wide, y)
            path.lineTo(x + wide, y + high)
            path.lineTo(x, y + high)
        page.drawPath(path, fill=1, stroke=0)

    def draw(page: canvas.Canvas) -> None:
        for y in ROWS:
            dashes(page, COLUMNS[0], y, COLUMNS[-1], y)
        for x in COLUMNS:
            dashes(page, x, ROWS[0], x, ROWS[-1])
        write_cells(page)

    assert shape(drawn(draw)) == [(4, 3, 12)]


def test_double_borders_do_not_depend_on_another_table_of_the_page(drawn) -> None:
    def cells(page: canvas.Canvas, columns: tuple[float, ...], top: float, gap: float) -> None:
        for row in range(3):
            for left, right in itertools.pairwise(columns):
                page.rect(left + gap, top - row * 20 + gap, right - left - 2 * gap, 20 - 2 * gap)
                page.drawString(left + 6, top - row * 20 + 6, "text")

    def draw(page: canvas.Canvas) -> None:
        page.setLineWidth(0.75)
        cells(page, (20, 97.6, 200), 260, 0)
        cells(page, (20, 101, 200), 120, 1.125)

    assert shape(drawn(draw)) == [(3, 2, 6)] * 2


def test_a_table_in_a_card_with_round_corners(drawn) -> None:
    def draw(page: canvas.Canvas) -> None:
        clip = page.beginPath()
        clip.roundRect(COLUMNS[0], ROWS[0], COLUMNS[-1] - COLUMNS[0], ROWS[-1] - ROWS[0], 8)
        page.saveState()
        page.clipPath(clip, stroke=0)
        page.setFillGray(0.8)
        page.rect(COLUMNS[0], ROWS[-2], COLUMNS[-1] - COLUMNS[0], 20, fill=1, stroke=0)
        page.setFillGray(0.4)
        for y in ROWS[1:-1]:
            bar(page, COLUMNS[0], y, COLUMNS[-1], y, 0.75)
        for x in COLUMNS[1:-1]:
            bar(page, x, ROWS[0], x, ROWS[-1], 0.75)
        page.restoreState()
        write_cells(page)

    result = drawn(draw)
    assert shape(result) == [(4, 3, 12)]
    assert all(
        isinstance(element, ImageElement) for element in result.layout.elements if element.type != "text"
    )


def test_joined_cells_between_the_coloured_rows_of_a_ruled_table(drawn) -> None:
    def draw(page: canvas.Canvas) -> None:
        page.setFillGray(0.9)
        for y in (ROWS[1], ROWS[3]):
            for left, right in itertools.pairwise(COLUMNS):
                page.rect(left, y, right - left, 20, fill=1, stroke=0)
        for y in ROWS:
            page.line(COLUMNS[0], y, COLUMNS[-1], y)
        for x in COLUMNS:
            page.line(x, ROWS[0], x, ROWS[2])
            page.line(x, ROWS[3], x, ROWS[4])
        for x in (COLUMNS[0], COLUMNS[-1]):
            page.line(x, ROWS[2], x, ROWS[3])
        page.setFillGray(0)
        for y in (106, 126, 166):
            for x in COLUMNS[:-1]:
                page.drawString(x + 5, y, "text")
        page.drawString(25, 146, "Mediterranean, all prices in USD and valid until 31.12.2026")

    (table,) = drawn(draw).layout.tables
    joined = [cell for cell in table.cells if cell.row == 1]
    assert [cell.column_span for cell in joined] == [3]
    assert joined[0].text.startswith("Mediterranean")


def test_thick_bars_of_a_chart_and_beside_a_heading_are_no_table(drawn) -> None:
    def draw(page: canvas.Canvas) -> None:
        for y in range(60, 161, 20):
            page.line(20, y, 220, y)
        page.line(20, 60, 20, 160)
        for index, height in enumerate((33, 71, 52, 88, 47, 66, 93, 29, 75)):
            page.rect(35 + index * 20, 60, 3, height, fill=1, stroke=0)
        page.rect(20, 200, 3, 24, fill=1, stroke=0)
        page.rect(20, 196, 200, 2, fill=1, stroke=0)
        page.drawString(30, 206, "Shipments per week")

    assert shape(drawn(draw)) == []


@pytest.mark.parametrize("upright", [False, True])
def test_a_picture_of_one_row_of_pixels_keeps_its_colours(drawn, tmp_path: Path, upright: bool) -> None:
    bars = np.tile(np.array([0, 0, 255, 0, 255, 255], dtype=np.uint8), 15)[None]

    def draw(page: canvas.Canvas) -> None:
        source = ImageReader(Image.fromarray(bars.T if upright else bars))
        page.drawImage(source, 20, 20, *((40, 180) if upright else (180, 40)))

    result = drawn(draw)
    (picture,) = result.layout.elements
    assert isinstance(picture, ImageElement)
    assert not result.regions
    with Image.open(tmp_path / result.assets[0].path) as image:
        pixels = np.asarray(image.convert("L")).astype(int)
    line = pixels[:, pixels.shape[1] // 2] if upright else pixels[pixels.shape[0] // 2]
    changes = np.count_nonzero(np.diff(line > 128))
    assert changes == np.count_nonzero(np.diff(bars[0] > 128))


def test_a_stretched_picture_of_one_colour_stays_a_plain_area(drawn) -> None:
    source = Image.new("RGB", (1, 40), "#336699")
    result = drawn(lambda page: page.drawImage(ImageReader(source), 20, 20, 200, 60))
    (area,) = result.layout.elements
    assert isinstance(area, RectElement)
    assert area.fill == "#336699"
