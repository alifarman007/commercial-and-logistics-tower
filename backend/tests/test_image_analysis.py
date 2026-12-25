"""Measured quality of the pixel analysis on pages whose exact content is known.

The pages are drawn with reportlab, so the true place of every line, rule and coloured area is
known, then rendered and degraded like scans and phone photos.
"""

import io
import math
import time
from dataclasses import dataclass, field

import cv2
import numpy as np
import pypdfium2 as pdfium
import pytest
from reportlab.lib.colors import HexColor
from reportlab.pdfbase.pdfmetrics import stringWidth
from reportlab.pdfgen import canvas

from app.vision.image_analysis import Box, PageAnalysis, Reading, Rule, estimate_skew, rotate

WIDTH, HEIGHT = 595.0, 842.0


@dataclass
class Text:
    text: str
    box: Box
    size: float
    color: str
    background: str | None
    font: str = "Helvetica"


@dataclass
class Page:
    """A drawn page with its true content in points, y pointing down."""

    texts: list[Text] = field(default_factory=list)
    rules: list[Rule] = field(default_factory=list)
    fills: list[tuple[Box, str]] = field(default_factory=list)

    def __post_init__(self) -> None:
        self._file = io.BytesIO()
        self._canvas = canvas.Canvas(self._file, pagesize=(WIDTH, HEIGHT))

    def fill(self, x0: float, y0: float, x1: float, y1: float, color: str) -> None:
        self._canvas.setFillColor(HexColor(color))
        self._canvas.rect(x0, HEIGHT - y1, x1 - x0, y1 - y0, stroke=0, fill=1)
        self.fills.append(((x0, y0, x1, y1), color))

    def line(
        self,
        x1: float,
        y1: float,
        x2: float,
        y2: float,
        width: float = 0.75,
        color: str = "#000000",
        dash: str = "solid",
    ) -> None:
        self._canvas.setStrokeColor(HexColor(color))
        self._canvas.setLineWidth(width)
        self._canvas.setDash({"dashed": [4, 3], "dotted": [1, 2]}.get(dash, []))
        self._canvas.line(x1, HEIGHT - y1, x2, HEIGHT - y2)
        self.rules.append(Rule(x1, y1, x2, y2, width, color, dash))  # type: ignore[arg-type]

    def text(
        self,
        x: float,
        baseline: float,
        text: str,
        size: float = 9,
        font: str = "Helvetica",
        color: str = "#000000",
        right: bool = False,
        background: str | None = None,
    ) -> None:
        width = stringWidth(text, font, size)
        x -= width if right else 0
        self._canvas.setFillColor(HexColor(color))
        self._canvas.setFont(font, size)
        self._canvas.drawString(x, HEIGHT - baseline, text)
        low = 0.21 * size if set(text) & set("gjpqy,()") else 0.0
        high = 0.72 if any(c.isupper() or c.isdigit() or c in "bdfhklt" for c in text) else 0.53
        box = (x + 0.05 * size, baseline - high * size, x + width - 0.05 * size, baseline + low)
        self.texts.append(Text(text, box, size, color, background, font))

    def render(self, dpi: int) -> np.ndarray:
        self._canvas.save()
        document = pdfium.PdfDocument(self._file.getvalue())
        image = document[0].render(scale=dpi / 72).to_numpy()
        document.close()
        return cv2.cvtColor(image, cv2.COLOR_BGR2RGB)


GOODS = (
    "Cotton T-shirt, crew neck",
    "LED panel 40W",
    "Steel bolts M8 x 40",
    "Jute bags, printed",
    "Woven belt",
)


