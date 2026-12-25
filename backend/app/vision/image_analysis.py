"""Exact geometry and colours of scanned pages, measured from the pixels.

The AI model reads the words of a page but only knows roughly where they are. This module supplies
what the model cannot: where the ink really is, ruling lines, coloured areas, true colours, and
text that the model overlooked. Everything is in pixels of the analysed picture.
"""

import math
import re
from collections.abc import Sequence
from dataclasses import replace

import cv2
import numpy as np

from app.vision.image_assign import ink_width
from app.vision.image_color import brightest_channel, clean_page, darkest_channel, find_fills
from app.vision.image_ink import blur_radius, contrast_map
from app.vision.image_placement import (
    Frame,
    background_color,
    clean_boxes,
    completed,
    find_scale,
    ink_color,
    locate,
    marks_only,
    measure,
    turn,
    turned_boxes,
    turned_frame,
    with_common_sizes,
    with_true_black,
)
from app.vision.image_rules import find_rules
from app.vision.image_text import TextMap, median_text_height, text_mask
from app.vision.image_types import WHITE, Box, Fill, Placement, Reading, Rule, from_hex

__all__ = [
    "Box",
    "Fill",
    "PageAnalysis",
    "Placement",
    "Reading",
    "Rule",
    "estimate_skew",
    "rotate",
]

_BLANK = re.compile(r"\s*[_.…]{3,}\s*$")
"""Space to write on at the end of a line."""
_UPRIGHT = 3.0
"""Text turned by less than this many degrees is treated as horizontal."""


def _as_rgb(image: np.ndarray) -> np.ndarray:
    """Any picture array as contiguous uint8 RGB with at least one pixel."""
    image = np.asarray(image)
    if image.dtype != np.uint8:
        image = np.clip(np.nan_to_num(image), 0, 255).astype(np.uint8)
    if image.ndim == 2:
        image = np.repeat(image[:, :, None], 3, axis=2)
    if image.ndim != 3 or not image.size:
        return np.full((1, 1, 3), 255, np.uint8)
    if image.shape[2] < 3:
        image = np.repeat(image[:, :, :1], 3, axis=2)
    return np.ascontiguousarray(image[:, :, :3])


# --- orientation --------------------------------------------------------------------------------


