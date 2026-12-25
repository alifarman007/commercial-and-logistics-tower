"""Lines that are hard to tell from letters: small boxes, combs, dotted lines and Bengali headlines."""

import json
from pathlib import Path

import cv2
import numpy as np
import pytest

from app.vision.image_analysis import PageAnalysis, Reading
from tests.test_image_analysis import Page, as_scan, rules_found

DATA = Path(__file__).parent / "data"
WORDS = json.loads((DATA / "bengali_words.json").read_text(encoding="utf-8"))
"""Text, font size, left edge, baseline and width in points of every word in the picture (200 dpi)."""


def picture_of_words(blur: float, noise: float, seed: int = 1) -> np.ndarray:
    """The Bengali and Hindi words, clean or like a scan."""
    image = cv2.imread(str(DATA / "bengali_words.png"), cv2.IMREAD_GRAYSCALE)
    image = cv2.cvtColor(image, cv2.COLOR_GRAY2RGB)
    if not blur:
        return image
    rng = np.random.default_rng(seed)
    soft = cv2.GaussianBlur(image.astype(np.float32), (0, 0), blur)
    return np.clip((soft + rng.normal(0, noise, (*image.shape[:2], 1))) * 0.95, 0, 255).astype(np.uint8)


def all_found(page: Page, dpi: int, blur: float) -> None:
    """Every true line is found once, and nothing else."""
    image = page.render(dpi)
    analysis = PageAnalysis(as_scan(image, blur, 3) if blur else image)
    assert rules_found(analysis.rules, page, dpi) == (len(page.rules), len(page.rules))
    assert len(analysis.rules) == len(page.rules)


@pytest.mark.parametrize(("dpi", "blur"), [(150, 0), (200, 0.8), (300, 1.1)])
@pytest.mark.parametrize("width", [0.5, 1, 2])
def test_boxes_for_single_digits_are_complete(width: float, dpi: int, blur: float) -> None:
    page = Page()
    page.text(36, 60, "Bank account number of the consignee", 9)
    for top, box in ((80, 14), (120, 18)):
        page.line(36, top, 36 + 12 * box, top, width)
        page.line(36, top + 18, 36 + 12 * box, top + 18, width)
        for index in range(13):
            page.line(36 + index * box, top, 36 + index * box, top + 18, width)
        for index in range(12):
            page.text(36 + index * box + box / 2 - 2.5, top + 12.5, str(index % 10), 9)
    all_found(page, dpi, blur)


@pytest.mark.parametrize(("dpi", "blur"), [(150, 0), (200, 0.8)])
def test_open_combs_are_complete(dpi: int, blur: float) -> None:
    page = Page()
    page.text(36, 60, "VAT registration", 9)
    page.line(36, 100, 36 + 9 * 18, 100, 1)
    for index in range(10):
        page.line(36 + 18 * index, 92, 36 + 18 * index, 100, 1)
    all_found(page, dpi, blur)


@pytest.mark.parametrize(("dpi", "blur"), [(150, 0), (200, 0.8)])
def test_boxes_above_each_other_stay_apart(dpi: int, blur: float) -> None:
    page = Page()
    for top in (80, 128, 176):
        page.text(40, top + 20, "Delivered to the warehouse in good order", 9)
        for y in (top, top + 36):
            page.line(36, y, 300, y)
        for x in (36, 300):
            page.line(x, top, x, top + 36)
    all_found(page, dpi, blur)


@pytest.mark.parametrize(("dpi", "blur"), [(150, 0), (200, 0.6), (300, 0.9)])
@pytest.mark.parametrize("style", ["dashed", "dotted"])
def test_broken_lines_to_write_on(style: str, dpi: int, blur: float) -> None:
    page = Page()
    for index, (label, color) in enumerate(
        (("Name", "#000000"), ("Passport", "#000000"), ("Address", "#1f4e79"), ("Signature", "#555555"))
    ):
        page.text(36, 100 + 30 * index, label, 9)
        page.line(90, 101 + 30 * index, 330, 101 + 30 * index, 1, color, style)
    page.text(120, 98, "Rahman Trading", 10)  # Written on the first line.
    all_found(page, dpi, blur)


