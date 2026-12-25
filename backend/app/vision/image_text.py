"""Printed text as geometry: letters, the atoms they form, and the lines the atoms stand on."""

from collections.abc import Sequence
from dataclasses import dataclass

import cv2
import numpy as np

from app.vision.image_rules import paint_rules
from app.vision.image_types import Box, Rule

_LARGEST = 7.0
"""Ink parts taller than this many letter heights are pictures, not text."""


def text_mask(
    contrast: np.ndarray, noise: float, blur: float, rules: Sequence[Rule], text_size: float
) -> np.ndarray:
    """Pixels of ink strokes without ruling lines.

    A pixel is ink when it reaches a share of the strongest ink around it, so blurred edges of
    dark letters are cut off while pale letters are kept whole.
    """
    window = max(5, round(0.6 * text_size)) | 1
    strongest = cv2.dilate(contrast, np.ones((window, window), np.uint8))
    needed = np.maximum(
        cv2.convertScaleAbs(strongest, alpha=0.38), np.uint8(min(200.0, max(26.0, 6 * noise)))
    )
    mask = (contrast >= needed).astype(np.uint8)
    if not rules:
        return mask
    solid = [rule for rule in rules if rule.style == "solid"]
    # Rules look wider than they are when the picture is blurred.
    rows, columns = paint_rules(contrast.shape, solid, 1 + 0.5 * blur)
    broken = paint_rules(contrast.shape, [rule for rule in rules if rule.style != "solid"], 2)
    kept = np.where((rows | columns | broken[0] | broken[1]) > 0, 0, mask).astype(np.uint8)
    # Letters that cross a rule were cut in two; reconnect them where ink continues on both sides.
    for lines, vertical in ((rows, True), (columns, False)):
        size = 2 * round(max((rule.width for rule in solid), default=1) + 3) + 1
        kernel = np.ones((size, 1) if vertical else (1, size), np.uint8)
        bridge = cv2.morphologyEx(kept, cv2.MORPH_CLOSE, kernel) & lines & mask
        kept |= bridge if size < 1.2 * text_size else 0
    return kept


def median_text_height(contrast: np.ndarray, noise: float) -> float:
    """Typical height of the letters on the page, 0 when there are none."""
    mask = (contrast >= max(40.0, 8 * noise)).astype(np.uint8)
    _, _, stats, _ = cv2.connectedComponentsWithStats(mask, connectivity=8)
    return _typical_height(stats[1:], max(contrast.shape))


def _typical_height(stats: np.ndarray, page: int) -> float:
    width, height = stats[:, 2], stats[:, 3]
    letters = (height >= 5) & (height <= 0.05 * page) & (width <= 6 * height) & (height <= 12 * width)
    letters &= stats[:, 4] >= 0.12 * width * height
    if not letters.any():
        return 0.0
    heights = np.sort(height[letters])
    # Every part counts by its height, so specks do not pull the median down.
    weight = np.cumsum(heights.astype(float))
    return float(heights[np.searchsorted(weight, weight[-1] / 2)])


@dataclass
class _Segment:
    """Letters that follow each other closely on one line."""

    members: np.ndarray
    x0: float
    x1: float
    height: float
    """Height of a capital letter."""
    baseline: float

    @property
    def top(self) -> float:
        return self.baseline - self.height

    @property
    def middle(self) -> float:
        return self.baseline - self.height / 2


def _share_height(left: _Segment, right: _Segment) -> None:
    """Words of one phrase have one size; a word without capitals looks smaller than it is."""
    low, high = sorted((left.height, right.height))
    if (
        right.x0 - left.x1 < 1.2 * high
        and 1.2 * low < high
        and abs(left.baseline - right.baseline) < 0.15 * low
    ):
        left.height = right.height = high


