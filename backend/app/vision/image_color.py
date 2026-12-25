"""Paper colour, uneven lighting and coloured areas of a page picture."""

from dataclasses import dataclass

import cv2
import numpy as np

from app.vision.image_types import WHITE, Box, Fill, from_hex, to_hex

_BLOCK = 8
_MAX_FILL_COLORS = 40
_LONG_BAR = 25
"""Pixels of the reduced picture; no stroke of a letter is as long."""
_STRONG = 60
"""Difference from the paper from which noise can no longer be taken for a colour."""


@dataclass(frozen=True)
class CleanPage:
    """The picture as if it had been scanned under perfectly even light."""

    rgb: np.ndarray
    paper: str
    noise: float
    """Standard deviation of the brightness of blank paper."""
    clean: bool
    """True for pictures made by software: flat colours without noise or shading."""


def rule_thickness_limit(shape: tuple[int, ...]) -> float:
    """Bars up to this many pixels are ruling lines, thicker ones are filled areas."""
    return max(6.0, 0.006 * max(shape[:2]))


def _reduce(rgb: np.ndarray, long_side: int) -> tuple[np.ndarray, int]:
    factor = max(1, round(max(rgb.shape[:2]) / long_side))
    if factor == 1:
        return rgb, 1
    height, width = max(1, rgb.shape[0] // factor), max(1, rgb.shape[1] // factor)
    cropped = rgb[: height * factor, : width * factor]
    if not cropped.size or min(rgb.shape[:2]) < factor:
        return rgb, 1
    return cv2.resize(cropped, (width, height), interpolation=cv2.INTER_AREA), factor


def _block_backgrounds(rgb: np.ndarray) -> np.ndarray:
    """Background colour of a coarse grid of blocks (upper quartile, so text does not count)."""
    small, _ = _reduce(rgb, 1000)
    rows, cols = small.shape[0] // _BLOCK, small.shape[1] // _BLOCK
    if rows < 3 or cols < 3:
        return small.astype(np.float32)
    blocks = small[: rows * _BLOCK, : cols * _BLOCK].reshape(rows, _BLOCK, cols, _BLOCK, 3)
    blocks = blocks.transpose(0, 2, 1, 3, 4).reshape(rows, cols, _BLOCK * _BLOCK, 3)
    rank = _BLOCK * _BLOCK * 3 // 4
    return np.partition(blocks, rank, axis=2)[:, :, rank].astype(np.float32)


def _dominant(colors: np.ndarray) -> tuple[np.ndarray, float]:
    """Most common colour and the share of samples within a few levels of it."""
    flat = colors.reshape(-1, 3)
    codes = (np.minimum(flat, 255).astype(np.int32) + 2) // 5
    keys = codes[:, 0] * 10000 + codes[:, 1] * 100 + codes[:, 2]
    values, counts = np.unique(keys, return_counts=True)
    best = values[np.argmax(counts)]
    center = np.array([best // 10000, best // 100 % 100, best % 100], np.float32) * 5
    near = np.abs(flat - center).max(axis=1) <= 6
    return np.median(flat[near], axis=0) if near.any() else center, float(near.mean())


def _surface_terms(rows: int, cols: int) -> np.ndarray:
    y, x = np.mgrid[-1 : 1 : rows * 1j, -1 : 1 : cols * 1j].astype(np.float32)
    return np.stack([x**i * y**j for i in range(4) for j in range(4 - i)], axis=-1)


def _fit_lighting(blocks: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
    """Smooth paper brightness per channel, and which blocks are paper.

    Coloured areas are darker than the paper around them, so the fit starts from the bright
    blocks and only keeps blocks that lie on the surface.
    """
    rows, cols = blocks.shape[:2]
    terms = _surface_terms(rows, cols).reshape(rows * cols, -1)
    logs = np.log(np.maximum(blocks.reshape(-1, 3), 4))
    light = logs.mean(axis=1)
    level = np.percentile(light, 85)
    keep = light > level - 0.7
    weights = np.where(keep, 1.0, 0.0).astype(np.float32)
    for limit in (0.25, 0.18, 0.12, 0.08, 0.06, 0.05, 0.04, 0.04):
        scaled = terms * weights[:, None]
        # A little ridge keeps the surface tame where there is no paper to measure.
        normal = terms.T @ scaled + np.diag([1e-3] + [0.02 * len(terms) ** 0.5] * (terms.shape[1] - 1))
        residual = light - terms @ np.linalg.solve(normal, scaled.T @ light)
        weights = np.where(residual < 0, np.exp(-((residual / limit) ** 2)), 1.0) * keep
        weights = np.where(residual > 3 * limit, 0.2 * keep, weights).astype(np.float32)
    paper = (np.abs(residual) < 0.06) & keep
    if paper.sum() < max(12, 0.15 * len(paper)):
        return np.zeros((rows, cols, 3), np.float32), paper.reshape(rows, cols)
    scaled = terms * paper[:, None]
    normal = terms.T @ scaled + np.diag([1e-3] + [0.02 * len(terms) ** 0.5] * (terms.shape[1] - 1))
    surface = np.exp(terms @ np.linalg.solve(normal, scaled.T @ logs))
    return surface.reshape(rows, cols, 3).astype(np.float32), paper.reshape(rows, cols)


def _is_white_paper(color: np.ndarray) -> bool:
    brightest = float(color.max())
    return brightest >= 110 and (brightest - float(color.min())) / brightest <= 0.2


def noise_level(rgb: np.ndarray) -> float:
    """Noise of flat areas, from differences between neighbouring pixels."""
    green = rgb[:: max(1, rgb.shape[0] // 600), :, 1].astype(np.int16)
    if green.shape[1] < 3:
        return 0.0
    return float(np.mean(np.minimum(np.abs(np.diff(green, axis=1)), 12)[_flat_columns(green)])) * 0.886


def _flat_columns(green: np.ndarray) -> np.ndarray:
    """Mask of neighbour differences that belong to blank areas rather than to ink."""
    difference = np.abs(np.diff(green, axis=1))
    typical = float(np.median(difference))
    mask = difference <= max(1.0, 6 * typical)
    return mask if mask.any() else np.ones_like(mask)


def darkest_channel(rgb: np.ndarray) -> np.ndarray:
    """Smallest colour value of every pixel; many times faster than ``rgb.min(axis=2)``."""
    red, green, blue = cv2.split(rgb)
    return cv2.min(cv2.min(red, green), blue)


def brightest_channel(rgb: np.ndarray) -> np.ndarray:
    """Largest colour value of every pixel."""
    red, green, blue = cv2.split(rgb)
    return cv2.max(cv2.max(red, green), blue)


def clean_page(rgb: np.ndarray) -> CleanPage:
    """Remove shading and the tint of scanned white paper; keep the colour of coloured paper."""
    noise = noise_level(rgb)
    blocks = _block_backgrounds(rgb)
    color, share = _dominant(blocks)
    if share >= 0.45 and noise < 0.5:
        return _even_page(rgb, color, noise)
    surface, paper = _fit_lighting(blocks)
    if not surface.any():
        return _even_page(rgb, color, noise)
    measured = np.percentile(surface[paper], 90, axis=0)
    white = _is_white_paper(measured)
    target = np.full(3, 255, np.float32) if white else measured
    gain = target / np.clip(surface, 8, None)
    full = cv2.resize(gain, (rgb.shape[1], rgb.shape[0]), interpolation=cv2.INTER_LINEAR)
    corrected = cv2.multiply(rgb, full, dtype=cv2.CV_8U)
    return CleanPage(corrected, WHITE if white else to_hex(target), noise * float(np.median(gain)), False)


def _even_page(rgb: np.ndarray, color: np.ndarray, noise: float) -> CleanPage:
    """Page with one flat background colour."""
    if not _is_white_paper(color):
        return CleanPage(rgb, to_hex(color), noise, noise < 0.5)
    if color.min() < 254:
        gain = 255 / color
        table = np.clip(np.rint(np.arange(256)[:, None] * gain), 0, 255).astype(np.uint8)
        rgb = cv2.LUT(rgb, table[None].transpose(1, 0, 2))
    return CleanPage(rgb, WHITE, noise, noise < 0.5)


# --- coloured areas ----------------------------------------------------------------------------


def find_fills(page: CleanPage) -> tuple[list[Fill], list[Box]]:
    """Uniformly coloured rectangles, largest first, and the punch holes of the page."""
    reduced, factor = _reduce(page.rgb, 900)
    small = _without_ink(reduced)
    if not page.clean:
        small = cv2.GaussianBlur(cv2.medianBlur(small, 5), (3, 3), 0)
    paper = from_hex(page.paper)
    pixels = small.astype(np.int16)
    distance = np.abs(pixels - paper.astype(np.int16)).max(axis=2)
    flat = _local_range(small) <= (8 if page.clean else 14)
    candidates = flat & (distance > (4 if page.clean else 6))
    finder = _FillFinder(page, reduced, small, factor)
    for color in _main_colors(small, candidates, finder.min_area, 6 if page.clean else 9):
        # JPEG smears the colour of text into strong fills, so those get more tolerance.
        contrast = float(np.abs(color - paper).max())
        finder.collect(color, np.clip(0.15 * contrast, 5 if page.clean else 7, 8 if page.clean else 32))
    finder.collect_paper_windows(paper)
    return finder.result(), finder.holes


def _without_ink(small: np.ndarray) -> np.ndarray:
    """Paint over text and thin rules with the colour around them.

    Closing removes dark strokes from light areas, opening removes light strokes from dark areas.
    """
    kernel = np.ones((7, 7), np.uint8)
    closed = cv2.morphologyEx(small, cv2.MORPH_CLOSE, kernel)
    opened = cv2.morphologyEx(small, cv2.MORPH_OPEN, kernel)
    dark = _dark_areas(small, opened, closed)
    background = np.where(dark[:, :, None], opened, closed)
    ink = cv2.dilate(
        (brightest_channel(cv2.absdiff(background, small)) > 10).astype(np.uint8), kernel[:3, :3]
    )
    filled = small.copy()
    # Closing and opening shift noisy colours, so ink is filled with the average colour around it,
    # taken from its own side of the border between dark and light areas.
    for side in (dark, ~dark):
        weight = ((ink == 0) & side).astype(np.float32)
        total = cv2.blur(weight, (13, 13))
        average = cv2.blur(small * weight[:, :, None], (13, 13)) / np.maximum(total, 1e-3)[:, :, None]
        painted = np.where((total > 0.04)[:, :, None], np.rint(average).astype(np.uint8), background)
        filled = np.where(((ink > 0) & side)[:, :, None], painted, filled)
    return filled


def _dark_areas(small: np.ndarray, opened: np.ndarray, closed: np.ndarray) -> np.ndarray:
    """Dark areas including the light text on them.

    Opening also melts dense dark text into a blob, but such a blob is mostly light pixels. Strong
    colours such as orange count as dark too, but not when dark text is printed on them.
    """
    blobs = (darkest_channel(opened) < 140).astype(np.uint8)
    blobs = cv2.morphologyEx(blobs, cv2.MORPH_OPEN, np.ones((9, 9), np.uint8))
    count, labels = cv2.connectedComponents(blobs)
    dark = (darkest_channel(small) < 140).ravel()
    total = np.bincount(labels.ravel(), minlength=count)
    share = np.bincount(labels.ravel(), weights=dark, minlength=count) / np.maximum(total, 1)
    share[0] = 0
    chosen = np.flatnonzero(share >= 0.6)
    if not len(chosen):
        return np.zeros(labels.shape, bool)
    index = np.zeros(count, np.int32)
    index[chosen] = np.arange(1, len(chosen) + 1)
    areas = index[labels]
    # Only one of the two removes the text and leaves nothing but the main colour of the area.
    inside = areas > 0
    where = areas[inside]
    main = np.stack([_median_by_label(small[:, :, c][inside], where, len(chosen) + 1) for c in range(3)], 1)
    rest = [
        np.bincount(where, np.abs(side[inside] - main[where]).max(axis=1), len(chosen) + 1)
        for side in (opened, closed)
    ]
    light_text = rest[0] <= rest[1]
    light_text[0] = False
    return light_text[areas]


def _median_by_label(values: np.ndarray, labels: np.ndarray, count: int) -> np.ndarray:
    """Median of 8 bit values for every label."""
    table = np.bincount(labels * 256 + values, minlength=count * 256).reshape(count, 256).cumsum(axis=1)
    return (table >= (table[:, -1:] + 1) // 2).argmax(axis=1).astype(np.float32)


def _local_range(image: np.ndarray) -> np.ndarray:
    kernel = np.ones((3, 3), np.uint8)
    return brightest_channel(cv2.subtract(cv2.dilate(image, kernel), cv2.erode(image, kernel)))


def _main_colors(small: np.ndarray, mask: np.ndarray, min_area: float, reach: float) -> list[np.ndarray]:
    """Colours that cover at least ``min_area`` pixels, most common first."""
    samples = small[mask].astype(np.int32)
    colors: list[np.ndarray] = []
    while len(samples) >= min_area and len(colors) < _MAX_FILL_COLORS:
        codes = samples // 6
        keys = codes[:, 0] * 2500 + codes[:, 1] * 50 + codes[:, 2]
        counts = np.bincount(keys)
        best = int(np.argmax(counts))
        center = np.median(samples[keys == best], axis=0)
        near = np.abs(samples - center).max(axis=1) <= reach
        if near.sum() >= min_area:
            colors.append(np.median(samples[near], axis=0))
        near |= keys == best
        samples = samples[~near]
    return colors


@dataclass
class _Candidate:
    box: Box
    color: np.ndarray


def _union(a: Box, b: Box) -> Box:
    return min(a[0], b[0]), min(a[1], b[1]), max(a[2], b[2]), max(a[3], b[3])


def _is_continuation(item: _Candidate, other: _Candidate) -> bool:
    """Two overlapping pieces of one band."""
    a, b = item.box, other.box
    if np.abs(item.color - other.color).max() > 14:
        return False
    if a[0] > b[2] or b[0] > a[2] or a[1] > b[3] or b[1] > a[3]:
        return False
    same_rows = abs(a[1] - b[1]) <= 4 and abs(a[3] - b[3]) <= 4
    same_columns = abs(a[0] - b[0]) <= 4 and abs(a[2] - b[2]) <= 4
    return same_rows or same_columns


class _FillFinder:
    def __init__(self, page: CleanPage, raw: np.ndarray, small: np.ndarray, factor: int) -> None:
        self._raw = raw
        self._page = page
        self._paper = from_hex(page.paper)
        self._small = small
        self._factor = factor
        self._thin = rule_thickness_limit(page.rgb.shape)
        self.min_area = max(30.0, (self._thin / factor) * (2.5 * self._thin / factor))
        self._found: list[_Candidate] = []
        self.holes: list[Box] = []

    def result(self) -> list[Fill]:
        def area(item: _Candidate) -> float:
            return (item.box[2] - item.box[0]) * (item.box[3] - item.box[1])

        joined: list[_Candidate] = []
        for item in sorted(self._found, key=area, reverse=True):
            for index, other in enumerate(joined):
                if _is_continuation(item, other):
                    joined[index] = _Candidate(_union(item.box, other.box), other.color)
                    break
            else:
                joined.append(item)
        fills = [Fill(item.box, to_hex(item.color)) for item in sorted(joined, key=area, reverse=True)]
        return list(dict.fromkeys(fills))

    def _mask(self, color: np.ndarray, reach: float) -> np.ndarray:
        low = tuple(float(v) for v in np.clip(color - reach, 0, 255))
        high = tuple(float(v) for v in np.clip(color + reach, 0, 255))
        return cv2.inRange(self._small, low, high)

    def collect(self, color: np.ndarray, reach: float) -> None:
        """Add every rectangle painted in this colour."""
        mask = self._mask(color, reach)
        if np.abs(color - self._paper).max() < 2 * reach:
            pixels = self._small.astype(np.float32)
            nearer = np.abs(pixels - color).sum(axis=2) < np.abs(pixels - self._paper).sum(axis=2)
            mask = np.where(nearer, mask, 0)
        mask = cv2.morphologyEx(mask, cv2.MORPH_OPEN, np.ones((3, 3), np.uint8))
        size = 5 if self._page.clean else 9
        closed = cv2.morphologyEx(mask, cv2.MORPH_CLOSE, np.ones((size, size), np.uint8))
        closed = cv2.morphologyEx(closed, cv2.MORPH_OPEN, np.ones((5, 5), np.uint8))
        if np.abs(color - self._paper).max() >= _STRONG:
            bars = self._bars(color, reach)
            mask, closed = mask | bars, closed | bars
        contours, _ = cv2.findContours(closed, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)
        for contour in contours:
            for box in _rectangles(contour, self._thin / self._factor):
                self._consider(box, color, reach, mask)

    def _bars(self, color: np.ndarray, reach: float) -> np.ndarray:
        """Long bars. When they are narrow, smoothing mixes them with what lies beside them."""
        low, high = (tuple(float(v) for v in np.clip(color + side * reach, 0, 255)) for side in (-1, 1))
        same = cv2.inRange(self._raw, low, high)
        across = cv2.morphologyEx(same, cv2.MORPH_OPEN, np.ones((3, _LONG_BAR), np.uint8))
        return across | cv2.morphologyEx(same, cv2.MORPH_OPEN, np.ones((_LONG_BAR, 3), np.uint8))

    def _consider(
        self, box: tuple[int, int, int, int], color: np.ndarray, reach: float, mask: np.ndarray
    ) -> None:
        x0, y0, x1, y1 = box
        height, width = self._small.shape[:2]
        faint = np.abs(color - self._paper).max() < 40
        if (x1 - x0) * (y1 - y0) < self.min_area * (4 if faint and not self._page.clean else 1):
            return
        if (min(x1 - x0, y1 - y0) + 2) * self._factor < self._thin:  # measured exactly in _refine
            return
        if (x1 - x0) * (y1 - y0) > 0.97 * width * height:
            return
        coverage = float((mask[y0:y1, x0:x1] > 0).mean())
        if coverage < 0.3 or (coverage < 0.8 and self._is_letter_like(box)):
            return
        rough = (x0 * self._factor, y0 * self._factor, x1 * self._factor, y1 * self._factor)
        color = self._exact_color(rough, color)
        box = self._grow(box, color, reach)
        if self._is_scan_shadow(box, color) or self._is_letter_stroke(box, color, reach):
            return
        if self._is_barcode(box, color):
            return
        exact = self._refine(box, color)
        if exact is None:
            return
        if self._is_round(exact, color):
            size = exact[2] - exact[0]
            if (
                2 * self._thin < size < 0.035 * max(self._page.rgb.shape)
                and np.abs(color - self._paper).max() > 60
            ):
                self.holes.append(exact)
            return
        if (
            min(exact[2] - exact[0], exact[3] - exact[1]) < 3 * self._thin
            and self._empty_corners(exact, color) > 1
        ):
            return  # an arc
        if any(self._same(exact, color, other) for other in self._found):
            return
        color = self._exact_color(exact, color)
        if np.abs(color - self._paper).max() > (3 if self._page.clean else 5):
            self._found.append(_Candidate(exact, color))

    @staticmethod
    def _same(box: Box, color: np.ndarray, other: _Candidate) -> bool:
        a, b = box, other.box
        common = max(0.0, min(a[2], b[2]) - max(a[0], b[0])) * max(0.0, min(a[3], b[3]) - max(a[1], b[1]))
        smaller = min((a[2] - a[0]) * (a[3] - a[1]), (b[2] - b[0]) * (b[3] - b[1]))
        return common > 0.85 * smaller and float(np.abs(color - other.color).max()) < 40

    def _grow(
        self, box: tuple[int, int, int, int], color: np.ndarray, reach: float
    ) -> tuple[int, int, int, int]:
        """Extend a rectangle over all rows and columns that are mostly of its colour.

        The median of a whole row or column is hardly affected by text, noise and crossing rules,
        so this completes areas of which only a part was recognised.
        """
        x0, y0, x1, y1 = box
        for _ in range(2):
            columns = self._raw[y0 : y1 : 1 + (y1 - y0) // 60]
            x0, x1 = self._extend(columns, x0, x1, color, reach)
            rows = self._raw[:, x0 : x1 : 1 + (x1 - x0) // 60].transpose(1, 0, 2)
            y0, y1 = self._extend(rows, y0, y1, color, reach)
        return x0, y0, x1, y1

    def _extend(
        self, lines: np.ndarray, start: int, end: int, color: np.ndarray, reach: float
    ) -> tuple[int, int]:
        """Grow start..end over the columns of ``lines``, stepping over rules but not over paper."""
        profile = np.median(lines, axis=0)
        distance = np.abs(profile - color).max(axis=1)
        from_paper = np.abs(profile - self._paper).max(axis=1)
        same = (distance <= reach) & (distance < from_paper)
        # Bold text can cover more than half of a narrow band; then the colour between it counts.
        apart = np.abs(lines - color).max(axis=2)
        away = np.abs(lines - self._paper).max(axis=2)
        same |= ((apart <= reach) & (apart < away)).mean(axis=0) > np.maximum(
            0.3, 2 * (away < apart).mean(axis=0)
        )
        rule = ~same & (from_paper > 2 * np.abs(color - self._paper).max() + 10)
        gap = max(2, round(self._thin / self._factor))

        def walk(position: int, step: int) -> int:
            last = position
            while 0 <= position + step < len(same):
                position += step
                if same[position]:
                    last = position
                elif not rule[position] or abs(position - last) > gap:
                    # Rules are blurred at their sides; look one step past them.
                    beyond = position + step
                    if abs(position - last) > gap or not (
                        0 <= beyond < len(same) and (same[beyond] or rule[beyond])
                    ):
                        break
            return last

        inside = np.flatnonzero(same[start:end])
        if not len(inside):
            return start, end
        first, last = start + int(inside[0]), start + int(inside[-1])
        return walk(first, -1), walk(last, 1) + 1

    def _is_letter_like(self, box: tuple[int, int, int, int]) -> bool:
        return max(box[2] - box[0], box[3] - box[1]) * self._factor < 6 * self._thin

    def _is_scan_shadow(self, box: tuple[int, int, int, int], color: np.ndarray) -> bool:
        """Narrow grey or black bars along the picture edge come from the scanner lid."""
        x0, y0, x1, y1 = box
        height, width = self._small.shape[:2]
        if float(color.max() - color.min()) > 30:
            return False
        beside = (x0 <= 1 or x1 >= width - 1) and x1 - x0 < 0.04 * width
        above = (y0 <= 1 or y1 >= height - 1) and y1 - y0 < 0.03 * height
        return beside or above

    def _is_round(self, box: Box, color: np.ndarray) -> bool:
        """Punch holes and bullets: as wide as high, with paper in all four corners."""
        width, height = box[2] - box[0], box[3] - box[1]
        return max(width, height) <= 1.25 * min(width, height) and self._empty_corners(box, color) == 4

    def _empty_corners(self, box: Box, color: np.ndarray) -> int:
        """Number of corners that show paper instead of the colour."""
        x0, y0, x1, y1 = (int(v) for v in box)
        inset = round(0.08 * min(x1 - x0, y1 - y0))
        rows = [y0 + inset, y0 + inset, y1 - 1 - inset, y1 - 1 - inset]
        corners = self._page.rgb[rows, [x0 + inset, x1 - 1 - inset] * 2]
        nearer = np.abs(corners - self._paper).max(axis=1) < np.abs(corners - color).max(axis=1)
        return int(np.count_nonzero(nearer))

    def _is_barcode(self, box: tuple[int, int, int, int], color: np.ndarray) -> bool:
        """Dark areas in which many whole columns or rows have another colour."""
        if color.min() > 140:
            return False
        x0, y0, x1, y1 = box
        inside = self._raw[y0:y1, x0:x1]
        limit = 0.35 * float(np.abs(color - self._paper).max())
        return any(
            float((np.abs(np.median(inside, axis=axis) - color).max(axis=1) > limit).mean()) > 0.2
            for axis in (0, 1)
        )

    def _is_letter_stroke(self, box: tuple[int, int, int, int], color: np.ndarray, reach: float) -> bool:
        """Small solid blocks with more ink of the same colour beside them are parts of letters."""
        x0, y0, x1, y1 = box
        if max(x1 - x0, y1 - y0) * self._factor > 14 * self._thin:
            return False
        margin = max(3, y1 - y0)
        left = self._raw[y0:y1, max(0, x0 - margin) : max(0, x0 - 1)]
        right = self._raw[y0:y1, x1 + 1 : x1 + margin]
        above = self._raw[max(0, y0 - margin) : max(0, y0 - 1), x0:x1]
        below = self._raw[y1 + 1 : y1 + margin, x0:x1]
        around = np.concatenate([part.reshape(-1, 3) for part in (left, right, above, below)]).astype(
            np.int16
        )
        if not len(around):
            return False
        return float((np.abs(around - color).max(axis=1) <= 3 * reach).mean()) > 0.03

    def _refine(self, box: tuple[int, int, int, int], color: np.ndarray) -> Box | None:
        """Move each side to the exact pixel where the colour starts; None if edges are soft."""
        image = self._page.rgb
        height, width = image.shape[:2]
        f = self._factor
        x0, y0, x1, y1 = (v * f for v in box)
        x1, y1 = (
            min(width, x1 + (f if box[2] >= self._small.shape[1] else 0)),
            min(height, y1 + (f if box[3] >= self._small.shape[0] else 0)),
        )
        sides = [
            _edge(image[y0:y1], x0, color, True, f),
            _edge(image[:, x0:x1].transpose(1, 0, 2), y0, color, True, f),
            _edge(image[y0:y1], x1, color, False, f),
            _edge(image[:, x0:x1].transpose(1, 0, 2), y1, color, False, f),
        ]
        if sum(side is None for side in sides) > 1:
            return None
        exact = [
            float(side if side is not None else rough)
            for side, rough in zip(sides, (x0, y0, x1, y1), strict=True)
        ]
        if exact[2] - exact[0] < self._thin or exact[3] - exact[1] < self._thin:
            return None
        return (exact[0], exact[1], exact[2], exact[3])

    def _exact_color(self, box: Box, color: np.ndarray) -> np.ndarray:
        x0, y0, x1, y1 = (int(v) for v in box)
        step = max(1, int(((x1 - x0) * (y1 - y0) / 8000) ** 0.5))
        pixels = self._page.rgb[y0 + 2 : y1 - 2 : step, x0 + 2 : x1 - 2 : step].reshape(-1, 3)
        near = pixels[np.abs(pixels.astype(np.int16) - color).max(axis=1) <= 14]
        return np.median(near, axis=0) if len(near) else color

    def collect_paper_windows(self, paper: np.ndarray) -> None:
        """Blank rectangles inside coloured areas, such as white entry boxes on a tinted form."""
        reach = 3 if self._page.clean else 6
        f = self._factor
        for outer in list(self._found):
            x0, y0, x1, y1 = (int(v) // f for v in outer.box)
            if min(x1 - x0, y1 - y0) * f < 3 * self._thin:
                continue
            inside = np.zeros(self._small.shape[:2], np.uint8)
            window = (slice(y0 + 1, y1), slice(x0 + 1, x1))
            inside[window] = self._mask(paper, reach)[window]
            closed = cv2.morphologyEx(inside, cv2.MORPH_CLOSE, np.ones((5, 5), np.uint8))
            opened = cv2.morphologyEx(closed, cv2.MORPH_OPEN, np.ones((5, 5), np.uint8))
            contours, _ = cv2.findContours(opened, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)
            for contour in contours:
                bx, by, bw, bh = cv2.boundingRect(contour)
                if min(bw, bh) * f >= 2 * self._thin and cv2.contourArea(contour) > 0.85 * (bw - 1) * (
                    bh - 1
                ):
                    exact = self._refine((bx, by, bx + bw, by + bh), paper)
                    if exact is not None:
                        self._found.append(_Candidate(exact, paper))


def _rectangles(contour: np.ndarray, thin: float) -> list[tuple[int, int, int, int]]:
    """The contour as one rectangle, or a few stacked ones for L- and T-shaped areas."""
    x, y, width, height = cv2.boundingRect(contour)
    if width < 3 or height < 3:
        return []
    shape = np.zeros((height, width), np.uint8)
    cv2.drawContours(shape, [contour], -1, 1, -1, offset=(-x, -y))
    core = _core(shape)
    if core is not None:
        return [(x + core[0], y + core[1], x + core[2], y + core[3])]
    first = np.argmax(shape, axis=1)
    last = width - np.argmax(shape[:, ::-1], axis=1)
    slabs: list[list[int]] = []
    for row in range(height):
        if slabs and abs(first[row] - slabs[-1][0]) <= 2 and abs(last[row] - slabs[-1][2]) <= 2:
            slabs[-1][3] = row + 1
        else:
            slabs.append([int(first[row]), row, int(last[row]), row + 1])
    slabs = [slab for slab in slabs if slab[3] - slab[1] >= max(3, thin)]
    explained = sum((s[2] - s[0]) * (s[3] - s[1]) for s in slabs)
    solid = sum(int(shape[s[1] : s[3], s[0] : s[2]].sum()) for s in slabs)
    if not slabs or len(slabs) > 4 or solid < 0.92 * shape.sum() or solid < 0.92 * explained:
        return []
    return [(x + s[0], y + s[1], x + s[2], y + s[3]) for s in slabs]


def _core(shape: np.ndarray) -> tuple[int, int, int, int] | None:
    """The rectangle a shape is once small spurs are trimmed off; None for any other shape."""
    rows, cols = shape.mean(axis=1), shape.mean(axis=0)
    ys, xs = np.flatnonzero(rows > 0.5 * rows.max()), np.flatnonzero(cols > 0.5 * cols.max())
    x0, y0, x1, y1 = int(xs[0]), int(ys[0]), int(xs[-1]) + 1, int(ys[-1]) + 1
    inside = shape[y0:y1, x0:x1]
    if inside.mean() < 0.8 or inside.sum() < 0.85 * shape.sum():
        return None
    return x0, y0, x1, y1


def _edge(rows: np.ndarray, position: int, color: np.ndarray, starts: bool, factor: int) -> int | None:
    """Exact column near ``position`` where ``color`` starts (or ends); None when it fades in."""
    width = rows.shape[1]
    if (starts and position <= factor) or (not starts and position >= width - factor):
        return 0 if starts else width
    reach = 6 * factor + 4
    begin, end = max(0, position - reach), min(width, position + reach)
    margin = len(rows) // 10
    sampled = rows[margin : len(rows) - margin][:: max(1, len(rows) // 200)]
    if not sampled.size:
        return None
    profile = np.abs(np.median(sampled[:, begin:end], axis=0) - color).max(axis=1)
    anchor = position - begin
    if not starts:
        profile, anchor = profile[::-1], end - position
    near = profile[anchor : anchor + 3 * factor]
    if not len(near):
        return None
    anchor += int(np.argmin(near))
    outside, inside = float(np.median(profile[: 2 + factor])), float(near.min())
    if outside - inside < 3:
        return None
    # A rule along the side is a far clearer border than the step between two pale colours.
    peak = float(profile[max(0, anchor - 4 * factor) : anchor + 1].max())
    level = inside + max(0.5 * (outside - inside), 0.15 * (peak - inside))
    others = np.flatnonzero(profile[:anchor] >= level)
    if not len(others) or profile[anchor] >= level:
        return None
    offset = int(others[-1]) + 1
    if (
        profile[max(0, offset - 5) : offset].max() - inside < 0.7 * (outside - inside)
        or anchor - offset > 4 * factor
    ):
        return None
    return begin + offset if starts else end - offset