@pytest.mark.parametrize(("dpi", "blur"), [(150, 0), (200, 0.8), (300, 1.1)])
def test_even_letters_are_no_broken_lines(dpi: int, blur: float) -> None:
    page = Page()
    for index, word in enumerate(("nnnnnnnnnnnn", "HHHHHHHHHH", "llllllllllllllll", "mmmmmm", "0000000000")):
        for column, size in enumerate((8, 14, 24)):
            page.text(36 + 170 * column, 80 + 40 * index, word[: 180 // size], size, "Times-Roman")
    all_found(page, dpi, blur)


def test_a_line_that_leans_by_a_pixel_is_found() -> None:
    page = Page()
    page.fill(36, 60, 559, 84, "#1f4e79")
    page.text(40, 76, "Description of goods", 9, "Helvetica-Bold", "#ffffff", background="#1f4e79")
    for x in (36, 200, 380, 559):
        page.line(x, 60, x, 700)
    page.line(36, 700, 559, 700)
    image = page.render(200)
    height, width = image.shape[:2]
    lean = np.array([[1, 0.002, -0.001 * height], [-0.002, 1, 0.001 * width]])
    leaning = cv2.warpAffine(image, lean, (width, height), flags=cv2.INTER_AREA, borderValue=(255,) * 3)
    rules = PageAnalysis(as_scan(leaning, 0.7, 3)).rules
    upright = [rule for rule in rules if rule.y2 - rule.y1 > rule.x2 - rule.x1]
    assert len(upright) == 4
    # Where they cross the dark header, they can hardly be seen.
    assert all(rule.y2 - rule.y1 > 0.95 * 640 * 200 / 72 for rule in upright)


@pytest.mark.parametrize(("dpi", "blur"), [(150, 0), (200, 0.8)])
def test_underlines_of_titles_are_found(dpi: int, blur: float) -> None:
    page = Page()
    page.text(36, 80, "Shipping agency payment copy", 20, "Times-Bold")
    page.line(36, 84, 300, 84, 1)
    page.text(36, 130, "TOTAL DUE 12,500.00", 16)
    page.line(36, 132.5, 230, 132.5, 1.2)
    all_found(page, dpi, blur)


@pytest.mark.parametrize(("dpi", "blur"), [(150, 0), (150, 0.6), (200, 0.8)])
def test_double_lines_under_totals_are_two_lines(dpi: int, blur: float) -> None:
    page = Page()
    for index, (gap, width) in enumerate([(2.5, 0.7), (3, 0.7), (3.5, 1)]):
        top = 100 + 50 * index
        page.text(350, top - 5, "Total USD", 11, "Helvetica-Bold")
        page.text(555, top - 5, "11,063.30", 11, "Helvetica-Bold", right=True)
        page.line(440, top, 555, top, width)
        page.line(440, top + gap, 555, top + gap, width)
    all_found(page, dpi, blur)


@pytest.mark.parametrize(("dpi", "blur"), [(150, 0), (200, 0.8), (300, 1.1)])
def test_a_line_that_a_cell_colour_covers_partly_is_whole(dpi: int, blur: float) -> None:
    page = Page()
    page.text(40, 112, "NUMBER OF ORIGINAL B/L", 7, "Helvetica-Bold")
    page.line(36, 120, 560, 120)
    page.fill(290, 120, 560, 150, "#eaf1fb")
    page.text(40, 136, "THREE (3)", 9)
    page.text(300, 136, "SHIPPED ON BOARD", 9)
    all_found(page, dpi, blur)


# --- Bengali and Hindi --------------------------------------------------------------------------


@pytest.mark.parametrize(("blur", "noise"), [(0, 0), (0.6, 3), (0.8, 5), (1.1, 6), (1.4, 4)])
def test_the_line_that_joins_letters_is_no_ruling_line(blur: float, noise: float) -> None:
    analysis = PageAnalysis(picture_of_words(blur, noise))
    assert analysis.rules == []
    assert analysis.fills == []


@pytest.mark.parametrize(("blur", "noise"), [(0, 0), (0.8, 5)])
def test_bengali_and_hindi_words_have_their_size_and_baseline(blur: float, noise: float) -> None:
    scale = 200 / 72
    given = [
        Reading(tuple(v * scale for v in (x, y - 0.75 * size, x + width, y + 0.2 * size)), text)
        for text, size, x, y, width in WORDS
    ]
    placed = PageAnalysis(picture_of_words(blur, noise)).place(given)
    assert all(placement.found for placement in placed)
    sizes = np.array([p.font_size / scale / size for p, (_, size, *_) in zip(placed, WORDS, strict=True)])
    drops = np.array(
        [(p.box[1] + p.baseline) / scale - word[3] for p, word in zip(placed, WORDS, strict=True)]
    )
    assert np.mean(np.abs(sizes - 1) <= 0.05) >= 0.97
    assert np.abs(sizes - 1).max() <= 0.1
    assert np.abs(drops).mean() <= 0.4
    assert np.abs(drops).max() <= 0.8
