"""From the model's approximate boxes to exact boxes, sizes and colours of every reading."""

import itertools
import math
import unicodedata
from collections import Counter
from collections.abc import Sequence
from dataclasses import dataclass, replace
from typing import NamedTuple

import cv2
import numpy as np

from app.vision.image_assign import CAPITAL, Spread, assign, expected_widths, ink_width
from app.vision.image_color import CleanPage
from app.vision.image_text import TextMap
from app.vision.image_types import BLACK, Box, Fill, Placement, Reading, from_hex, ink_hex, to_hex

_CELL = 8
_GREY_STEP = 14
"""Difference in brightness between text printed in black and text printed in grey."""
_FACES = {
    "sans-serif": (CAPITAL, 0.725, 0.523, 0.0),
    "serif": (0.662, 0.68, 0.45, 0.03),
    "monospace": (0.571, 0.625, 0.43, 0.03),
}
"""Height of capitals, of digits and long strokes, and of small letters in font sizes, and how much
worse than sans-serif the width may fit when the kind of font is not known."""
_TALL_SMALL = frozenset("bdfhkl")
_DESCENDERS = frozenset("gjpqy,;()[]{}|/@Q$")
_BOXES = frozenset("☐☑☒□■")


def _by_letter(groups: dict[float, str]) -> dict[str, float]:
    return {letter: value for value, letters in groups.items() for letter in letters.split()}


_MARKS = _by_letter(
    {
        0.59: "' \" ` ´ * ^ ° “ ” ‘ ’",
        0.36: "· • = + ~",
        0.26: "- – — − :",
        0.04: ". …",
        -0.02: ", ;",
        -0.17: "_",
    }
)
"""Height of the middle of small marks above the baseline, in font sizes."""
_HEADLINE = 0.69
"""Height of the middle of the line that joins Bengali and Hindi letters."""
_ABOVE = _by_letter(
    {
        1.08: "র্ र् ী টি ঠি ै ौ औ ँ টৌ ষ্টি ষ্ঠি ট্টি",
        1.03: "ঁ ि ी े ो ई ऐ ओ",
        1.0: "ই ঈ উ ঊ ঐ ঔ ট ঠ ি ৈ ৌ ৗ ্টি ্ঠি कि की",
        0.93: "৳ ं",
        0.83: "ঙ ঙ্কু",
        0.82: "ঙ্ক্ষ",
        0.75: "গ ণ থ ধ প শ ও",
        0.73: "ঙ্খ",
        0.72: "১ ২ ৪ ৫ ৬ ৭ ৮ ৯ १ २ ३ ४ ५ ६ ७ ८ ९ ত্থ হ্ণ ঙ্গ ঙ্ক ন্ধ ল্প শ্ল ঙ্গু ন্ধু ক্ষ্ণ",
        0.71: "গু প্স",
        0.66: "৩",
        0.65: "ং",
        0.63: "ঃ",
        0.6: "০ ०",
    }
)
"""How far letters of Bengali and Hindi reach above the baseline, in font sizes, unless it is 0.73."""
_BELOW = _by_letter(
    {
        0.44: "ড়ু",
        0.33: "জূ ष्ट्र",
        0.3: "দৃ",
        0.26: "ট্ম ড্ব ড্ম ড্রু ট্রু ল্ডু ন্ডু ণ্ডু",
        0.25: "ূ ৃ ্ চু টু ঠু ভু জ্ব ु ू ृ ् ट्ट ডু ঢু গ্দ ল্ভ ट्र ड्र ठ्ठ ड्ड ङ्क ट्ठ দ্ধু ন্ধু",
        0.24: "ঞ্ছ ধ্ম ম্থ ङ्ग ফ্রু ক্রু ক্তু ঙ্কু ट्रे",
        0.23: "প্তু ন্ড্র",
        0.21: "g j p q y { } | ন্থ স্ত্ব",
        0.19: "ু তূ हृ ड़ ढ़ द्द ঙ্গু চ্ছ্ব",
        0.17: "( ) [ ] ড় ঢ় ঞ্জ ট্র ড্র ত্ম স্থ হ্ল তৃ ঞ্ঝ ট্ব জ্র ঙ্খ র্তৃ",
        0.15: "ছ ক্ক ক্ল ফ্ল ব্ল ল্ক ল্প ল্ব इ ई ए ऐ झ ঢ্র জ্ঝ হ্ব স্তু জ্জ্ব ত্ত্ব ন্ত্র ম্ভ্র স্ত্র স্ক্র",
        0.14: "ফ্ট ল্গ ক্ব",
        0.12: "ক্ট গ্ধ ত্ব দ্ধ দ্ব ন্ধ ন্ব প্ত ব্ধ ম্ফ শ্ব স্ল ह , ; / ষ্ফ श्व ष्ट ष्ठ চ্ছু ক্ষ্ণ",
        0.1: "জ ৎ হু জ্জ ট্ট ত্ন দ্ভ ন্ম १ २ ३ ५ ६ ९ স্খ হ্ণ ক্ম গ্ব ज्ञ द्व",
        0.08: "ज़ গ্ম ক্ন ল্ফ",
        0.07: "ঈ ং ক্ত ত্ত দ্দ শ্ন শ্ম ল্ম স্ফ হ্র ব্র ফ্র ম্র द ভ্র ম্ন ক্স ঘ্ন ধ্র গ্গ ন্ত ন্ন প্ন ম্ব শ্ল ষ্ব স্ক স্ব क्ष ञ्ज ব্রু ভ্রু",
        0.05: "এ ঐ ঞ দ फ़ ষ্ক প্র গ্র ক্র ঘ্র স্র ঙ্গ ঙ্ক গ্ল প্প প্ল ञ्च গ্রু ত্রু থ্রু",
        0.04: "চ্ছ ল্ল প্রু",
        0.02: "রু রূ হৃ द्म",
        0.0: "গ ণ প ল শ স শু গু ১ ৫ ৬ ৭ ৮ ৯ ८ रु रू ণ্ড र्क र्म र्य",
        -0.02: "दृ স্ত",
        -0.05: "৪ ४ ७ ঁ জ্ঞ র্ত र्ट",
        -0.09: "০ ৩",
        -0.1: "ळ",
        -0.15: "०",
    }
)
"""How far they reach below the baseline unless it is 0.02. Negative numbers float above it."""