class TextMap:
    """All text ink of a picture in one reading direction.

    ``atoms`` are letters, or groups of letters that overlap in x. They are ordered by line and
    then from left to right, so a run of neighbouring atoms on one line is a piece of text.
    """

    def __init__(self, contrast: np.ndarray, mask: np.ndarray, noise: float) -> None:
        self.contrast = contrast
        self.shape = mask.shape
        self._noise = noise
        _, self.labels, stats, _ = cv2.connectedComponentsWithStats(mask, connectivity=8)
        self.parts = stats
        self.letter_height = _typical_height(stats[1:], max(mask.shape))
        # Beside a huge headline ordinary text must not pass for dots and specks.
        self._small_letter = min(self.letter_height, 0.009 * max(mask.shape))
        self.box = np.zeros((0, 4))
        self.line = np.zeros(0, int)
        self.baseline = np.zeros(0)
        self.height = np.zeros(0)
        self.members: list[np.ndarray] = []
        self.text_height: float | None = None
        if self.letter_height:
            self._build()

    # --- letters to lines ---

    def _build(self) -> None:
        width, height, area = (self.parts[:, i].astype(float) for i in (2, 3, 4))
        typical = self.letter_height
        strong = np.zeros(len(self.parts), bool)
        strong[np.unique(self.labels[self.contrast >= max(45.0, 10 * self._noise)])] = True
        strong[0] = False
        usable = strong & (area >= max(3.0, 0.004 * typical**2)) & (height <= _LARGEST * typical)
        usable &= width <= 40 * typical
        # Hollow frames and long thin curves are drawings.
        usable &= (area >= 0.07 * width * height) | (np.maximum(width, height) < 2.5 * typical)
        solid = (area > 0.85 * width * height) & (height > 1.3 * typical) & (width > 0.7 * height)
        usable &= ~(solid & (width < 4 * height))
        core = usable & (height >= max(4.0, 0.5 * self._small_letter))
        segments, marks = self._without_marks(self._segments(np.flatnonzero(core)))
        lines = self._lines(segments)
        self._attach(np.concatenate([np.flatnonzero(usable & ~core), marks]), segments, lines)
        self._number(segments, lines)
        heights = np.array([segment.height for segment in segments])
        counts = np.array([len(segment.members) for segment in segments])
        if len(heights):
            order = np.argsort(heights)
            total = np.cumsum(counts[order])
            self.text_height = float(heights[order][np.searchsorted(total, total[-1] / 2)])

    def _segments(self, core: np.ndarray) -> list[_Segment]:
        """Chain letters to their nearest right neighbour of similar height."""
        if not len(core):
            return []
        core = core[np.argsort(self.parts[core, 0], kind="stable")]
        x0, y0 = self.parts[core, 0].astype(float), self.parts[core, 1].astype(float)
        x1, y1 = x0 + self.parts[core, 2], y0 + self.parts[core, 3]
        height = y1 - y0
        group = np.arange(len(core))

        def find(index: int) -> int:
            while group[index] != index:
                group[index] = group[group[index]]
                index = group[index]
            return int(index)

        reach = 1.5 * height.max()
        starts = np.searchsorted(x0, x0, side="left")
        for i in range(len(core)):
            last = np.searchsorted(x0, x1[i] + min(reach, 2.6 * height[i]), side="right")
            window = slice(max(int(starts[i]), i) + 1, last)
            overlap = np.minimum(y1[window], y1[i]) - np.maximum(y0[window], y0[i])
            low = np.minimum(height[window], height[i])
            high = np.maximum(height[window], height[i])
            gap = x0[window] - x1[i]
            fits = (overlap >= 0.5 * low) & (high <= 2.6 * low) & (gap <= 1.0 * high) & (x1[window] > x1[i])
            if fits.any():
                nearest = np.flatnonzero(fits)[np.argmin(gap[fits])] + window.start
                group[find(int(nearest))] = find(i)
        roots = np.array([find(i) for i in range(len(core))])
        return [self._segment(core[roots == root]) for root in np.unique(roots)]

    def _segment(self, members: np.ndarray) -> _Segment:
        x, y, width, height = (self.parts[members, i].astype(float) for i in range(4))
        capital = float(np.percentile(height, 75))
        tall = height >= 0.6 * capital
        baseline = float(np.median((y + height)[tall]))
        # Mostly small letters: the few capitals and long strokes tell the true height.
        above = baseline - y
        capitals = above[
            (above > 1.22 * capital) & (above < 1.65 * capital) & (y + height > baseline - 0.2 * capital)
        ]
        if len(capitals):
            capital = float(np.median(capitals))
        return _Segment(members, float(x.min()), float((x + width).max()), capital, baseline)

    def _without_marks(self, segments: list[_Segment]) -> tuple[list[_Segment], np.ndarray]:
        """Take out commas, dots and quotation marks of large text: they are as high as small letters."""
        if not segments:
            return [], np.zeros(0, int)
        x0, x1 = np.array([s.x0 for s in segments]), np.array([s.x1 for s in segments])
        base, height = np.array([s.baseline for s in segments]), np.array([s.height for s in segments])
        first = np.array([s.members[0] for s in segments])
        middle = self.parts[first, 1] + self.parts[first, 3] / 2
        gap = np.maximum(x0[None, :] - x1[:, None], x0[:, None] - x1)
        low, high = middle[:, None] - base, base - height - middle[:, None]
        mark = (gap <= 0.25 * height) & (height[:, None] <= 0.45 * height) & (height[:, None] >= 0.1 * height)
        mark &= (np.abs(low) <= 0.2 * height) | (np.abs(high) <= 0.25 * height)
        # Marks of ordinary text are too small to get here, so beside it stand pieces of lines. What
        # stands beside even larger letters than a heading has, such as a watermark, is ordinary text.
        mark &= (height >= 1.5 * self._small_letter) & (height <= 4 * self.letter_height)
        single = np.array([len(s.members) == 1 for s in segments]) & mark.any(axis=1)
        kept = [segment for segment, gone in zip(segments, single, strict=True) if not gone]
        return kept, first[single]

    def _lines(self, segments: list[_Segment]) -> np.ndarray:
        """Number segments so that those standing side by side on one line share a number."""
        count = len(segments)
        line = np.arange(count)
        if not count:
            return line
        x0, x1 = np.array([s.x0 for s in segments]), np.array([s.x1 for s in segments])
        middle, height = np.array([s.middle for s in segments]), np.array([s.height for s in segments])
        gap = x0[None, :] - x1[:, None]
        low, high = np.minimum(height[:, None], height), np.maximum(height[:, None], height)
        apart = np.abs(middle[:, None] - middle)
        beside = (gap > -0.3 * low) & (apart <= 0.45 * low) & (high <= 1.8 * low)
        # Arabic letters stand at different heights, but neighbouring words share a line.
        top = np.array([self.parts[s.members, 1].min() for s in segments], float)
        bottom = np.array(
            [(self.parts[s.members, 1] + self.parts[s.members, 3]).max() for s in segments], float
        )
        overlap = np.minimum(bottom[:, None], bottom) - np.maximum(top[:, None], top)
        level = overlap >= 0.7 * np.minimum((bottom - top)[:, None], bottom - top)
        beside |= level & (gap > -0.4 * low) & (gap <= 1.7 * high) & (high <= 2.6 * low)
        np.fill_diagonal(beside, False)
        cost = np.where(beside, np.maximum(gap, 0) + 3 * apart, np.inf)
        right, left = np.argmin(cost, axis=1), np.argmin(cost, axis=0)
        for index in np.argsort(x0):
            neighbour = right[index]
            if np.isfinite(cost[index, neighbour]) and left[neighbour] == index:
                line[neighbour] = line[index]
                _share_height(segments[index], segments[neighbour])
        return line

    def _attach(self, small: np.ndarray, segments: list[_Segment], lines: np.ndarray) -> None:
        """Give dots, commas, accents and dashes to the line they belong to."""
        typical = self.letter_height
        extra: dict[int, list[int]] = {}
        x0, x1 = np.array([s.x0 for s in segments]), np.array([s.x1 for s in segments])
        base, height = np.array([s.baseline for s in segments]), np.array([s.height for s in segments])
        for part in small:
            x, y, width, tall, area = (float(v) for v in self.parts[part])
            center = y + tall / 2
            if len(x0):
                beside = np.maximum(np.maximum(x0 - x - width, x - x1), 0)
                above = np.maximum(np.maximum(base - 1.5 * height - center, center - base - 0.45 * height), 0)
                cost = np.where(
                    (beside <= 0.8 * height) & (above == 0),
                    beside + np.abs(center - base + height / 2),
                    np.inf,
                )
                best = int(np.argmin(cost))
                if np.isfinite(cost[best]):
                    extra.setdefault(best, []).append(int(part))
                    continue
            # A lone dash or dot in a table cell is content; a speck is not.
            if (
                width >= 0.3 * typical and tall >= 0.07 * typical and area > 0.5 * width * tall
            ) and width < 4 * typical:
                baseline = center + typical / 2
                segments.append(_Segment(np.array([part]), x, x + width, typical, baseline))
        for index, parts in extra.items():
            segments[index].members = np.concatenate([segments[index].members, np.array(parts)])
        if len(segments) > len(lines):
            lines.resize(len(segments), refcheck=False)
            lines[:] = self._lines(segments)

    def _number(self, segments: list[_Segment], lines: np.ndarray) -> None:
        """Turn the members of every line into atoms, from left to right."""
        boxes, line_of, baselines, heights = [], [], [], []
        for number, line in enumerate(np.unique(lines)):
            entries = []
            for index in np.flatnonzero(lines == line):
                segment = segments[index]
                for part in segment.members:
                    x, y, width, height = (int(v) for v in self.parts[part, :4])
                    entries.append((x, y, x + width, y + height, int(part), segment.baseline, segment.height))
            entries.sort()
            current: list[tuple] = []
            right = -1.0
            for entry in [*entries, None]:
                if current and (entry is None or entry[0] >= right):
                    box = np.array([e[:4] for e in current])
                    boxes.append((box[:, 0].min(), box[:, 1].min(), box[:, 2].max(), box[:, 3].max()))
                    main = max(current, key=lambda e: (e[2] - e[0]) * (e[3] - e[1]))
                    line_of.append(number)
                    baselines.append(main[5])
                    heights.append(main[6])
                    self.members.append(np.array([e[4] for e in current]))
                    current = []
                    right = -1.0
                if entry is not None:
                    current.append(entry)
                    right = max(right, entry[2])
        self.box = np.array(boxes, float).reshape(-1, 4)
        self.line = np.array(line_of, int)
        self.baseline = np.array(baselines, float)
        self.height = np.array(heights, float)

    # --- questions ---

    def gaps(self) -> np.ndarray:
        """Blank width before every atom; infinite at the start of a line."""
        gap = np.full(len(self.line), np.inf)
        same = self.line[1:] == self.line[:-1]
        gap[1:][same] = self.box[1:, 0][same] - self.box[:-1, 2][same]
        return gap

    def uncovered(self, covered: Sequence[Box], explained: np.ndarray) -> list[Box]:
        """Text that none of the boxes explains, joined into regions. ``explained`` marks known atoms."""
        if not len(self.line):
            return []
        free = (self._share_outside(covered) > 0.5) & ~explained
        runs = self._free_runs(free)
        return _merge_regions([run for run in runs if run is not None], self.shape)

    def _share_outside(self, covered: Sequence[Box]) -> np.ndarray:
        painted = np.zeros(self.shape, np.uint8)
        margin = 0.15 * self.letter_height
        for x0, y0, x1, y1 in covered:
            if not np.isfinite([x0, y0, x1, y1]).all():
                continue
            left, right = sorted((x0, x1))
            top, bottom = sorted((y0, y1))
            painted[
                max(0, int(top - margin)) : max(0, int(np.ceil(bottom + margin))),
                max(0, int(left - margin)) : max(0, int(np.ceil(right + margin))),
            ] = 1
        inside = np.bincount(self.labels[painted > 0], minlength=len(self.parts))
        share = 1 - inside / np.maximum(self.parts[:, 4], 1)
        return np.array([np.average(share[m], weights=self.parts[m, 4]) for m in self.members])

    def _free_runs(self, free: np.ndarray) -> list[tuple[float, float, float, float, float] | None]:
        """Boxes (and letter height) around neighbouring unexplained atoms of one line."""
        runs = []
        gap = self.gaps()
        start = 0
        breaks = np.flatnonzero(
            (np.diff(self.line) != 0) | (np.diff(free.astype(int)) != 0) | (gap[1:] > 2.5 * self.height[1:])
        )
        for end in [*(breaks + 1), len(free)]:
            if free[start]:
                runs.append(self._region(start, int(end)))
            start = int(end)
        return runs

    def _region(self, start: int, end: int) -> tuple[float, float, float, float, float] | None:
        box = self.box[start:end]
        x0, y0, x1, y1 = box[:, 0].min(), box[:, 1].min(), box[:, 2].max(), box[:, 3].max()
        height = float(np.median(self.height[start:end]))
        parts = np.concatenate(self.members[start:end])
        ink = float(self.parts[parts, 4].sum())
        tall = float(self.parts[parts, 3].max())
        if tall < 0.45 * self._small_letter:
            return None
        if ink < 0.04 * self._small_letter**2:
            return None
        return float(x0), float(min(y0, self.baseline[start] - height)), float(x1), float(y1), height