def invoice() -> Page:
    """Header band with white text, party blocks and a dense striped table."""
    page = Page()
    page.fill(0, 0, WIDTH, 60, "#1f4e79")
    page.text(36, 40, "COMMERCIAL INVOICE", 22, "Helvetica-Bold", "#ffffff", background="#1f4e79")
    page.text(559, 30, "Invoice No: INV-2026-00418", 9, color="#ffffff", right=True, background="#1f4e79")
    for column, lines in ((36, ("Meghna Textiles Ltd.", "Plot 14, Road 7, Tongi", "VAT Reg: 000123456-0101")),
                          (310, ("Nordwind Handels GmbH", "Hafenstrasse 112", "20457 Hamburg, Germany"))):  # fmt: skip
        for index, line in enumerate(lines):
            page.text(column, 85 + 12 * index, line)
    edges = (36, 60, 240, 300, 350, 420, 559)
    top, step, rows = 130.0, 18.0, 25
    page.fill(36, top, 559, top + step, "#1f4e79")
    for row in range(2, rows + 1, 2):
        page.fill(36, top + row * step, 559, top + (row + 1) * step, "#e4ecf5")
    for index, title in enumerate(("#", "Description", "HS code", "Qty", "Price", "Amount USD")):
        page.text(edges[index] + 4, top + 12, title, 8, "Helvetica-Bold", "#ffffff", background="#1f4e79")
    rng = np.random.default_rng(3)
    for row in range(1, rows + 1):
        baseline, tint = top + row * step + 12, "#e4ecf5" if row % 2 == 0 else None
        quantity, price = int(rng.integers(10, 900)), float(rng.integers(100, 9000)) / 100
        page.text(40, baseline, str(row), 8, background=tint)
        page.text(64, baseline, GOODS[row % len(GOODS)], 8, background=tint)
        page.text(244, baseline, f"{rng.integers(1000, 9999)}.{rng.integers(10, 99)}", 8, background=tint)
        page.text(346, baseline, str(quantity), 8, right=True, background=tint)
        page.text(416, baseline, f"{price:.2f}", 8, right=True, background=tint)
        page.text(555, baseline, f"{quantity * price:,.2f}", 8, right=True, background=tint)
    for row in range(1, rows + 2):
        page.line(36, top + row * step, 559, top + row * step, 0.5, "#7a7a7a")
    for x in edges:
        page.line(x, top + step, x, top + (rows + 1) * step, 0.5, "#7a7a7a")
    page.text(555, 625, "TOTAL USD 130,590.10", 11, "Helvetica-Bold", right=True)
    page.line(420, 632, 559, 632, 1.5)
    page.text(36, 800, "Page 1 of 1", 7, color="#8a8a8a")
    return page