class Measured(NamedTuple):
    """How large a text is printed and where it stands."""

    baseline: float
    """Distance from the top of the page."""
    size: float
    """Font size."""
    error: float
    """How far ``size`` may be off, as a share of it."""
    anchor: float = 0.0
    """The part of the text that was found exactly lies this many font sizes above the baseline."""


def clean_boxes(readings: Sequence[Reading]) -> np.ndarray:
    """Boxes with ordered corners; unusable numbers become an empty box."""
    boxes = np.array([[float(v) for v in reading.box] for reading in readings], float).reshape(-1, 4)
    boxes = np.clip(np.where(np.isfinite(boxes).all(axis=1, keepdims=True), boxes, 0.0), -1e6, 1e6)
    return np.stack(
        [
            np.minimum(boxes[:, 0], boxes[:, 2]),
            np.minimum(boxes[:, 1], boxes[:, 3]),
            np.maximum(boxes[:, 0], boxes[:, 2]),
            np.maximum(boxes[:, 1], boxes[:, 3]),
        ],
        axis=1,
    )


# --- coordinate space ---------------------------------------------------------------------------


def find_scale(ink: TextMap, boxes: np.ndarray, readings: Sequence[Reading]) -> tuple[float, float]:
    """Factors that turn the model's coordinates into pixels of this picture.

    The model may answer in pixels, in 0..1 or 0..1000 units, or in pixels of a smaller copy of the
    picture. The right answer is the one that puts the boxes on text.
    """
    height, width = ink.shape
    valid = (boxes[:, 2] > boxes[:, 0]) & (boxes[:, 3] > boxes[:, 1])
    usable = boxes[valid]
    if not len(usable):
        return 1.0, 1.0
    if usable.max() <= 1.5:
        return float(width), float(height)
    grid = _text_grid(ink)
    if not grid.any():
        return 1.0, 1.0
    total = cv2.integral(grid)
    options = [(1.0, 1.0, 0.06), (width / 1000, height / 1000, 0.05)]
    if len(usable) >= 5:
        options += [(s, s, 0.0) for s in np.geomspace(0.4, 8.0, 130)]
        reach = np.percentile(usable[:, 2], 98), np.percentile(usable[:, 3], 98)
        options.append((ink.box[:, 2].max() / reach[0], ink.box[:, 3].max() / reach[1], -0.02))
    letter = ink.text_height or ink.letter_height
    widths = expected_widths(readings)[valid] * letter / CAPITAL
    wide = np.log((usable[:, 2] - usable[:, 0]) / widths)
    high = np.log((usable[:, 3] - usable[:, 1]) / (1.2 * letter))
    scores = []
    for sx, sy, bonus in options:
        # Boxes in the wrong unit have the wrong size for their text, even where they hit ink.
        misfit = np.median(np.abs(wide + math.log(sx)) + np.abs(high + math.log(sy)))
        scores.append(_scale_score(grid, total, usable, sx, sy) + bonus - 0.2 * min(2.0, float(misfit)))
    best = options[int(np.argmax(scores))]
    return float(best[0]), float(best[1])