def _merge_regions(runs: list[tuple[float, float, float, float, float]], shape: tuple[int, ...]) -> list[Box]:
    """Join runs that are lines of one paragraph or parts of one drawing."""
    regions = [list(run) for run in sorted(runs, key=lambda r: (r[1], r[0]))]
    merged = True
    while merged:
        merged = False
        for i, a in enumerate(regions):
            for j in range(len(regions) - 1, i, -1):
                b = regions[j]
                space = 1.1 * max(a[4], b[4])
                apart_y = max(a[1], b[1]) - min(a[3], b[3])
                apart_x = max(a[0], b[0]) - min(a[2], b[2])
                shared = -apart_x / max(1.0, min(a[2] - a[0], b[2] - b[0]))
                if (apart_y <= space and shared > 0.5) or (
                    apart_y < -0.4 * min(a[4], b[4]) and apart_x <= 1.5 * space
                ):
                    a[:] = [
                        min(a[0], b[0]),
                        min(a[1], b[1]),
                        max(a[2], b[2]),
                        max(a[3], b[3]),
                        max(a[4], b[4]),
                    ]
                    del regions[j]
                    merged = True
    height, width = shape[:2]
    out: list[Box] = []
    for x0, y0, x1, y1, letter in regions:
        margin = 0.25 * letter
        grow = max(0.0, 1.2 * letter - (y1 - y0)) / 2
        out.append(
            (
                max(0.0, x0 - margin),
                max(0.0, y0 - margin - grow),
                min(float(width), x1 + margin),
                min(float(height), y1 + margin + grow),
            )
        )
    return out