def estimate_skew(rgb: np.ndarray) -> float:
    """Clockwise degrees to pass to ``rotate`` so that text lines and rules become horizontal.

    Returns 0.0 below 0.15 degrees or when the page does not show a clear direction.
    """
    image = _as_rgb(rgb)
    if min(image.shape[:2]) < 40:
        return 0.0
    factor = max(1.0, max(image.shape[:2]) / 1600)
    size = (max(1, round(image.shape[1] / factor)), max(1, round(image.shape[0] / factor)))
    small = darkest_channel(cv2.resize(image, size, interpolation=cv2.INTER_AREA))
    kernel = np.ones((25, 25), np.uint8)
    dark = cv2.subtract(cv2.morphologyEx(small, cv2.MORPH_CLOSE, kernel), small)
    ink = np.where(dark >= 40, dark, 0).astype(np.uint8)
    border = max(2, min(ink.shape) // 60)
    ink = ink[border:-border, border:-border]
    if np.count_nonzero(ink) < 0.0005 * ink.size:
        return 0.0
    # Upright rules lean the opposite way in the transposed picture.
    directions = [(_strips(ink), 1.0), (_strips(cv2.transpose(ink)), -1.0)]

    def sharpness(angles: np.ndarray) -> np.ndarray:
        scores = [[_sharpness(*strips, sign * angle) for angle in angles] for strips, sign in directions]
        return np.array(scores).sum(axis=0)

    coarse = np.arange(-10.0, 10.01, 0.5)
    scores = sharpness(coarse)
    fine = np.arange(-0.6, 0.61, 0.1) + coarse[int(np.argmax(scores))]
    fine_scores = sharpness(fine)
    best = int(np.argmax(fine_scores))
    if fine_scores[best] < 1.25 * float(np.median(scores)):
        return 0.0
    final = fine[best] + np.arange(-0.1, 0.101, 0.02)
    final_scores = sharpness(final)
    near = final_scores >= final_scores.max() - 0.3 * np.ptp(final_scores)
    angle = float(final[near].mean())
    return round(-angle, 2) if 0.15 <= abs(angle) <= 10 else 0.0


def _strips(ink: np.ndarray) -> tuple[np.ndarray, int]:
    """Ink per row for narrow upright strips, and the strip width.

    Shifting strips is a cheap stand-in for tilting the picture.
    """
    width = max(4, ink.shape[1] // 90)
    count = max(1, ink.shape[1] // width)
    strips = cv2.resize(ink[:, : count * width], (count, ink.shape[0]), interpolation=cv2.INTER_AREA)
    return strips.astype(np.float32), width


def _sharpness(strips: np.ndarray, width: int, degrees: float) -> float:
    """How clearly rows of ink and blank rows alternate along lines falling by ``degrees``."""
    rows, count = strips.shape
    shifts = np.tan(np.radians(degrees)) * (np.arange(count) - (count - 1) / 2) * width
    margin = int(np.ceil(np.abs(shifts).max())) + 1
    profile = np.zeros(rows + 2 * margin + 1, np.float32)
    for index, shift in enumerate(shifts):
        whole = int(np.floor(-shift))
        part = float(-shift - whole)
        start = margin + whole
        profile[start : start + rows] += (1 - part) * strips[:, index]
        profile[start + 1 : start + rows + 1] += part * strips[:, index]
    return float(np.square(np.diff(profile)).sum())


def rotate(rgb: np.ndarray, degrees: float, background: str = WHITE) -> np.ndarray:
    """Turn the picture clockwise and enlarge the canvas so nothing is cut off."""
    image = _as_rgb(rgb)
    if not np.isfinite(degrees):
        return image.copy()
    quarters = round(degrees / 90)
    if abs(degrees - 90 * quarters) < 1e-6:
        return np.ascontiguousarray(np.rot90(image, -quarters % 4)).copy()
    matrix, size = turn(degrees, image.shape)
    matrix[:, 2] += matrix[:, :2] @ np.array([0.5, 0.5]) - 0.5  # from pixel corners to pixel centres
    color = tuple(float(v) for v in from_hex(background))
    return cv2.warpAffine(
        image, matrix, size, flags=cv2.INTER_CUBIC, borderMode=cv2.BORDER_CONSTANT, borderValue=color
    )


# --- page ---------------------------------------------------------------------------------------


class PageAnalysis:
    """Measurements of one upright page picture."""

    width: int
    height: int
    paper: str
    text_height: float | None
    rules: list[Rule]
    fills: list[Fill]

    def __init__(self, rgb: np.ndarray) -> None:
        image = _as_rgb(rgb)
        self.height, self.width = image.shape[:2]
        self._page = clean_page(image)
        self.paper = self._page.paper
        self.text_height = None
        self.rules, self.fills = [], []
        holes: list[Box] = []
        if min(self.width, self.height) >= 16:
            self.fills, holes = find_fills(self._page)
        self._contrast = contrast_map(self._page, self.fills, holes)
        self._blur = blur_radius(self._contrast)
        size = median_text_height(self._contrast, self._page.noise)
        if min(self.width, self.height) >= 16:
            self.rules = find_rules(self._page, self._contrast, self._blur)
        self._mask = text_mask(self._contrast, self._page.noise, self._blur, self.rules, size)
        self._ink = TextMap(self._contrast, self._mask, self._page.noise)
        self.text_height = self._ink.text_height

    def place(self, readings: Sequence[Reading], drawings: Sequence[Box] = ()) -> list[Placement]:
        """Find the ink of every reading. Same order and length as the input.

        ``drawings`` are the boxes of signatures and stamps, which may hide parts of the text.
        """
        if not readings:
            return []
        boxes = clean_boxes(readings)
        scale = find_scale(self._ink, boxes, readings)
        boxes = boxes * np.array([*scale, *scale])
        hiding = np.array(drawings, float).reshape(-1, 4) * np.array([*scale, *scale])
        readings, boxes = _without_blanks(readings, boxes)
        angles = [_normal_angle(reading.angle) for reading in readings]
        result: list[Placement | None] = [None] * len(readings)
        blocked = np.zeros(len(self._ink.line), bool)
        for angle in sorted({angle for angle in angles if angle}):
            chosen = [index for index, value in enumerate(angles) if value == angle]
            frame = turned_frame(self._page, self._contrast, self._mask, angle)
            turned = [readings[index] for index in chosen]
            guess = turned_boxes(frame, boxes[chosen], turned, angle)
            placed = self._place_in(frame, guess, turned, None)
            for index, placement in zip(chosen, placed, strict=True):
                result[index] = placement
                if placement.found:
                    blocked |= self._inside(placement.box, angle)
        upright = [index for index, value in enumerate(angles) if not value]
        frame = Frame(self._ink, self._page.rgb, np.array([[1.0, 0, 0], [0, 1.0, 0]]))
        placed = self._place_in(frame, boxes[upright], [readings[index] for index in upright], blocked)
        for index, placement in zip(upright, placed, strict=True):
            x0, y0, x1, y1 = boxes[index]
            crossing = (hiding[:, 0] < x1) & (hiding[:, 2] > x0) & (hiding[:, 1] < y1) & (hiding[:, 3] > y0)
            if placement.found and crossing.any():
                placement = completed(placement, boxes[index], readings[index])
            result[index] = placement
        texts = [reading.text for reading in readings]
        placements = with_common_sizes([placement for placement in result if placement is not None], texts)
        return with_true_black(placements, texts, 70 if self._page.clean else 100)

    def _inside(self, box: Box, angle: float) -> np.ndarray:
        """Atoms whose centre lies in a box that is turned around its own centre."""
        middle = np.array([(box[0] + box[2]) / 2, (box[1] + box[3]) / 2])
        half = np.array([box[2] - box[0], box[3] - box[1]]) / 2 + 2
        atoms = (self._ink.box[:, :2] + self._ink.box[:, 2:]) / 2 - middle
        radians = np.radians(angle)
        cos, sin = np.cos(radians), np.sin(radians)
        turned = np.stack(
            [atoms[:, 0] * cos + atoms[:, 1] * sin, atoms[:, 1] * cos - atoms[:, 0] * sin], axis=1
        )
        return (np.abs(turned) <= half).all(axis=1)

    def _place_in(
        self, frame: Frame, boxes: np.ndarray, readings: Sequence[Reading], blocked: np.ndarray | None
    ) -> list[Placement]:
        ink = frame.ink
        runs, boxes = locate(ink, boxes, readings, blocked)
        placements = []
        for run, box, reading in zip(runs, boxes, readings, strict=True):
            if run is None:
                placements.append(self._missing(frame, box, reading.text))
                continue
            exact, found, parts = measure(ink, run, reading, self._blur)
            x0, y0 = int(exact[0]), int(exact[1])
            x1, y1 = math.ceil(exact[2]), math.ceil(exact[3])
            window = (slice(y0, y1), slice(x0, x1))
            mask = np.isin(ink.labels[window], parts)
            on_page = _moved(frame, exact)
            background = background_color(self.fills, self.paper, on_page, frame.rgb[window], mask)
            behind = from_hex(background or self.paper)
            placements.append(
                Placement(
                    box=on_page,
                    baseline=round(found.baseline - exact[1], 2),
                    font_size=round(found.size, 2),
                    color=ink_color(
                        frame.rgb[window], ink.contrast[window], mask, behind, found.size, self._blur
                    ),
                    background=background,
                    found=True,
                    size_error=found.error,
                    anchor=found.anchor,
                )
            )
        return placements

    def _missing(self, frame: Frame, box: np.ndarray, text: str) -> Placement:
        """The model's own box, kept inside the page."""
        x0, y0, x1, y1 = _moved(frame, tuple(float(v) for v in box))
        x0, x1 = (min(max(v, 0.0), float(self.width)) for v in (x0, x1))
        y0, y1 = (min(max(v, 0.0), float(self.height)) for v in (y0, y1))
        baseline, size = y0 + 0.8 * (y1 - y0), 0.85 * (y1 - y0)
        if self.text_height and (marks := marks_only(text, y0, y1, self.text_height)):
            baseline, size = marks.baseline, marks.size
        return Placement(
            (x0, y0, x1, y1), round(baseline - y0, 2), round(max(1.0, size), 2), "#000000", None, False
        )

    def uncovered(self, covered: Sequence[Box], watermarks: Sequence[tuple[Box, float]] = ()) -> list[Box]:
        """Text-like ink outside all covered boxes, joined into regions.

        ``watermarks`` are large texts with normal text on top, each with its box before rotation and
        its angle. They explain only ink of about their own size.
        """
        explained = np.zeros(len(self._ink.box), bool)
        for box, angle in watermarks:
            large = self._ink.box[:, 3] - self._ink.box[:, 1] > 0.4 * (box[3] - box[1])
            explained |= large & self._inside(box, angle)
        return self._ink.uncovered(covered, explained)

    def cut_out(self, box: Box, erase: Sequence[Box] = (), transparent: bool = False) -> np.ndarray:
        """RGBA copy of a part of the page.

        ``transparent`` turns paper into transparency, for stamps and signatures. ``erase`` removes
        dark printed text inside those boxes but keeps coloured ink.
        """
        x0, y0, x1, y1 = self._pixels(box)
        rgb = self._page.rgb[y0:y1, x0:x1].copy()
        contrast = self._contrast[y0:y1, x0:x1]
        gone = np.zeros(contrast.shape, bool)
        for other in erase:
            ex0, ey0, ex1, ey1 = self._pixels(other)
            left, top, right, bottom = (
                max(ex0, x0) - x0,
                max(ey0, y0) - y0,
                min(ex1, x1) - x0,
                min(ey1, y1) - y0,
            )
            if right <= left or bottom <= top:
                continue
            window = (slice(top, bottom), slice(left, right))
            gone[window] |= _printed_ink(rgb[window], contrast[window])
        if gone.any():
            rgb = cv2.inpaint(rgb, gone.astype(np.uint8), 3, cv2.INPAINT_TELEA)
        if not transparent:
            return np.dstack([rgb, np.full(contrast.shape, 255, np.uint8)])
        return _lift_ink(rgb, contrast, from_hex(self.paper))

    def _pixels(self, box: Box) -> tuple[int, int, int, int]:
        """A box as whole pixels inside the page, at least one pixel large."""
        values = [float(v) if np.isfinite(v) else 0.0 for v in box]
        left, right = sorted((values[0], values[2]))
        top, bottom = sorted((values[1], values[3]))
        x0 = int(min(max(left, 0), self.width - 1))
        y0 = int(min(max(top, 0), self.height - 1))
        x1 = int(np.ceil(min(max(right, x0 + 1), self.width)))
        y1 = int(np.ceil(min(max(bottom, y0 + 1), self.height)))
        return x0, y0, x1, y1


def _without_blanks(readings: Sequence[Reading], boxes: np.ndarray) -> tuple[list[Reading], np.ndarray]:
    """Leave out dots or underscores to write on: on the page they are a ruling line, not letters."""
    boxes, kept = boxes.copy(), list(readings)
    for index, reading in enumerate(readings):
        words = _BLANK.sub("", reading.text)
        if words and words != reading.text:
            font = reading.font or "sans-serif"
            share = ink_width(words, font) / ink_width(reading.text, font)
            boxes[index, 2] = boxes[index, 0] + share * (boxes[index, 2] - boxes[index, 0])
            kept[index] = replace(reading, text=words)
    return kept, boxes


def _normal_angle(angle: float) -> float:
    """Angle in 1..359 rounded to a degree, or 0 for text that is (almost) horizontal."""
    if not np.isfinite(angle):
        return 0.0
    turned = angle % 360
    if min(turned, 360 - turned) < _UPRIGHT:
        return 0.0
    quarter = 90 * round(turned / 90)
    return float(quarter if abs(turned - quarter) < _UPRIGHT else round(turned))


def _moved(frame: Frame, box: Box) -> Box:
    """A frame box moved to its place on the page, still unturned."""
    middle = frame.backward(np.array([[(box[0] + box[2]) / 2, (box[1] + box[3]) / 2]]))[0]
    half_width, half_height = (box[2] - box[0]) / 2, (box[3] - box[1]) / 2
    values = (
        middle[0] - half_width,
        middle[1] - half_height,
        middle[0] + half_width,
        middle[1] + half_height,
    )
    return tuple(round(float(v), 2) for v in values)  # type: ignore[return-value]


def _printed_ink(rgb: np.ndarray, contrast: np.ndarray) -> np.ndarray:
    """Dark, colourless ink including its grey edges."""
    brightest, darkest = brightest_channel(rgb).astype(np.int16), darkest_channel(rgb).astype(np.int16)
    grey = brightest - darkest < 45
    core = grey & (contrast > 110)
    around = cv2.dilate(core.astype(np.uint8), np.ones((5, 5), np.uint8)) > 0
    return core | (around & grey & (contrast > 12))


def _lift_ink(rgb: np.ndarray, contrast: np.ndarray, paper: np.ndarray) -> np.ndarray:
    """Separate ink from paper: the paler a pixel, the more transparent it becomes."""
    difference = np.abs(rgb.astype(np.float32) - paper).max(axis=2)
    strong = float(np.percentile(difference[contrast > 40], 90)) if (contrast > 40).any() else 255.0
    alpha = np.clip((difference - 14) / max(40.0, 0.8 * strong - 14), 0, 1)
    safe = np.maximum(alpha, 0.05)[:, :, None]
    ink = np.clip(paper - (paper - rgb) / safe, 0, 255)
    return np.dstack([ink.astype(np.uint8), np.rint(alpha * 255).astype(np.uint8)])