def bill_of_lading() -> Page:
    """Boxed form with small coloured labels, typewriter entries and a dashed line to cut along."""
    page = Page()
    page.text(36, 45, "BILL OF LADING", 18, "Times-Bold")
    page.text(559, 45, "ORIGINAL", 12, "Times-Bold", "#c00000", right=True)
    entries = (("Shipper", "MEGHNA TEXTILES"), ("Booking No.", "SGN8812004"), ("Consignee", "TO THE ORDER OF BANK"),
               ("Vessel / Voyage", "KOTA GAYA V.112W"), ("Port of loading", "CHATTOGRAM"), ("Port of discharge", "HAMBURG"))  # fmt: skip
    for index, (label, value) in enumerate(entries):
        left, top = 36 + 262 * (index % 2), 60 + 50 * (index // 2)
        page.text(left + 4, top + 11, label, 7, color="#1f3864")
        page.text(left + 4, top + 28, value, 10, "Courier")
    for row in range(4):
        page.line(36, 60 + 50 * row, 560, 60 + 50 * row)
    for x in (36, 298, 560):
        page.line(x, 60, x, 210)
    for index, line in enumerate(
        ("Received by the carrier in apparent good order and condition", "unless otherwise indicated,")
    ):
        page.text(36, 240 + 13 * index, line, 10, "Times-Roman")
    page.line(36, 300, 560, 300, 1, dash="dashed")
    page.text(36, 330, "Freight payable at destination")
    page.text(36, 350, "Number of originals: THREE")
    return page


def as_scan(image: np.ndarray, blur: float, noise: float, seed: int = 1) -> np.ndarray:
    """Yellowish paper, a shadow over one corner, blur, noise and JPEG."""
    rng = np.random.default_rng(seed)
    height, width = image.shape[:2]
    rows, columns = np.mgrid[0:height, 0:width].astype(np.float32)
    shade = 1 - 0.3 * np.clip(0.8 * columns / width + 0.7 * rows / height - 0.35, 0, 1)
    dimmed = image * np.array([0.96, 0.94, 0.88], np.float32) * shade[:, :, None]
    soft = cv2.GaussianBlur(dimmed, (0, 0), blur) + rng.normal(0, noise, (height, width, 1))
    encoded = cv2.imencode(".jpg", np.clip(soft, 0, 255).astype(np.uint8), [cv2.IMWRITE_JPEG_QUALITY, 80])[1]
    return cv2.imdecode(encoded, cv2.IMREAD_COLOR)


def pixels(page: Page, dpi: int) -> np.ndarray:
    return np.array([text.box for text in page.texts]) * dpi / 72


def misjudged(boxes: np.ndarray, sigma: float, seed: int = 5) -> np.ndarray:
    """Boxes as a vision model gives them: shifted, and wrong in size."""
    rng = np.random.default_rng(seed)
    size = boxes[:, 2:] - boxes[:, :2]
    centers = (boxes[:, 2:] + boxes[:, :2]) / 2 + rng.normal(0, sigma, size.shape)
    size *= 1 + rng.uniform(0.05, 0.15, size.shape) * rng.choice([-1, 1], size.shape)
    return np.concatenate([centers - size / 2, centers + size / 2], axis=1)


FONTS = {"Helvetica": "sans-serif", "Times": "serif", "Courier": "monospace"}


def readings(boxes: np.ndarray, page: Page) -> list[Reading]:
    return [
        Reading(tuple(box), text.text, 0.0, FONTS[text.font.split("-")[0]], "Bold" in text.font)
        for box, text in zip(boxes.tolist(), page.texts, strict=True)
    ]


def overlap(a: Box, b: Box) -> float:
    """Intersection over union."""
    common = max(0.0, min(a[2], b[2]) - max(a[0], b[0])) * max(0.0, min(a[3], b[3]) - max(a[1], b[1]))
    return common / ((a[2] - a[0]) * (a[3] - a[1]) + (b[2] - b[0]) * (b[3] - b[1]) - common)


def color_error(a: str, b: str) -> int:
    return max(abs(int(a[i : i + 2], 16) - int(b[i : i + 2], 16)) for i in (1, 3, 5))


def rules_found(rules: list[Rule], page: Page, dpi: int) -> tuple[int, int]:
    """How many true rules were found, and how many found rules are true."""
    scale = dpi / 72

    def same(rule: Rule, true: Rule) -> bool:
        ends = np.array(
            [
                rule.x1 - true.x1 * scale,
                rule.y1 - true.y1 * scale,
                rule.x2 - true.x2 * scale,
                rule.y2 - true.y2 * scale,
            ]
        )
        # Thick lines fill the corner where they meet; a dashed line may end with a gap.
        limit = max(4, true.width * scale / 2 + 1) if true.style == "solid" else 9
        return bool(np.abs(ends).max() <= limit) and rule.style == true.style

    return (
        sum(any(same(rule, true) for rule in rules) for true in page.rules),
        sum(any(same(rule, true) for true in page.rules) for rule in rules),
    )


@pytest.fixture(scope="module")
def clean_invoice() -> tuple[Page, PageAnalysis]:
    page = invoice()
    return page, PageAnalysis(page.render(200))


@pytest.fixture(scope="module")
def scanned_invoice() -> tuple[Page, PageAnalysis]:
    page = invoice()
    return page, PageAnalysis(as_scan(page.render(200), blur=0.9, noise=4))


@pytest.fixture(scope="module")
def scanned_form() -> tuple[Page, PageAnalysis]:
    page = bill_of_lading()
    return page, PageAnalysis(as_scan(page.render(200), blur=0.7, noise=3))


@pytest.fixture(params=["clean_invoice", "scanned_invoice", "scanned_form"])
def known_page(request: pytest.FixtureRequest) -> tuple[Page, PageAnalysis]:
    return request.getfixturevalue(request.param)


# --- text ---------------------------------------------------------------------------------------


@pytest.mark.parametrize("sigma", [3, 10])  # at 200 dpi; 10 is most of a text line
def test_every_reading_finds_its_own_line(known_page: tuple[Page, PageAnalysis], sigma: float) -> None:
    page, analysis = known_page
    true = pixels(page, 200)
    placed = analysis.place(readings(misjudged(true, sigma), page))
    scores = np.array([overlap(p.box, tuple(box)) for p, box in zip(placed, true, strict=True)])
    assert all(p.found for p in placed)
    assert (scores > 0.4).mean() >= 0.97
    assert scores.mean() >= 0.85


@pytest.mark.parametrize("unit", ["thousandths", "fractions", "smaller copy"])
def test_other_coordinate_spaces_are_recognised(
    scanned_invoice: tuple[Page, PageAnalysis], unit: str
) -> None:
    page, analysis = scanned_invoice
    true = pixels(page, 200)
    size = np.array([analysis.width, analysis.height] * 2)
    factor = {"thousandths": 1000 / size, "fractions": 1 / size, "smaller copy": np.full(4, 0.46)}[unit]
    placed = analysis.place(readings(misjudged(true, 8) * factor, page))
    good = [overlap(p.box, tuple(box)) > 0.4 for p, box in zip(placed, true, strict=True)]
    assert np.mean(good) >= 0.97


def test_size_baseline_and_colours_are_measured(known_page: tuple[Page, PageAnalysis]) -> None:
    page, analysis = known_page
    placed = analysis.place(readings(pixels(page, 200), page))
    sizes = np.array([p.font_size * 72 / 200 / t.size for p, t in zip(placed, page.texts, strict=True)])
    assert abs(np.median(sizes) - 1) < 0.05
    assert np.mean(np.abs(sizes - 1) < 0.15) > 0.9
    for place, text in zip(placed, page.texts, strict=True):
        # The box bottom of texts without descenders is the baseline.
        if text.box[3] == round(text.box[3]):
            assert abs((place.box[1] + place.baseline) * 72 / 200 - text.box[3]) < 0.8, text.text
        if text.size >= 9 and text.color != "#000000":
            assert color_error(place.color, text.color) < 40, text.text
        if text.color == "#ffffff":
            assert color_error(place.color, text.color) < 30, text.text
        assert (place.background is None) == (text.background is None), text.text
        if place.background and text.background:
            assert color_error(place.background, text.background) <= 8


def test_readings_never_share_ink(clean_invoice: tuple[Page, PageAnalysis]) -> None:
    page, analysis = clean_invoice
    boxes = pixels(page, 200)
    twice = [*readings(boxes, page), Reading(tuple(boxes[2] + 3), page.texts[2].text)]
    invented = Reading((300.0, 1900.0, 800.0, 1930.0), "Nothing is printed here")
    placed = analysis.place([*twice, invented])
    assert placed[2].found and not placed[-2].found and not placed[-1].found
    assert overlap(placed[-1].box, invented.box) > 0.4


def test_order_of_readings_does_not_matter(clean_invoice: tuple[Page, PageAnalysis]) -> None:
    page, analysis = clean_invoice
    given = readings(misjudged(pixels(page, 200), 4), page)
    order = np.random.default_rng(2).permutation(len(given))
    placed, mixed = analysis.place(given), analysis.place([given[i] for i in order])
    assert np.mean([placed[i].box == mixed[k].box for k, i in enumerate(order)]) > 0.97


def test_reading_may_span_a_gap_or_be_part_of_a_line() -> None:
    page = Page()
    page.text(40, 60, "Total", 11)
    page.text(300, 60, "9,120.00", 11)
    page.text(40, 100, "Dhaka Garments Ltd", 11)
    page.text(40, 140, "Date:", 11)
    page.line(70, 141, 200, 141)
    boxes = pixels(page, 150)
    analysis = PageAnalysis(page.render(150))
    both = (*boxes[0][:2], *boxes[1][2:])
    x0, y0, x1, y1 = boxes[2]
    cut = x0 + (x1 - x0) * 0.33
    blank = (boxes[3][0], boxes[3][1], 200 * 150 / 72, boxes[3][3])
    placed = analysis.place(
        [
            Reading(both, "Total 9,120.00"),
            Reading((x0, y0, cut, y1), "Dhaka"),
            Reading((cut + 4, y0, x1, y1), "Garments Ltd"),
            Reading(blank, "Date: ______________"),
        ]
    )
    assert overlap(placed[0].box, both) > 0.85
    assert placed[1].box[2] < placed[2].box[0]
    assert abs(placed[2].box[2] - x1) < 4
    assert overlap(placed[3].box, tuple(boxes[3])) > 0.8


@pytest.mark.parametrize("angle", [90, 180, 270, 340, 25])
def test_turned_text(angle: int) -> None:
    page = Page()
    page.text(60, 60, "RECEIVED 14 MAR 2026", 16, "Helvetica-Bold", "#b01030")
    strip = page.render(150)[60:160, 80:620]
    straight = PageAnalysis(strip).place([Reading((40.0, 20.0, 500.0, 80.0), "RECEIVED 14 MAR 2026")])[0]
    turned = rotate(strip, angle)
    height, width = turned.shape[:2]
    sheet = np.full((900, 900, 3), 255, np.uint8)
    sheet[100 : 100 + height, 150 : 150 + width] = turned
    ink = np.argwhere(sheet.min(axis=2) < 160)
    seen = (*ink.min(axis=0)[::-1].astype(float), *ink.max(axis=0)[::-1].astype(float))
    place = PageAnalysis(sheet).place([Reading(seen, "RECEIVED 14 MAR 2026", float(angle))])[0]
    assert place.found
    # The box is given before rotation, around the same centre.
    assert abs((place.box[0] + place.box[2]) - (seen[0] + seen[2])) < 12
    assert abs((place.box[1] + place.box[3]) - (seen[1] + seen[3])) < 12
    assert abs((place.box[2] - place.box[0]) - (straight.box[2] - straight.box[0])) < 8
    assert abs(place.font_size - straight.font_size) < 0.08 * straight.font_size
    assert color_error(place.color, "#b01030") < 20


@pytest.mark.parametrize(("dpi", "blur"), [(150, 0.6), (200, 0.8), (300, 1.1)])
def test_a_wide_bold_letter_belongs_to_its_heading(dpi: int, blur: float) -> None:
    page = Page()
    names = ("Meghna Freight Services", "Mawa Lines Limited", "Managing Director")
    for index, (name, size) in enumerate(zip(names, (15, 12, 10.5), strict=True)):
        page.text(40, 60 + 40 * index, name, size, "Helvetica-Bold")
    page.text(40, 220, "Yours faithfully, this is ordinary text of a letter.", 10)
    scale = dpi / 72
    given = [
        Reading(tuple(np.multiply(text.box, scale)), text.text, bold="Bold" in text.font)
        for text in page.texts
    ]
    placed = PageAnalysis(as_scan(page.render(dpi), blur, 3)).place(given)
    for placement, text in zip(placed, page.texts, strict=True):
        assert np.abs(np.divide(placement.box, scale) - text.box)[[0, 2]].max() < 0.8
        assert abs(placement.font_size / scale / text.size - 1) < 0.06


@pytest.mark.parametrize("color", [(26, 47, 156), (17, 17, 17)])
def test_names_under_a_signature_stay_in_place(color: tuple[int, int, int]) -> None:
    page = Page()
    page.text(40, 250, "Yours faithfully,", 10.5)
    page.text(40, 300, "Managing Director", 10.5)
    page.text(300, 300, "Accounts Department", 10.5)
    scale = 200 / 72
    image, given = page.render(200), []
    for left, length in ((45, 95), (330, 60)):
        steps = np.arange(length)
        height = 290 + 14 * np.sin(0.55 * steps) * np.cos(0.13 * steps)
        points = np.stack([left + 1.1 * steps, height], axis=1) * scale
        cv2.polylines(image, [points.round().astype(np.int32)], False, color, 3, cv2.LINE_AA)
        given.append(tuple(np.multiply((left - 1, 274, left + 1.1 * length + 1, 306), scale)))
    readings_ = [Reading(tuple(np.multiply(text.box, scale)), text.text) for text in page.texts]
    placed = PageAnalysis(as_scan(image, 0.8, 3)).place(readings_, given)
    for placement, text in zip(placed, page.texts, strict=True):
        assert np.abs(np.divide(placement.box, scale) - text.box).max() < 3
        assert abs(placement.font_size / scale / text.size - 1) < 0.15


def test_missed_text_is_reported_and_nothing_else(known_page: tuple[Page, PageAnalysis]) -> None:
    page, analysis = known_page
    placed = analysis.place(readings(pixels(page, 200), page))
    assert len(analysis.uncovered([p.box for p in placed])) <= 1
    missed = np.random.default_rng(1).random(len(placed)) < 0.12
    missed[-1] = True  # the footer
    regions = analysis.uncovered([p.box for p, gone in zip(placed, missed, strict=True) if not gone])
    for place, gone in zip(placed, missed, strict=True):
        x0, y0, x1, y1 = place.box
        inside = any(r[0] <= x0 + 1 and r[1] <= y0 + 1 and r[2] >= x1 - 1 and r[3] >= y1 - 1 for r in regions)
        assert inside or not gone
    assert len(regions) <= missed.sum() + 1


# --- lines and areas ----------------------------------------------------------------------------


def test_rules_are_exact(known_page: tuple[Page, PageAnalysis]) -> None:
    page, analysis = known_page
    found, true = rules_found(analysis.rules, page, 200)
    assert found >= 0.97 * len(page.rules)
    assert true >= 0.97 * len(analysis.rules)


def test_rule_width_and_colour() -> None:
    page = Page()
    for index, (width, color) in enumerate(
        ((0.72, "#000000"), (1.44, "#c0392b"), (2.88, "#1f4e79"), (5.04, "#444444"))
    ):
        page.line(50, 50 + 40 * index, 500, 50 + 40 * index, width, color)
    rules = PageAnalysis(page.render(200)).rules
    assert [round(rule.width) for rule in rules] == [2, 4, 8, 14]
    assert all(color_error(rule.color, true.color) <= 6 for rule, true in zip(rules, page.rules, strict=True))


def test_fills_are_exact(known_page: tuple[Page, PageAnalysis]) -> None:
    page, analysis = known_page
    assert len(analysis.fills) == len(page.fills)
    for box, color in page.fills:
        true = tuple(v * 200 / 72 for v in box)
        best = max(analysis.fills, key=lambda fill: overlap(fill.box, true))
        assert overlap(best.box, true) > 0.85
        assert color_error(best.color, color) <= 8
    areas = [(f.box[2] - f.box[0]) * (f.box[3] - f.box[1]) for f in analysis.fills]
    assert areas == sorted(areas, reverse=True)
    assert analysis.paper == "#ffffff"


def test_pictures_letters_and_dirt_are_no_rules_or_fills() -> None:
    rng = np.random.default_rng(4)
    page = Page()
    page.text(60, 120, "HEFTLINIE", 60, "Helvetica-Bold")
    page.text(60, 700, "Delivered in good order and condition", 10)
    image = page.render(150)
    photo = cv2.resize(rng.integers(0, 255, (12, 16, 3), np.uint8), (500, 380), interpolation=cv2.INTER_CUBIC)
    image[400:780, 130:630] = photo
    x = 700
    while x < 1100:  # barcode
        bar = int(rng.integers(1, 4)) * 3
        image[500:600, x : x + bar] = 0
        x += bar + int(rng.integers(1, 4)) * 3
    cv2.circle(image, (30, 900), 20, (30, 30, 30), -1)  # punch hole
    for column, row in rng.integers(1000, 1200, (30, 2)):  # dust
        image[row : row + 2, column : column + 2] = 60
    cv2.circle(image, (900, 1000), 120, (40, 60, 190), 6)  # stamp
    analysis = PageAnalysis(as_scan(image, blur=0.7, noise=3))
    in_photo = [r for r in analysis.rules if 125 < r.x1 < 635 and 395 < r.y1 < 785]
    assert analysis.rules == in_photo
    assert len(in_photo) <= 4
    assert analysis.fills == []
    text = tuple(pixels(page, 150)[1])
    pictures = [(130, 400, 630, 780), (690, 490, 1115, 610), (770, 870, 1030, 1130), (100, 100, 900, 270)]
    assert analysis.uncovered([text, *pictures]) == []
    assert any(overlap(region, text) > 0.4 for region in analysis.uncovered(pictures))


# --- whole pages --------------------------------------------------------------------------------


@pytest.mark.parametrize("angle", [-3.0, -0.6, 1.3])
def test_skew_is_measured_and_removed(angle: float) -> None:
    image = as_scan(rotate(bill_of_lading().render(150), angle), blur=0.6, noise=3)
    measured = estimate_skew(image)
    assert abs(measured + angle) <= 0.1
    assert estimate_skew(rotate(image, measured)) == 0.0


def test_straight_and_blank_pages_have_no_skew() -> None:
    assert estimate_skew(invoice().render(100)) == 0.0
    assert estimate_skew(np.full((1000, 700, 3), 250, np.uint8)) == 0.0


def test_rotate_turns_clockwise_without_loss() -> None:
    image = np.random.default_rng(0).integers(0, 255, (40, 70, 3), np.uint8)
    assert np.array_equal(rotate(image, 90), np.rot90(image, -1))
    assert np.array_equal(rotate(rotate(image, 270), 90), image)
    turned = rotate(image, 30, "#ff0000")
    assert turned.shape[1] >= 70 * math.cos(math.radians(30)) + 40 * math.sin(math.radians(30)) - 1
    assert turned[0, 0].tolist() == [255, 0, 0]


def test_cut_out_keeps_the_stamp_and_removes_the_print() -> None:
    page = Page()
    page.text(60, 60, "Signature of consignee", 14)
    image = page.render(150)
    cv2.circle(image, (330, 230), 60, (40, 60, 190), 8)
    cv2.line(image, (150, 100), (260, 135), (40, 60, 190), 5)
    analysis = PageAnalysis(as_scan(image, blur=0.6, noise=2))
    text = tuple(pixels(page, 150)[0])
    box = (100.0, 60.0, 460.0, 320.0)
    plain = analysis.cut_out(box)
    assert plain.shape == (260, 360, 4) and plain[:, :, 3].min() == 255
    lifted = analysis.cut_out(box, erase=[text], transparent=True)
    alpha, dark = lifted[:, :, 3], lifted[:, :, :3].max(axis=2) < 90
    assert alpha[100, 40] == 0  # paper
    assert alpha[230 - 60, 330 - 60 - 100] > 200  # ring of the stamp
    assert color_error("#{:02x}{:02x}{:02x}".format(*lifted[170, 170, :3]), "#283cbe") < 30
    assert (dark & (alpha > 128)).mean() < 0.002


def test_coloured_paper_keeps_its_colour() -> None:
    page = bill_of_lading()
    image = (page.render(150) * np.array([1.0, 0.92, 0.55])).astype(np.uint8)
    analysis = PageAnalysis(image)
    assert color_error(analysis.paper, "#ffea8c") <= 6
    assert analysis.fills == []
    placed = analysis.place(readings(pixels(page, 150), page))
    assert all(p.found and p.background is None for p in placed)


def test_odd_pictures_and_boxes_never_fail() -> None:
    rng = np.random.default_rng(0)
    nan, inf = math.nan, math.inf
    boxes = [
        (50, 20, 10, 10),
        (5, 5, 5, 5),
        (nan, 1, 2, 3),
        (-500, -500, -400, -450),
        (1e9, 1e9, 2e9, 2e9),
        (inf, 0, 1, 1),
    ]
    texts = ["Hello", "", "x" * 300, "\n\n", "মোট", "☐"]
    given = [Reading(b, t, a) for b, t, a in zip(boxes, texts, (0, 90, nan, 45, -10, inf), strict=True)]
    only_dashes = np.full((420, 200, 3), 255, np.uint8)
    for row in range(40, 400, 60):
        only_dashes[row : row + 4, 60:84] = 0
    pictures = [
        np.zeros((0, 0, 3), np.uint8),
        np.zeros((1, 1, 3), np.uint8),
        np.full((3, 500, 3), 255, np.uint8),
        np.zeros((600, 400, 3), np.uint8),
        np.full((600, 400, 3), 255, np.uint8),
        np.full((300, 200), 128, np.uint8),
        rng.integers(0, 255, (300, 200, 3), np.uint8),
        rng.integers(0, 255, (17, 17, 3), np.uint8),
        np.clip(rng.normal(235, 12, (700, 500, 3)), 0, 255).astype(np.uint8),
        only_dashes,
    ]
    for picture in pictures:
        rotate(picture, estimate_skew(picture))
        analysis = PageAnalysis(picture)
        placed = analysis.place(given)
        assert len(placed) == len(given)
        assert all(np.isfinite([*p.box, p.baseline, p.font_size]).all() and p.font_size > 0 for p in placed)
        analysis.uncovered(boxes)
        for box in boxes:
            assert analysis.cut_out(box, erase=boxes, transparent=True).shape[2] == 4


def test_a_full_page_is_fast() -> None:
    page = invoice()
    image = page.render(300)
    given = readings(misjudged(pixels(page, 300), 10), page)
    start = time.perf_counter()
    PageAnalysis(image).place(given)
    # About 1.3 s on an idle machine; the limit only catches gross mistakes on busy ones.
    assert time.perf_counter() - start < 8