def _text_grid(ink: TextMap) -> np.ndarray:
    """Coarse picture of where text is, with word gaps closed."""
    height, width = ink.shape
    grid = np.zeros((height // _CELL + 1, width // _CELL + 1), np.uint8)
    cells = (
        np.stack([ink.box[:, 0], ink.box[:, 1], ink.box[:, 2] + 0.6 * ink.height, ink.box[:, 3]], axis=1)
        / _CELL
    )
    for x0, y0, x1, y1 in np.rint(cells).astype(int).tolist():
        grid[y0 : max(y1, y0 + 1), x0 : max(x1, x0 + 1)] = 1
    return grid


def _scale_score(grid: np.ndarray, total: np.ndarray, boxes: np.ndarray, sx: float, sy: float) -> float:
    """Balance of 'boxes contain text' and 'text is inside boxes'."""
    rows, cols = grid.shape
    cells = np.rint(boxes * np.array([sx, sy, sx, sy]) / _CELL).astype(np.int64)
    outside = (
        (cells[:, 0] >= cols) | (cells[:, 1] >= rows) | (cells[:, 2] > cols + 4) | (cells[:, 3] > rows + 4)
    )
    if outside.mean() > 0.2:
        return 0.0
    x0, x1 = np.clip(cells[:, 0], 0, cols - 1), np.clip(np.maximum(cells[:, 2], cells[:, 0] + 1), 1, cols)
    y0, y1 = np.clip(cells[:, 1], 0, rows - 1), np.clip(np.maximum(cells[:, 3], cells[:, 1] + 1), 1, rows)
    area = np.maximum((x1 - x0) * (y1 - y0), 1)
    inside = total[y1, x1] - total[y0, x1] - total[y1, x0] + total[y0, x0]
    density = float((np.maximum(inside, 0) / area).mean())
    painted = np.zeros_like(grid)
    for left, top, right, bottom in zip(x0.tolist(), y0.tolist(), x1.tolist(), y1.tolist(), strict=True):
        painted[top:bottom, left:right] = 1
    recall = float((painted & grid).sum() / grid.sum())
    return 2 * density * recall / max(density + recall, 1e-6)


# --- placing horizontal text --------------------------------------------------------------------


def locate(
    ink: TextMap, boxes: np.ndarray, readings: Sequence[Reading], blocked: np.ndarray | None = None
) -> tuple[list[tuple[int, int] | None], np.ndarray]:
    """Runs of atoms for all readings, and the boxes after correcting the model's systematic error."""
    letter = ink.text_height or ink.letter_height or 10.0
    boxes = _untangle(boxes, letter)
    spread = Spread(x=0.9 * letter, y=0.7 * letter)
    runs = assign(ink, boxes, readings, spread, blocked)
    for _ in range(2):
        boxes, spread = _recalibrate(ink, boxes, readings, runs, letter)
        runs = assign(ink, boxes, readings, spread, blocked)
    runs = _complete(ink, boxes, readings, runs, blocked)
    return _rescue(ink, boxes, runs, letter), boxes


def _untangle(boxes: np.ndarray, letter: float) -> np.ndarray:
    """Use the order of the readings: text below other text also comes later in the list.

    The model reports lines in reading order even when it misjudges their height by a line or more.
    Where two boxes in one column contradict that order they trade heights. Lists that are not in
    reading order at all are left alone.
    """
    count = len(boxes)
    if count < 3:
        return boxes
    middle = (boxes[:, 1] + boxes[:, 3]) / 2
    width = boxes[:, 2] - boxes[:, 0]
    shared = np.minimum(boxes[:, 2][:, None], boxes[:, 2]) - np.maximum(boxes[:, 0][:, None], boxes[:, 0])
    column = np.triu(shared > 0.35 * np.minimum(width[:, None], width), 1)
    below = middle[None, :] - middle[:, None]
    clear = column & (np.abs(below) > 4 * letter)
    if not column.any() or (clear.any() and (below[clear] > 0).mean() < 0.9):
        return boxes
    # A stamp or note that was simply added at the end of the list says nothing about order.
    early = clear & (below < 0)
    while early.any():
        contradicted = early.sum(axis=0) + early.sum(axis=1)
        stray = int(np.flatnonzero(contradicted == contradicted.max())[-1])
        for pairs in (early, column):
            pairs[stray] = pairs[:, stray] = False
    for _ in range(4 * count):
        wrong = (
            column & (middle[None, :] < middle[:, None]) & (middle[:, None] - middle[None, :] < 5 * letter)
        )
        if not wrong.any():
            break
        first, second = np.nonzero(wrong)
        pair = int(np.argmin(second - first))
        a, b = int(first[pair]), int(second[pair])
        middle[a], middle[b] = middle[b], middle[a]
    move = middle - (boxes[:, 1] + boxes[:, 3]) / 2
    boxes = boxes.copy()
    boxes[:, [1, 3]] += move[:, None]
    return boxes


def _complete(
    ink: TextMap,
    boxes: np.ndarray,
    readings: Sequence[Reading],
    runs: list[tuple[int, int] | None],
    blocked: np.ndarray | None,
) -> list[tuple[int, int] | None]:
    """Give words that nobody claimed to the reading beside them when its text is long enough."""
    used = np.zeros(len(ink.line), bool) if blocked is None else blocked.copy()
    for run in runs:
        if run is not None:
            used[run[0] : run[1] + 1] = True
    gaps = ink.gaps()
    widths = expected_widths(readings)
    result = list(runs)
    for index, run in enumerate(runs):
        if run is None:
            continue
        first, last = run
        height = ink.height[first]
        longest = 1.3 * max(widths[index], 0.6 * len(readings[index].text.strip())) * height / CAPITAL
        left, right = boxes[index, 0] - height, boxes[index, 2] + height
        for step in (1, -1):
            start, end = first, last
            while True:
                ahead = end + 1 if step > 0 else start - 1
                if not 0 <= ahead < len(used) or used[ahead]:
                    break
                gap = gaps[ahead] if step > 0 else gaps[start]
                if gap > 1.6 * height:
                    break
                start, end = (start, ahead) if step > 0 else (ahead, end)
            x0, x1 = ink.box[start, 0], ink.box[end, 2]
            if (start, end) != (first, last) and (x1 - x0 <= longest or (x0 >= left and x1 <= right)):
                first, last = start, end
                used[first : last + 1] = True
        result[index] = (first, last)
    return result


def _run_boxes(ink: TextMap, runs: Sequence[tuple[int, int]]) -> np.ndarray:
    return np.array(
        [[ink.box[a, 0], ink.baseline[a] - ink.height[a], ink.box[b, 2], ink.baseline[a]] for a, b in runs]
    )


def _recalibrate(
    ink: TextMap,
    boxes: np.ndarray,
    readings: Sequence[Reading],
    runs: list[tuple[int, int] | None],
    letter: float,
) -> tuple[np.ndarray, Spread]:
    """Learn offset, scale, local drift and random error from the readings placed so far."""
    placed = np.array([index for index, run in enumerate(runs) if run is not None], int)
    if len(placed) < 4:
        return boxes, Spread(x=0.9 * letter, y=0.7 * letter)
    found = _run_boxes(ink, [run for run in runs if run is not None])
    guess = boxes[placed]
    boxes = boxes.copy()
    noise = []
    for axis, extent in ((0, ink.shape[1]), (1, ink.shape[0])):
        at = (guess[:, axis] + guess[:, axis + 2]) / 2
        error = (found[:, axis] + found[:, axis + 2]) / 2 - at
        offset, slope = _shift(at / extent - 0.5, error, letter, extent)
        boxes[:, [axis, axis + 2]] += offset + slope * (boxes[:, [axis, axis + 2]] / extent - 0.5)
        noise.append(error - offset - slope * (at / extent - 0.5))
    drift = _local_drift(guess, np.stack(noise, axis=1))
    if drift is not None:
        centers = (boxes[:, :2] + boxes[:, 2:]) / 2
        move = drift(centers)
        boxes += np.concatenate([move, move], axis=1)
    residual = found[:, [0, 2, 1, 3]] - boxes[placed][:, [0, 2, 1, 3]]
    x_error = 1.4826 * float(np.median(np.abs(residual[:, :2])))
    y_error = 1.4826 * float(np.median(np.abs(residual[:, 2:].mean(axis=1))))
    sizes = np.array([ink.height[runs[i][0]] for i in placed]) / CAPITAL
    ratio = np.median((found[:, 2] - found[:, 0]) / (expected_widths(readings)[placed] * sizes))
    return boxes, Spread(
        x=float(np.clip(x_error, 0.25 * letter, 2.0 * letter)),
        y=float(np.clip(y_error, 0.22 * letter, 1.4 * letter)),
        width_ratio=float(np.clip(ratio, 0.8, 1.25)),
    )


def _shift(at: np.ndarray, error: np.ndarray, letter: float, extent: int) -> tuple[float, float]:
    """Robust line through the errors, held near zero when there is little evidence."""
    weight = np.ones(len(at))
    offset = slope = 0.0
    for _ in range(4):
        spread = max(1.0, 1.4826 * float(np.median(np.abs(error - offset - slope * at))))
        terms = np.stack([np.ones(len(at)), at], axis=1)
        scaled = terms * weight[:, None] / spread**2
        prior = np.diag([1 / letter**2, 1 / (0.02 * extent) ** 2])
        offset, slope = np.linalg.solve(terms.T @ scaled + prior, scaled.T @ error)
        weight = 1 / np.maximum(1, np.abs(error - offset - slope * at) / (1.5 * spread))
    return float(offset), float(slope)


def _local_drift(boxes: np.ndarray, error: np.ndarray):
    """Smooth map of errors that neighbouring boxes share; None when errors are independent."""
    count = len(boxes)
    if count < 20:
        return None
    centers = (boxes[:, :2] + boxes[:, 2:]) / 2

    def smooth(points: np.ndarray, skip_self: bool) -> np.ndarray:
        distance = np.abs(points[:, None] - centers[None]).sum(axis=2)
        if skip_self:
            np.fill_diagonal(distance, np.inf)
        nearest = np.argpartition(distance, 8, axis=1)[:, :9]
        return np.median(error[nearest], axis=1)

    before, after = np.abs(error).mean(), np.abs(error - smooth(centers, True)).mean()
    if after > 0.75 * before:
        return None
    return lambda points: smooth(points, False)


def _rescue(
    ink: TextMap, boxes: np.ndarray, runs: list[tuple[int, int] | None], letter: float
) -> list[tuple[int, int] | None]:
    """Readings nothing fitted well take unclaimed ink that lies inside their own box."""
    used = np.zeros(len(ink.line), bool)
    for run in runs:
        if run is not None:
            used[run[0] : run[1] + 1] = True
    middle = ink.baseline - ink.height / 2
    center_x = (ink.box[:, 0] + ink.box[:, 2]) / 2
    for index, run in enumerate(runs):
        if run is not None or not len(used):
            continue
        x0, y0, x1, y1 = boxes[index]
        inside = ~used & (center_x > x0) & (center_x < x1)
        inside &= (middle > min(y0, (y0 + y1) / 2 - 0.5 * letter)) & (
            middle < max(y1, (y0 + y1) / 2 + 0.5 * letter)
        )
        atoms = np.flatnonzero(inside)
        if not len(atoms):
            continue
        pieces = np.split(atoms, np.flatnonzero((np.diff(atoms) != 1) | (np.diff(ink.line[atoms]) != 0)) + 1)
        best = max(pieces, key=lambda piece: ink.box[piece[-1], 2] - ink.box[piece[0], 0])
        width = ink.box[best[-1], 2] - ink.box[best[0], 0]
        if width < 0.35 * (x1 - x0):
            continue
        runs[index] = (int(best[0]), int(best[-1]))
        used[best[0] : best[-1] + 1] = True
    return runs


# --- measuring one placed reading ---------------------------------------------------------------


def _script(text: str) -> str:
    """Script of most letters. It decides how letters sit on the line."""
    scripts = Counter(_script_of(char) for char in text if char.isalnum())
    return max(scripts, key=lambda script: scripts[script], default="latin")


def _script_of(char: str) -> str:
    code = ord(char)
    if 0x0900 <= code <= 0x09FF:
        return "joined"
    if char.isdigit():
        return "latin"  # Digits are as high as Latin capitals.
    if 0x0A00 <= code <= 0x0DFF:
        return "indic"
    if 0x0600 <= code <= 0x08FF or 0xFB50 <= code <= 0xFEFF:
        return "arabic"
    return "cjk" if unicodedata.east_asian_width(char) in ("W", "F") else "latin"


def measure(
    ink: TextMap, run: tuple[int, int], reading: Reading, blur: float
) -> tuple[Box, Measured, np.ndarray]:
    """Tight box, size and place of one run of letters, and its ink parts."""
    first, last = run
    parts = np.concatenate(ink.members[first : last + 1])
    box = ink.box[first : last + 1]
    x0, y0, x1, y1 = (float(v) for v in (*box[:, :2].min(axis=0), *box[:, 2:].max(axis=0)))
    # Blur makes every letter a little larger on all sides.
    edge = 0.5 * blur if blur > 0.3 and min(x1 - x0, y1 - y0) > 4 * blur else 0.0
    exact = (x0 + edge, y0 + edge, x1 - edge, y1 - edge)
    text = reading.text.strip()
    rows = np.isin(ink.labels[int(y0) : int(y1), int(x0) : int(x1)], parts).sum(axis=1)
    if _script(text) == "joined":
        headline = _headline(rows, float((box[:, 2] - box[:, 0]).sum()))
        found = _joined_letters(text, exact, None if headline is None else y0 + headline)
    else:
        tops = ink.parts[parts, 1] + edge
        bottoms = ink.parts[parts, 1] + ink.parts[parts, 3] - edge
        line = float(ink.baseline[first]) - edge, max(1.0, float(ink.height[first]) - 2 * edge)
        found = _free_letters(text, reading, exact, tops, bottoms, line, y0 + _drop(rows))
    return exact, found._replace(size=max(found.size, 1.0)), parts


def _drop(rows: np.ndarray) -> float:
    """Row at which most letters end: below it there is much less ink than above it.

    ``rows`` is the ink in every row of pixels.
    """
    start = len(rows) // 2
    drop = -np.diff(rows[start:].astype(float), append=0.0)
    drop[int(0.9 * len(rows)) - start :] = 0  # the end of the lowest letters
    peak = int(np.argmax(drop))
    around = np.maximum(drop[max(0, peak - 1) : peak + 2], 0)
    return start + 1 + float(np.average(np.arange(len(around)), weights=around + 1e-6)) + max(0, peak - 1)


def _headline(rows: np.ndarray, width: float) -> float | None:
    """Middle of the line that joins Bengali and Hindi letters at the top, when there is one.

    ``rows`` is the ink in every row of pixels, ``width`` that of all words together.
    """
    upper = rows[: max(1, round(0.65 * len(rows)))]
    peak = int(np.argmax(upper))
    if upper[peak] < 0.75 * width:
        return None
    weaker = np.flatnonzero(rows < 0.7 * rows[peak])
    start = weaker[weaker < peak].max(initial=-1) + 1
    return float(start + weaker[weaker > peak].min(initial=len(rows))) / 2


def _joined_letters(text: str, box: Box, headline: float | None) -> Measured:
    """Size of Bengali and Hindi text: its letters tell how far their ink reaches up and down."""
    above, below = _reach(text, _ABOVE, 0.73), _reach(text, _BELOW, 0.02)
    height = box[3] - box[1]
    size = height / (above + below)
    if headline is not None and any(char.isalpha() for char in text):
        baseline = headline + _HEADLINE * size
        if abs(baseline + below * size - box[3]) > 0.12 * size:
            # Dirt or an underline was counted as part of the letters. Their headline is still right.
            return Measured(baseline, size, 0.3, _HEADLINE)
    error = min(max(1 / max(height, 1.0), 0.04), 0.1)
    return Measured(box[3] - below * size, size, error, (above - below) / 2)


def _reach(text: str, table: dict[str, float], otherwise: float) -> float:
    """Largest number that the table gives to a letter, or to joined letters, of the text.

    A sign that joins two letters is not drawn.
    """
    largest, at = -1.0, 0
    while at < len(text):
        length = next((size for size in (5, 4, 3, 2) if text[at : at + size] in table), 1)
        letter = text[at : at + length]
        at += length
        joins = letter in "\u09cd\u094d" and text[at : at + 1].isalpha()
        if not joins and not letter.isspace() and (letter in table or letter not in _MARKS):
            largest = max(largest, table.get(letter, otherwise))
    return largest


def _letters(text: str) -> list[str]:
    return [char for char in text if not (char.isspace() or char in _MARKS or unicodedata.combining(char))]


def marks_only(text: str, top: float, bottom: float, line_height: float) -> Measured | None:
    """Place of a text of dashes, dots and the like; None for any other text.

    Marks do not tell how large they are printed, but how high they stand on the line is known.
    """
    marks = [_MARKS.get(char, 0.36) for char in text if not char.isspace()]
    if not marks or _letters(text):
        return None
    size, anchor = line_height / CAPITAL, float(np.mean(marks))
    return Measured((top + bottom) / 2 + anchor * size, size, 0.3, anchor)


def _free_letters(
    text: str,
    reading: Reading,
    box: Box,
    tops: np.ndarray,
    bottoms: np.ndarray,
    line: tuple[float, float],
    drop: float,
) -> Measured:
    """Size of text whose letters stand side by side.

    ``tops`` and ``bottoms`` belong to the ink parts, ``line`` is baseline and capital height, ``drop``
    is the row at which most of the ink ends.
    """
    line_baseline, line_height = line
    heights = bottoms - tops
    tall = heights >= 0.45 * float(heights.max())
    script = _script(text)
    letters = _letters(text)
    if not letters:
        found = marks_only(text, box[1], box[3], line_height)
        return found or Measured(line_baseline, line_height / CAPITAL, 0.3)
    if set(letters) <= _BOXES:
        return Measured(box[3], (box[3] - box[1]) / 0.7, 0.05)
    if script == "cjk":
        size = float(np.percentile(heights[tall], 85)) / 0.93
        return Measured(box[3] - 0.08 * size, size, 0.05)
    if script == "arabic":
        return Measured(line_baseline, max(line_height / 0.62, (box[3] - box[1]) / 1.05), 0.1)
    descending = sum(char in _DESCENDERS for char in letters) / len(letters)
    # From top to bottom: letters on the baseline, then those below it.
    lowest = np.sort(bottoms[tall])
    baseline = float(lowest[min(int((1 - min(descending, 0.9)) / 2 * len(lowest)), len(lowest) - 1)])
    if set(letters) <= set("gpqy"):
        baseline -= 0.29 * (baseline - box[1])
    elif descending and len(lowest) < 0.6 * len(letters):
        # Letters touch, so the bottoms are mostly those of the letters below the line.
        baseline = min(baseline, drop)
    if descending >= 0.45 and abs(line_baseline - baseline) < 0.5 * line_height:
        baseline = min(baseline, line_baseline)
    above = np.sort(baseline - tops[tall])[::-1]
    if script == "indic":
        return Measured(baseline, float(np.median(above)) / 0.6, 0.1)
    # The tallest letters are compared with the kind of letter they must be. Dollar signs are taller.
    tallest = [
        char
        for char in letters
        if char in _TALL_SMALL or char.isupper() or not (char.islower() or char in _DESCENDERS)
    ]
    share = (letters.count("$") + 0.5 * (len(tallest) or len(letters))) / len(letters)
    height = float(above[min(len(above) - 1, int(share * len(above)))])
    kind = 2 if not tallest else int(sum(char.isupper() for char in tallest) < 0.5 * len(tallest))
    return Measured(baseline, *_font_size(height, kind, reading, box[2] - box[0]))


def _font_size(height: float, kind: int, reading: Reading, width: float) -> tuple[float, float]:
    """Font size from the letter height, and its possible error as a share of it.

    ``kind`` says which column of ``_FACES`` the height belongs to. When a font explains height and
    width together, the width, being much longer, gives the more exact size.
    """
    text = reading.text.strip()
    faces = {reading.font: _FACES[reading.font]} if reading.font in _FACES else _FACES
    error = min(max(0.8 / max(height, 1.0), 0.03), 0.1)
    best, smallest = (height / next(iter(faces.values()))[kind], error), math.inf
    if len(text) < 3 or width <= 0:
        return best
    for category, (*shares, handicap) in faces.items():
        size, fitting = height / shares[kind], width / ink_width(text, category, reading.bold)
        off = abs(math.log(fitting / size))
        if off + handicap < smallest:
            # A typewriter gives every letter the same width, so that width is worth more.
            limit = (3 if category == "monospace" else 2) * error
            best = (fitting, 0.025) if off < limit else (size, error)
            smallest = off + handicap
    return best


def completed(placement: Placement, seen: np.ndarray, reading: Reading) -> Placement:
    """A text that a signature or stamp touches, so that a part of its ink was not recognised.

    What is missing comes from the box in which the model saw the text.
    """
    x0, y0, x1, y1 = (float(v) for v in seen)
    left, top, right, bottom = placement.box
    size = (x1 - x0) / ink_width(reading.text, reading.font or "sans-serif", reading.bold)
    whole = right - left >= 0.88 * (x1 - x0)
    if placement.font_size >= 0.75 * size:
        if not whole:
            placement = replace(placement, box=(min(left, x0), top, max(right, x1), bottom))
        # Strokes through the letters make them look smaller than their width says.
        return (
            placement if placement.font_size >= 0.87 * size else replace(placement, font_size=round(size, 2))
        )
    return replace(
        placement,
        box=(min(left, x0), y0, max(right, x1), y1),
        baseline=round(0.8 * (y1 - y0), 2),
        font_size=round(size, 2),
        anchor=0.0,
    )


def with_common_sizes(placements: Sequence[Placement], texts: Sequence[str]) -> list[Placement]:
    """The same placements with the few font sizes that the page is really set in.

    Every text takes the size that most of the page agrees on within the accuracy of its own size. It
    grows or shrinks around the part of it that was found exactly.
    """
    found = [index for index, placement in enumerate(placements) if placement.found]
    size = np.log([placements[index].font_size for index in found])
    error = np.array([placements[index].size_error for index in found])
    length = np.array([len(texts[index].strip()) + 1.0 for index in found])
    fits = np.abs(size[:, None] - size) <= error
    result = list(placements)
    waiting = np.ones(len(found), bool)
    while waiting.any():
        support = np.where(waiting, fits[:, waiting] @ length[waiting], -1)
        group = waiting & fits[int(np.argmax(support))]
        common = float(np.exp(np.average(size[group], weights=(length / error**2)[group])))
        for member in np.flatnonzero(group):
            old = placements[found[member]]
            baseline = old.baseline + old.anchor * (common - old.font_size)
            result[found[member]] = replace(old, font_size=round(common, 2), baseline=round(baseline, 2))
        waiting &= ~group
    return result


def ink_color(
    rgb: np.ndarray,
    contrast: np.ndarray,
    mask: np.ndarray,
    surface: np.ndarray,
    size: float,
    blur: float,
) -> str:
    """Colour in the core of the strokes, corrected for paper that shines through blurred strokes."""
    strength = contrast[mask]
    if not len(strength):
        return BLACK
    core = mask & (contrast >= max(1.0, 0.92 * float(np.percentile(strength, 92))))
    color = np.median(rgb[core], axis=0)
    kept = _kept_strength(mask, size, blur)
    return ink_hex(np.clip(surface - (surface - color) / kept, 0, 255), surface, black=0)


def with_true_black(placements: Sequence[Placement], texts: Sequence[str], limit: float) -> list[Placement]:
    """The same placements with plain black for everything that was printed in black.

    Scans show black ink as some dark grey. How dark differs from scan to scan, so the darkest group of
    greys on the page counts as black, up to ``limit``. Text that is clearly lighter was printed in grey.
    """
    greys: list[tuple[float, int]] = []
    for placement, text in zip(placements, texts, strict=True):
        color = from_hex(placement.color)
        if placement.found and color.max() < limit and color.max() - color.min() < 30:
            greys.append((float(color.max()), len(text)))
    greys.sort()
    total, seen = sum(length for _, length in greys), 0
    for (level, length), (following, _) in itertools.pairwise(greys):
        seen += length
        if following - level >= _GREY_STEP and seen >= 0.15 * total:
            limit = following
            break

    def is_black(placement: Placement) -> bool:
        color = from_hex(placement.color)
        return bool(color.max() < limit and color.max() - color.min() < 30)

    return [replace(p, color=BLACK) if p.found and is_black(p) else p for p in placements]


def _kept_strength(mask: np.ndarray, size: float, blur: float) -> float:
    """Share of its contrast that a stroke keeps in its middle when the picture is blurred."""
    if blur < 0.3:
        return 1.0
    inner = cv2.erode(np.pad(mask, 1).astype(np.uint8), np.ones((3, 3), np.uint8))
    area = int(np.count_nonzero(mask))
    seen = 2 * area / max(1, area - int(np.count_nonzero(inner)))
    # Blur also widens the stroke. The constants are fitted to pictures of known text and blur.
    spread = (blur**2 + 0.4) ** 0.5
    stroke = max(seen**2 - (1.6 * spread) ** 2, 0.0) ** 0.5
    return max(0.45, math.erf(0.42 * min(stroke, 0.115 * size) / spread))


def background_color(
    fills: Sequence[Fill], paper: str, box: Box, rgb: np.ndarray, mask: np.ndarray
) -> str | None:
    """Colour behind the text when it is not plain paper.

    ``box`` is the place on the page, ``rgb`` and ``mask`` are the pixels and the ink inside it.
    """
    center_x, center_y = (box[0] + box[2]) / 2, (box[1] + box[3]) / 2
    plain = from_hex(paper)
    for fill in reversed(fills):  # smallest, and therefore topmost, last
        x0, y0, x1, y1 = fill.box
        if x0 <= center_x <= x1 and y0 <= center_y <= y1:
            return fill.color if np.abs(from_hex(fill.color) - plain).max() > 3 else None
    around = rgb[cv2.dilate(mask.astype(np.uint8), np.ones((5, 5), np.uint8)) == 0]
    if len(around) < 20:
        return None
    color = np.median(around, axis=0)
    return to_hex(color) if np.abs(color - plain).max() > 24 else None


# --- turned text --------------------------------------------------------------------------------


@dataclass(frozen=True)
class Frame:
    """The page turned so that text of one angle runs from left to right."""

    ink: TextMap
    rgb: np.ndarray
    matrix: np.ndarray
    """2x3 affine from page pixels to frame pixels."""

    def forward(self, points: np.ndarray) -> np.ndarray:
        return points @ self.matrix[:, :2].T + self.matrix[:, 2]

    def backward(self, points: np.ndarray) -> np.ndarray:
        return (points - self.matrix[:, 2]) @ np.linalg.inv(self.matrix[:, :2]).T


def turn(degrees: float, shape: tuple[int, ...]) -> tuple[np.ndarray, tuple[int, int]]:
    """Affine that turns a picture clockwise without cutting it, and the new (width, height)."""
    height, width = shape[:2]
    angle = math.radians(degrees)
    cos, sin = math.cos(angle), math.sin(angle)
    new_width = max(1, math.ceil(abs(width * cos) + abs(height * sin) - 1e-6))
    new_height = max(1, math.ceil(abs(width * sin) + abs(height * cos) - 1e-6))
    matrix = np.array([[cos, -sin, 0.0], [sin, cos, 0.0]])
    matrix[:, 2] = np.array([new_width / 2, new_height / 2]) - matrix[:, :2] @ np.array(
        [width / 2, height / 2]
    )
    return matrix, (new_width, new_height)


def turned_frame(page: CleanPage, contrast: np.ndarray, mask: np.ndarray, angle: float) -> Frame:
    """Turn the ink of the page back by ``angle`` so its text becomes horizontal."""
    text_ink = np.where(mask > 0, contrast, 0).astype(np.uint8)
    quarter = round(angle / 90)
    if abs(angle - 90 * quarter) < 1:
        matrix, _ = turn(-90 * quarter, contrast.shape)
        turns = quarter % 4
        ink = np.ascontiguousarray(np.rot90(text_ink, turns))
        rgb = np.ascontiguousarray(np.rot90(page.rgb, turns))
        solid = np.ascontiguousarray(np.rot90(mask, turns))
        return Frame(TextMap(ink, solid, page.noise), rgb, matrix)
    matrix, size = turn(-angle, contrast.shape)
    # warpAffine addresses pixel centres, the matrix pixel corners.
    centers = matrix.copy()
    centers[:, 2] += matrix[:, :2] @ np.array([0.5, 0.5]) - 0.5
    ink = cv2.warpAffine(text_ink, centers, size, flags=cv2.INTER_LINEAR)
    paper = tuple(float(v) for v in from_hex(page.paper))
    rgb = cv2.warpAffine(
        page.rgb, centers, size, flags=cv2.INTER_LINEAR, borderMode=cv2.BORDER_CONSTANT, borderValue=paper
    )
    strongest = cv2.dilate(ink, np.ones((15, 15), np.uint8))
    solid = (ink >= np.maximum(26, 0.38 * strongest)).astype(np.uint8)
    return Frame(TextMap(ink, solid, page.noise), rgb, matrix)


def turned_boxes(frame: Frame, boxes: np.ndarray, readings: Sequence[Reading], angle: float) -> np.ndarray:
    """The model's boxes in frame coordinates.

    A box normally encloses the turned text as it is seen on the page. For quarter turns a box that
    is still wide while the text is upright was given before rotation, so it is kept as it is.
    """
    centers = frame.forward((boxes[:, :2] + boxes[:, 2:]) / 2)
    seen_width, seen_height = boxes[:, 2] - boxes[:, 0], boxes[:, 3] - boxes[:, 1]
    cos, sin = abs(math.cos(math.radians(angle))), abs(math.sin(math.radians(angle)))
    if min(cos, sin) < 0.02:
        width, height = (seen_height, seen_width) if sin > cos else (seen_width, seen_height)
        flipped = (width < height) & (np.array([len(reading.text.strip()) for reading in readings]) > 2)
        width, height = np.where(flipped, height, width), np.where(flipped, width, height)
    else:
        letters = expected_widths(readings) * 0.8
        # Seen size = width * (cos, sin) + height * (sin, cos), with width = letters * height.
        height = (seen_width + seen_height) / ((letters + 1) * (cos + sin))
        width = letters * height
    half = np.stack([width, height], axis=1) / 2
    return np.concatenate([centers - half, centers + half], axis=1)
