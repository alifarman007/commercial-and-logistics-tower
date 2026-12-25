"""Ruling lines: table borders, underlines and separators, solid, dashed or dotted."""

import math
from dataclasses import dataclass, replace
from itertools import pairwise

import cv2
import numpy as np

from app.vision.image_color import CleanPage, rule_thickness_limit
from app.vision.image_types import Rule, from_hex, ink_hex, to_hex

_LARGEST_LETTER = 0.09
"""Letters are smaller than this share of the long side of the page."""
_AVERAGED = 9
"""Pixels along a line that are averaged to lift it out of the noise."""


@dataclass
class _Line:
    """A line that runs along x: y = offset + slope * x. Vertical lines are handled transposed."""

    start: float
    end: float
    offset: float
    slope: float
    width: float
    style: str = "solid"
    color: str = "#000000"

    @property
    def length(self) -> float:
        return self.end - self.start

    def at(self, x: float | np.ndarray) -> float | np.ndarray:
        return self.offset + self.slope * x


def find_rules(page: CleanPage, contrast: np.ndarray, blur: float) -> list[Rule]:
    """All ruling lines, horizontal ones first."""
    scale = max(contrast.shape)
    horizontal = _Direction(page.rgb, contrast, page.noise, blur, scale)
    vertical = _Direction(cv2.transpose(page.rgb), cv2.transpose(contrast), page.noise, blur, scale)
    broken_rows, broken_columns = horizontal.broken(), vertical.broken()
    rows, columns = horizontal.solid(), vertical.solid()
    rows, columns = horizontal.with_sides(rows, columns), vertical.with_sides(columns, rows)
    columns = vertical.with_ticks(columns, rows)
    rows, columns = horizontal.without_gaps(rows, columns), vertical.without_gaps(columns, rows)
    rows, columns = _drop_headlines(horizontal, rows, columns)
    rows, columns = _drop_letters(contrast, rows, columns, scale)
    rows = broken_rows + [line for line in rows if not _is_part(line, broken_rows)]
    columns = broken_columns + [line for line in columns if not _is_part(line, broken_columns)]
    reach = 0.0015 * scale + 2.5 * blur
    snapped = (
        [_snapped(line, columns, reach) for line in rows],
        [_snapped(line, rows, reach) for line in columns],
    )
    rows, columns = snapped
    _match_styles(rows + columns)
    return [_rule(line, False) for line in rows] + [_rule(line, True) for line in columns]


def _snapped(line: _Line, crossing: list[_Line], reach: float) -> _Line:
    """The line with its ends moved to the outer edge of crossing lines that they only just miss.

    Blur makes lines look longer; without this the corners of tables would not close exactly.
    """
    ends = [line.start, line.end]
    for index, sign in ((0, -1), (1, 1)):
        at = float(line.at(ends[index])) + 0.5
        edges = [
            float(other.at(at)) + 0.5 + sign * other.width / 2
            for other in crossing
            if other.start - reach - 2 <= at <= other.end + reach + 2
        ]
        near = [edge for edge in edges if abs(edge - ends[index]) <= reach]
        if near:
            ends[index] = min(near, key=lambda edge: abs(edge - ends[index]))
    return replace(line, start=ends[0], end=ends[1])


def _match_styles(lines: list[_Line]) -> None:
    """Give lines that were surely drawn with one pen exactly the same colour and width."""
    pens: list[list[_Line]] = []
    for line in lines:
        color = from_hex(line.color)
        for pen in pens:
            first = pen[0]
            alike = abs(first.width - line.width) <= max(0.6, 0.2 * first.width)
            if alike and np.abs(from_hex(first.color) - color).max() <= 24:
                pen.append(line)
                break
        else:
            pens.append([line])
    for pen in pens:
        color = to_hex(np.median([from_hex(line.color) for line in pen], axis=0))
        width = float(np.median([line.width for line in pen]))
        for line in pen:
            line.color, line.width = color, width


def _rule(line: _Line, vertical: bool) -> Rule:
    # Pixel i covers i..i+1, so centre lines are half a pixel further than pixel indices.
    first, second = float(line.at(line.start)) + 0.5, float(line.at(line.end)) + 0.5
    ends = (line.start, first, line.end, second)
    if vertical:
        ends = (first, line.start, second, line.end)
    return Rule(*(round(v, 2) for v in ends), round(line.width, 2), line.color, line.style)  # type: ignore[arg-type]


class _Direction:
    """Finds the lines that run along x in one orientation of the page."""

    def __init__(self, rgb: np.ndarray, contrast: np.ndarray, noise: float, blur: float, scale: int) -> None:
        self._rgb = rgb
        self._blur = blur
        self._contrast = contrast
        self._noise = noise
        self._thickest = rule_thickness_limit((scale,))
        self._shortest = max(18, round(0.0125 * scale))
        self._scale = scale
        self._span = max(1, round(0.021 * scale))
        self._faintest = max(5.0, 1.2 * noise)

    # --- solid lines ---

    def solid(self) -> list[_Line]:
        pieces = self._pieces(self._line_mask())
        gap = 0.8 * self._thickest
        lines = [line for piece in _join(pieces, gap) for line in self._lines_in(piece)]
        lines = _without_duplicates(_join(lines, gap))
        return [line for line in lines if not self._is_bar(line)]

    def _lines_in(self, piece: _Line) -> list[_Line]:
        """The line in a strip of ink; both, perhaps one twice, when blur has melted a double line into one."""
        line = self._measure(piece)
        if line is None:
            return []
        if piece.width < line.width + 4:
            return [line]
        halves = [replace(piece, offset=piece.offset + side * piece.width / 4) for side in (-1, 1)]
        return [line, *filter(None, map(self._measure, halves))]

    def with_sides(self, lines: list[_Line], crossing: list[_Line]) -> list[_Line]:
        """The lines and those that lead from one crossing line to the next, like the sides of small boxes.

        ``solid`` cannot tell these from strokes of letters when they are short or thick.
        """
        found: list[_Line] = []
        across = sorted(crossing, key=lambda other: float(other.at((other.start + other.end) / 2)))
        for index, first in enumerate(across):
            ys = self._rows_of(first)
            left, free = np.asarray(first.at(ys)) + 0.5 + first.width / 2, np.ones(len(ys), bool)
            for second in across[index + 1 :]:
                facing = free & (ys >= second.start) & (ys < second.end)
                if not facing.any():
                    continue
                right = np.asarray(second.at(ys)) + 0.5 - second.width / 2
                distance = float(np.median((right - left)[facing]))
                if distance > 0.04 * self._scale:
                    break
                free &= ~facing
                if distance >= 0.004 * self._scale + 2 * self._blur:
                    found += self._sides(ys[facing], left[facing], right[facing], lines)
        gap = 2 + max((other.width for other in crossing), default=0.0)
        return _without_duplicates(_join(lines + found, gap)) if found else lines

    def _rows_of(self, crossing: _Line) -> np.ndarray:
        return np.arange(max(0, math.ceil(crossing.start)), min(self._contrast.shape[0], int(crossing.end)))

    def _sides(self, ys: np.ndarray, left: np.ndarray, right: np.ndarray, known: list[_Line]) -> list[_Line]:
        """Lines in the rows ``ys`` whose ink fills all of the way from ``left`` to ``right``."""
        inset = 1 + self._blur
        xs = left[:, None] + inset + (right - left - 2 * inset)[:, None] * np.linspace(0, 1, 24)
        weakest = np.percentile(self._contrast[ys[:, None], xs.astype(int)], 10, axis=1)
        last = self._contrast.shape[1] - 1
        level = float(np.median(self._contrast[ys, (left - 1).astype(int).clip(0, last)]))
        dark = weakest >= max(10.0, 3.0 * self._noise, 0.4 * level)
        for line in known:
            middle = float(line.at((left[0] + right[0]) / 2))
            if line.start <= left[0] + 6 and line.end >= right[0] - 6:
                dark[np.abs(ys - middle) <= line.width / 2 + 2 + self._blur] = False
        sides = []
        for first, final in _runs(dark & np.r_[True, np.diff(ys) == 1]):
            row, width = (first + final) // 2, float(final - first + 1)
            if width <= 1.6 * self._thickest and right[row] - left[row] >= 2 * width:
                center = float(ys[first] + ys[final]) / 2
                side = self._measure(_Line(float(left[row]), float(right[row]), center, 0.0, width), True)
                sides += [side] if side else []
        return sides

    def with_ticks(self, lines: list[_Line], crossing: list[_Line]) -> list[_Line]:
        """The lines and the rows of equal short strokes that stand on one line, as in fields for digits."""
        found: list[_Line] = []
        shortest, longest = round(0.004 * self._scale), round(0.03 * self._scale)
        for base in crossing:
            ys = self._rows_of(base)
            if not len(ys):
                continue
            middle = np.asarray(base.at(ys)) + 0.5
            limit = 0.4 * float(np.median(self._at(ys, middle[:, None])))
            for sign in (-1, 1):
                edge = middle + sign * (base.width / 2 + self._blur + 0.5)
                strokes = self._at(ys, edge[:, None] + sign * np.linspace(0, shortest, 4)) >= limit
                runs = _runs(strokes.all(axis=1))
                if len(runs) < 4:
                    continue
                rows = np.array([(first + final) // 2 for first, final in runs])
                ink = self._at(ys[rows], edge[rows, None] + sign * np.arange(longest + 1)) >= limit
                lengths = np.where(ink.all(axis=1), 0, ink.argmin(axis=1))
                found += self._ticks(ys, edge, sign, runs, lengths, base)
        return _without_duplicates(lines + found) if found else lines

    def _at(self, ys: np.ndarray, xs: np.ndarray) -> np.ndarray:
        """Contrast at places in the rows ``ys``; there is none outside of the page."""
        columns = np.floor(xs).astype(int)
        last = self._contrast.shape[1] - 1
        return np.where(
            (columns >= 0) & (columns <= last), self._contrast[ys[:, None], columns.clip(0, last)], 0
        )

    def _ticks(
        self,
        ys: np.ndarray,
        edge: np.ndarray,
        sign: int,
        runs: list[tuple[int, int]],
        lengths: np.ndarray,
        base: _Line,
    ) -> list[_Line]:
        """The strokes on one side of ``base`` when all of them are alike and evenly spaced.

        The stems of letters like "m" are too, but stand closer than digits written by hand.
        """
        widths = np.array([final - first + 1 for first, final in runs])
        centers = np.array([(ys[first] + ys[final]) / 2 for first, final in runs])
        usual, pitch = float(np.median(lengths)), float(np.median(np.diff(centers)))
        steps = np.diff(centers) / pitch
        if (
            pitch < 0.008 * self._scale
            or np.abs(lengths - usual).max() > max(2.0, 0.12 * usual)
            or widths.max() > 1.6 * base.width + 2 * self._blur + 2
            or (np.abs(steps - np.rint(steps)) * pitch).max() > max(1.5, 0.08 * pitch)
            or usual < 2 * float(np.median(widths))
        ):
            return []
        ticks = []
        for (first, final), center, width in zip(runs, centers, widths, strict=True):
            near = float(edge[(first + final) // 2])
            start, end = sorted((near, near + sign * usual))
            tick = self._measure(_Line(start, end, float(center), 0.0, float(width)), True)
            if not tick:
                return []
            ticks.append(tick)
        return ticks

    def without_gaps(self, lines: list[_Line], crossing: list[_Line]) -> list[_Line]:
        """The lines, cut where they were joined across the empty space between two boxes."""
        result = []
        for line in lines:
            ends = sorted(
                (float(other.at(line.at(line.start))) + 0.5, other.width / 2)
                for other in crossing
                if other.start - 2 <= float(line.at((line.start + line.end) / 2)) <= other.end + 2
            )
            for (first, half), (second, other_half) in pairwise(ends):
                start, end = first + half, second - other_half
                if start > line.start + 2 and end < line.end - 2 and self._is_empty(line, start, end):
                    result.append(replace(line, end=start))
                    line = replace(line, start=end)
            result.append(line)
        return result

    def _is_empty(self, line: _Line, start: float, end: float) -> bool:
        """Whether a line has no ink between two places."""
        inset = 1 + self._blur
        if end - start < 2 * inset + 2 or end - start > 0.02 * self._scale:
            return False
        xs = np.arange(int(start + inset), int(end - inset) + 1)
        inside = np.linspace(line.start + 2, line.end - 3, 60)
        levels = []
        for at in (xs, inside.astype(int)):
            ys = np.rint(np.asarray(line.at(at))).astype(int)[:, None] + np.arange(-1, 2)
            levels.append(self._contrast[ys.clip(0, self._contrast.shape[0] - 1), at[:, None]].max(axis=1))
        return bool(np.median(levels[0]) < 0.12 * np.median(levels[1]) + 1.5 * self._noise)

    def is_headline(self, line: _Line, columns: list[_Line]) -> bool:
        """The line that joins Bengali and Hindi letters: strokes hang below all of it, few stand above.

        ``columns`` lead from one line to another one. The sides of boxes do that, strokes of letters
        only where the text is underlined.
        """
        height, width = self._contrast.shape
        xs = np.arange(max(0, int(line.start)), min(width, int(line.end)))
        edge = np.asarray(line.at(xs)) + 0.5
        half = line.width / 2 + self._blur
        steps = np.arange(1, max(3, round(0.0012 * self._scale)) + 1)[:, None]
        limit = 0.35 * float(np.median(self._contrast[np.clip(edge.astype(int), 0, height - 1), xs]))
        above, below = (
            np.flatnonzero(np.diff(np.r_[False, touching].astype(int)) == 1)
            for touching in (
                self._contrast[np.clip(side.astype(int), 0, height - 1), xs].min(axis=0) >= limit
                for side in (edge - half - steps, edge + half + steps)
            )
        )
        level = float(line.at((line.start + line.end) / 2))
        sides = np.array([float(column.at(level)) + 0.5 - column.width / 2 for column in columns]) - xs[0]
        free = np.abs(below[:, None] - sides).min(axis=1, initial=np.inf) > 2.5 + self._blur
        few = 2 if line.length <= 40 * line.width else 3
        if len(below) < few or len(above) > 0.6 * len(below) + 0.5:
            return False
        gaps = np.diff(np.r_[0, below, len(xs)])
        # The line on top of a row of boxes ends at the outer sides of these boxes.
        if free.sum() < max(few, 0.25 * len(below)) and max(gaps[0], gaps[-1]) <= 3 * line.width + 2:
            return False
        if gaps.max() > max(22 * line.width, 0.016 * self._scale):
            return False
        # Letters stand under its ends too, though not all of them touch it there.
        depth = np.arange(1, round(9 * line.width) + 1)[:, None]
        under = self._contrast[np.clip((edge + half + depth).astype(int), 0, height - 1), xs].max(axis=0)
        letters = np.flatnonzero(under >= limit)
        return max(int(letters[0]), len(xs) - int(letters[-1])) <= 6 * line.width + 2

    def _is_bar(self, line: _Line) -> bool:
        """Bars of a barcode have several others of the same length right beside them."""
        if line.length > 0.12 * self._scale:
            return False
        height, width = self._contrast.shape
        xs = np.linspace(line.start + 2, line.end - 3, 25).astype(int).clip(0, width - 1)
        reach = round(0.016 * self._scale)
        ys = np.rint(np.asarray(line.at(xs))).astype(int)[None] + np.arange(-reach, reach + 1)[:, None]
        around = np.where((ys >= 0) & (ys < height), self._contrast[ys.clip(0, height - 1), xs], 0)
        always = np.percentile(around, 20, axis=1) >= 0.5 * float(np.median(around[reach]))
        return int(np.count_nonzero(np.diff(always.astype(int)) == 1)) >= 5

    def _line_mask(self) -> np.ndarray:
        """Pixels inside long, evenly dark horizontal runs.

        Averaging along the run lifts pale lines out of the noise; comparing with the weakest pixel
        of the run rejects text, whose runs always contain gaps.
        """
        run = (_AVERAGED, 1)
        average = cv2.blur(self._contrast, run)
        weakest = cv2.erode(self._contrast, np.ones((1, _AVERAGED), np.uint8))
        limit = max(10.0, 3.0 * self._noise)
        # Zero wherever weakest + 2 * noise falls below 0.6 * average.
        needed = cv2.addWeighted(average, 0.6, average, 0, -2 * self._noise)
        mask = ((average >= limit) & (weakest >= needed)).astype(np.uint8)
        mask = cv2.morphologyEx(mask, cv2.MORPH_CLOSE, np.ones((1, _AVERAGED), np.uint8))
        return cv2.morphologyEx(mask, cv2.MORPH_OPEN, np.ones((1, self._shortest), np.uint8))

    def _pieces(self, mask: np.ndarray) -> list[_Line]:
        count, labels, stats, _ = cv2.connectedComponentsWithStats(mask, connectivity=8)
        lines = []
        for index in range(1, count):
            x, y, width, height, area = (int(v) for v in stats[index])
            thickness = area / width
            if thickness > 1.6 * self._thickest or height > thickness + 6 + 0.04 * width:
                continue
            part = labels[y : y + height, x : x + width] == index
            columns = np.arange(0, width, max(1, width // 200))
            weights = part[:, columns]
            filled = weights.sum(axis=0)
            columns, weights, filled = columns[filled > 0], weights[:, filled > 0], filled[filled > 0]
            if len(columns) < 3:
                continue
            centers = (np.arange(height)[:, None] * weights).sum(axis=0) / filled + y
            offset, slope = _fit(columns + x, centers)
            lines.append(_Line(x, x + width, offset, slope, thickness))
        return lines

    def _measure(self, line: _Line, connected: bool = False) -> _Line | None:
        """Exact position, width and colour from the pixels; None when it is no ruling line.

        A line that is ``connected`` to others at both ends may be short.
        """
        if line.length < (6 if connected else self._shortest):
            return None
        margin = min(4.0, line.length / 10)
        xs = np.linspace(line.start + margin, line.end - 1 - margin, int(min(240, line.length // 3))).astype(
            int
        )
        reach = int(np.ceil(line.width / 2)) + 7
        offsets = np.arange(-reach, reach + 1)
        # Lines often run exactly between two pixel rows; the odd constant keeps rounding stable.
        middle = np.floor(np.asarray(line.at(xs)) + 0.4).astype(int)
        ys = middle[:, None] + offsets[None]
        inside = (ys >= 0) & (ys < self._contrast.shape[0])
        samples = np.where(
            inside, self._contrast[np.clip(ys, 0, self._contrast.shape[0] - 1), xs[:, None]], 0
        )
        profile = np.median(samples, axis=0)
        core = reach + int(np.argmax(profile[reach - 3 : reach + 4])) - 3
        peak = float(profile[core])
        # The grain of a photo has short pale lines of its own.
        clear = 2.0 if line.length < 0.06 * self._scale else 1.0
        if peak < clear * max(10.0, 3.0 * self._noise):
            return None
        span = profile >= 0.5 * peak
        low, high = core, core
        while low > 0 and span[low - 1]:
            low -= 1
        while high < len(span) - 1 and span[high + 1]:
            high += 1
        if low == 0 or high == len(span) - 1:
            return None
        if not self._is_isolated(samples, low, high, peak, 1 if line.length > 3 * self._shortest else 0):
            return None
        width, boost = self._true_width(_ink_of(profile[max(0, low - 3) : high + 4], peak), peak)
        if width > 1.05 * self._thickest or line.length < (2 if connected else 12) * width:
            return None
        center = self._centers(samples, middle, offsets, low, high)
        offset, slope = _fit(xs, center)
        if _is_bent(center - offset - slope * xs, line.length):
            return None
        color = self._color(xs, offset + slope * xs, boost)
        exact = replace(line, offset=offset, slope=slope, width=width, color=color)
        self._extend(exact)
        return exact

    def _extend(self, line: _Line) -> None:
        """Move the ends to where the colour of the line really stops.

        Averaging makes lines too long, and the edge of a filled cell can hide a piece of them.
        """
        height, width = self._contrast.shape
        inner = np.linspace(line.start + 2, line.end - 3, 60).astype(int)
        row = np.clip(np.rint(line.at(inner)).astype(int), 0, height - 1)
        ink = np.median(self._rgb[row, inner], axis=0)
        away = int(line.width) + 4
        # One side can be the twin of a double line, so the side that differs more from the line counts.
        beside = [np.clip(row + side, 0, height - 1) for side in (-away, away)]
        limit = 0.5 * max(float(np.abs(ink - np.median(self._rgb[y, inner], axis=0)).max()) for y in beside)

        def is_line(x: int) -> bool:
            y = round(float(line.at(x)))
            return 0 <= x < width and 0 <= y < height and np.abs(self._rgb[y, x] - ink).max() <= limit

        def follow(x: int, step: int) -> int:
            """``x`` is the last pixel of the line in direction ``step``."""
            x = next((x - step * back for back in range(_AVERAGED) if is_line(x - step * back)), x)
            for _ in range(int(self._thickest)):
                if not is_line(x + step):
                    break
                x += step
            return x

        line.start, line.end = follow(int(line.start), -1), follow(int(line.end) - 1, 1) + 1

    @staticmethod
    def _is_isolated(samples: np.ndarray, low: int, high: int, peak: float, play: int) -> bool:
        """A line has a calm surface at both sides and the same darkness along its length.

        The ends of long lines may lie ``play`` pixels beside their first estimate.
        """
        last = samples.shape[1] - 1

        def calm(edge: int, step: int) -> bool:
            near, far, farther = (
                samples[:, min(max(0, edge + step * away), last)] < 0.35 * peak for away in (2, 3, 4)
            )
            # The twin of a double line begins after a clean gap of two or three pixels.
            return bool((far | farther).mean() >= 0.5 or near.mean() >= 0.9)

        shifts = range(-play, play + 1)
        along = np.max([samples[:, low + shift : high + 1 + shift].mean(axis=1) for shift in shifts], axis=0)
        # A coloured cell often covers half of the line around it.
        even = np.percentile(along, 15) >= 0.45 * np.median(along)
        return bool(even and calm(low, -1) and calm(high, 1))

    def _true_width(self, total: float, peak: float, pitch: float = math.inf) -> tuple[float, float]:
        """Width before the picture was blurred, and how much blurring weakened the ink.

        Blur keeps the total amount of ink but lowers its peak; both together give the width. Equal
        marks that repeat every ``pitch`` spill some ink into each other.
        """
        # The pixel grid adds a little blur of its own to scans; software draws on the grid.
        spread = 2.83 * (self._blur if self._noise < 0.5 else (self._blur**2 + 0.2) ** 0.5)
        widths = np.arange(1.0, max(2.0, min(total / peak, pitch)) + 0.05, 0.05)
        spilled = [math.erf((2 * pitch + w) / spread) - math.erf((2 * pitch - w) / spread) for w in widths]
        loss = np.array([math.erf(w / spread) for w in widths]) + spilled
        error = np.abs(total / widths * loss - peak) + 1000 * (total / widths > 262)
        best = int(np.argmin(error))
        return float(widths[best]), max(1.0, float(1 / loss[best]))

    @staticmethod
    def _centers(
        samples: np.ndarray, middle: np.ndarray, offsets: np.ndarray, low: int, high: int
    ) -> np.ndarray:
        window = slice(max(0, low - 1), high + 2)
        weights = samples[:, window].astype(np.float32) + 1e-3
        return middle + (weights * offsets[window]).sum(axis=1) / weights.sum(axis=1)

    def _color(self, xs: np.ndarray, center: np.ndarray, boost: float = 1.0) -> str:
        """Typical colour of the darkest pixel across the line, strengthened by ``boost``."""
        height = self._contrast.shape[0]
        ys = np.clip(np.rint(center).astype(int)[:, None] + np.arange(-2, 3), 0, height - 1)
        best = np.argmax(self._contrast[ys, xs[:, None]], axis=1)
        ink = np.median(self._rgb[ys[np.arange(len(xs)), best], xs], axis=0)
        away = np.clip(np.rint(center).astype(int)[:, None] + np.array([-8, -7, 7, 8]), 0, height - 1)
        surface = np.percentile(self._rgb[away, xs[:, None]].reshape(-1, 3), 75, axis=0)
        # Scans show black ink as dark grey, software does not.
        black = 40 if self._noise < 0.5 else 90
        return ink_hex(np.clip(surface - (surface - ink) * boost, 0, 255), black=black)

    # --- dashed and dotted lines ---

    def broken(self) -> list[_Line]:
        """Dashed and dotted lines, longest first."""
        lines: list[_Line] = []
        for strip in sorted(self._pieces(self._strip_mask()), key=lambda strip: strip.length, reverse=True):
            line = None if _is_part(strip, lines) else self._rhythmic(strip)
            if line:
                lines.append(line)
        return lines

    def _strip_mask(self) -> np.ndarray:
        """Narrow strips that are dark on average and have a calm surface close by at both sides.

        The average spans whole marks and gaps, so it does not matter whether marks are separate or
        have melted together, nor that a letter or another line touches some of them.
        """
        average = cv2.blur(self._contrast, (self._span, 1))
        near = np.ones((round(0.0036 * self._scale) + 1, 1), np.uint8)
        above = cv2.erode(average, near, anchor=(0, len(near) - 1))
        below = cv2.erode(average, near, anchor=(0, 0))
        calm = cv2.compare(cv2.max(above, below), cv2.convertScaleAbs(average, alpha=0.45), cv2.CMP_LE)
        mask = cv2.bitwise_and(calm, cv2.compare(average, self._faintest, cv2.CMP_GE))
        return cv2.morphologyEx(mask // 255, cv2.MORPH_OPEN, np.ones((1, 3 * self._shortest), np.uint8))

    def _rhythmic(self, strip: _Line) -> _Line | None:
        """The whole broken line that a strip belongs to; None when its ink has no rhythm."""
        xs = np.arange(max(0, int(strip.start)), min(self._contrast.shape[1], int(strip.end)))
        along = self._along(strip, xs)
        pale, dark = np.percentile(along, (15, 85))
        if dark - pale < 0.15 * dark:
            return None
        over = self._over(along, pale, dark, self._span)
        pitch = _pitch(over, round(0.04 * self._scale))
        if pitch == 0:
            return None
        marks = _Marks.cut(over, pitch)
        if marks.steady.sum() < max(6, 0.5 * len(marks.steady)):
            return None
        line = self._centered(strip, xs[over > 0])
        along = self._along(line, np.arange(self._contrast.shape[1]))
        row = _Marks.cut(self._over(along, pale, dark, max(self._span, round(2 * pitch))), marks.pitch)
        marks = row.run_through(strip, along >= (pale + dark) / 2)
        if marks.steady.sum() < max(6, 0.7 * len(marks.steady)):
            return None
        if marks.ends[-1] - marks.starts[0] < 2 * self._shortest or not self._is_free(line, marks):
            return None
        drawn = self._drawn(line, marks, along)
        if drawn:
            drawn.start, drawn.end = row.outer_ends(marks)
        return drawn

    def _along(self, line: _Line, xs: np.ndarray) -> np.ndarray:
        """Darkness along the middle of a line."""
        return self._samples(line, xs, 1)[1].mean(axis=1, dtype=np.float32)

    def _over(self, along: np.ndarray, pale: float, dark: float, span: int) -> np.ndarray:
        """How much darker a line is than its average over ``span``; blots count as ordinary marks."""
        along = np.clip(along, pale, dark)
        return along - np.maximum(cv2.blur(along[None], (span, 1))[0], self._faintest)

    def _centered(self, line: _Line, xs: np.ndarray) -> _Line:
        """The line moved to the middle of its ink at ``xs``."""
        middle, samples = self._samples(line, xs, 9)
        low, high = _band(samples.mean(axis=0))
        offset, slope = _fit(xs, self._centers(samples, middle, np.arange(-9, 10), low, high))
        return replace(line, offset=offset, slope=slope)

    def _is_free(self, line: _Line, marks: "_Marks") -> bool:
        """Whether the ink beside a line is independent of its marks, unlike that of letters and patterns."""
        near, close = max(2, round(0.003 * self._scale)), max(2, round(0.0008 * self._scale))
        centers = np.sort(np.concatenate([marks.starts + marks.ends, marks.ends[:-1] + marks.starts[1:]])) / 2
        xs = np.arange(int(centers[0]), min(self._contrast.shape[1], int(centers[-1]) + 1))
        _, samples = self._samples(line, xs, near + int(self._thickest))
        profile = np.median(samples[(centers[::2] - xs[0]).astype(int)], axis=0)
        low, high = _band(profile)
        ink = samples >= max(0.35 * float(profile[low : high + 1].max()), 3 * self._noise)
        # Marks and gaps alternate; windows of equal size around their centres can be compared.
        windows = ((centers[:-1] + centers[1:]) / 2 - xs[0]).astype(int)
        crowded = []
        for side in (
            ink[:, max(0, low - 1 - near) : max(0, low - 1)][:, ::-1],
            ink[:, high + 2 : high + 2 + near],
        ):
            beside, grown = side.any(axis=1), side[:, :close].all(axis=1)
            touched = np.logical_or.reduceat(beside, windows)
            if abs(touched[::2].mean() - touched[1::2].mean()) > max(0.25, len(marks.starts) ** -0.5):
                return False
            if np.logical_or.reduceat(grown, windows)[1::2].mean() > 0.4:
                return False
            crowded.append(float(beside.mean()))
        return min(crowded) <= 0.3 and max(crowded) <= min(0.7, len(marks.starts) / 15)

    def _drawn(self, line: _Line, marks: "_Marks", along: np.ndarray) -> _Line | None:
        """Exact position, width, colour and style of a broken line; None when its marks look wrong."""
        xs = ((marks.starts + marks.ends) / 2)[marks.steady].astype(int)
        middle, samples = self._samples(line, xs, 9)
        profile = np.median(samples, axis=0)
        low, high = _band(profile)
        offset, slope = _fit(xs, self._centers(samples, middle, np.arange(-9, 10), low, high))
        peak = float(profile[low : high + 1].max())
        width, boost = self._true_width(_ink_of(profile[max(0, low - 3) : high + 4], peak), peak)
        # The same along the line: melted marks are paler and look longer or shorter than they are.
        cuts = (marks.ends[:-1] + marks.starts[1:]) / 2
        ink = np.diff(np.interp(cuts, np.arange(len(along) + 1), np.append(0, np.cumsum(along))))
        ink = float(np.percentile(ink[marks.steady[1:-1]], 60)) * peak / float(np.percentile(along[xs], 60))
        step = float(np.median(np.diff(cuts)))
        length, more = self._true_width(ink * boost, peak * boost, step)
        style = "dotted" if length <= 1.5 * width else "dashed"
        shortest = max(0.5 * width - 0.5, (0.2 if style == "dotted" else 0.42) * step)
        if width > max(0.0026 * self._scale + 0.5, 0.4 * length) or length < shortest:
            return None
        # Strokes of large letters can be as even as dots, but never for long.
        if marks.ends[-1] - marks.starts[0] < 20 * width or peak < max(10.0, 3.0 * self._noise):
            return None
        color = self._color(xs, offset + slope * xs, boost * more)
        return replace(line, offset=offset, slope=slope, width=width, style=style, color=color)

    def _samples(self, line: _Line, xs: np.ndarray, reach: int) -> tuple[np.ndarray, np.ndarray]:
        """Contrast across a line at every ``xs``, and the pixel rows on which the samples are centred."""
        # Lines often run exactly between two pixel rows; the odd constant keeps rounding stable.
        middle = np.floor(np.asarray(line.at(xs)) + 0.4).astype(int)
        ys = middle[:, None] + np.arange(-reach, reach + 1)
        height = self._contrast.shape[0]
        inside = (ys >= 0) & (ys < height)
        return middle, np.where(inside, self._contrast[ys.clip(0, height - 1), xs[:, None]], 0)


@dataclass
class _Marks:
    """The dark parts of a line one after the other."""

    starts: np.ndarray
    ends: np.ndarray
    steady: np.ndarray
    """Whether a mark belongs to three equal ones that lie a pitch apart."""
    linked: np.ndarray
    """Whether the next of these three exists."""
    pitch: float

    @property
    def slack(self) -> float:
        """Distance by which marks may miss their place."""
        return 1 + 0.03 * self.pitch

    @classmethod
    def cut(cls, over: np.ndarray, pitch: float) -> "_Marks":
        """The marks of a profile that is positive inside of them."""
        dark = over > 0
        cuts = np.flatnonzero(dark[:-1] != dark[1:])
        edges = cuts + over[cuts] / (over[cuts] - over[cuts + 1]) + 0.5
        edges = edges[int(dark[0]) :]
        edges = edges[: len(edges) // 2 * 2]
        none = np.zeros(len(edges) // 2, bool)
        marks = cls(edges[::2], edges[1::2], none, none, pitch)
        if len(none):
            following = np.searchsorted(marks.starts, marks.starts + pitch - marks.slack)
            following = following.clip(max=len(none) - 1)
            steps = np.stack([marks.starts[following] - marks.starts, marks.ends[following] - marks.ends])
            fits = (np.abs(steps - pitch) <= marks.slack).all(axis=0)
            first = np.flatnonzero(fits & fits[following])
            marks.linked, marks.steady = none.copy(), none.copy()
            marks.linked[np.append(first, following[first])] = True
            marks.steady[np.concatenate([first, following[first], following[following[first]]])] = True
            if len(first):
                marks.pitch = float(steps[:, first].mean())
        return marks

    def run_through(self, strip: _Line, inked: np.ndarray) -> "_Marks":
        """Only the marks of the line that runs through ``strip``."""
        steady = np.flatnonzero(self.steady)
        if not len(steady):
            return self
        led = np.zeros(len(self.starts) + 1, bool)  # The last one is the place behind the last mark.
        led[np.searchsorted(self.starts, self.starts[self.linked] + self.pitch - self.slack)] = True
        apart = ~(self.linked[steady[:-1]] | led[steady[1:]])
        for index in np.flatnonzero(apart):
            apart[index] = not self._goes_on(steady[max(0, index - 1) : index + 1], steady[index + 1], inked)
        run = np.concatenate([[0], np.cumsum(apart)])
        inside = (self.starts[steady] < strip.end) & (self.ends[steady] > strip.start)
        chosen = steady[run == int(np.bincount(run, inside).argmax())]
        part = slice(chosen[0], chosen[-1] + 1)
        return replace(self, starts=self.starts[part], ends=self.ends[part], steady=self.steady[part])

    def _goes_on(self, before: np.ndarray, after: int, inked: np.ndarray) -> bool:
        """Whether ink covers every place between two marks where a mark of the line belongs."""
        steps = np.stack([self.starts[after] - self.starts[before], self.ends[after] - self.ends[before]])
        count = np.rint(steps[0] / self.pitch)
        missed = np.abs(steps - count * self.pitch).max(axis=0)
        best = int(np.argmin(missed))
        if missed[best] > 2 * self.slack:
            return False
        start, end = self.starts[before[best]], self.ends[before[best]]
        places = np.linspace(start, self.starts[after], int(count[best]) + 1)[1:-1, None]
        places = (places + np.arange(max(1, int(end - start))) + 0.5).astype(int)
        return count[best] <= 2 or bool(inked[places].mean(axis=1).min() >= 0.6)

    def outer_ends(self, chosen: "_Marks") -> tuple[float, float]:
        """Ends of a run, with a last mark that is cut off or has melted into something else."""
        start, end = float(chosen.starts[0]), float(chosen.ends[-1])
        before = int(np.searchsorted(self.starts, start)) - 1
        after = int(np.searchsorted(self.starts, end))
        if before >= 0:
            fits = np.abs(chosen.ends - self.pitch - self.ends[before]) <= self.slack
            if fits.any():
                start = max(float(self.starts[before]), float(chosen.starts[fits][0] - self.pitch))
        if after < len(self.starts):
            fits = np.abs(chosen.starts + self.pitch - self.starts[after]) <= self.slack
            if fits.any():
                end = min(float(self.ends[after]), float(chosen.ends[fits][-1] + self.pitch))
        return start, end


def _pitch(over: np.ndarray, longest: int) -> float:
    """The shift by which a profile looks most like itself, 0.0 when it does not."""
    size = len(over)
    power = np.abs(np.fft.rfft(over, 2 * size)) ** 2
    alike = np.fft.irfft(power)[: min(longest, size // 2)]
    alike = alike / np.arange(size, size - len(alike), -1)
    peaks = np.flatnonzero((alike[1:-1] > alike[:-2]) & (alike[1:-1] >= alike[2:])) + 1
    if not len(peaks):
        return 0.0
    before, top, behind = alike[peaks - 1], alike[peaks], alike[peaks + 1]
    shift = (before - behind) / 2 / np.minimum(before + behind - 2 * top, -1e-9)
    height = top - (before - behind) * shift / 4
    if height.max() < 0.4 * alike[0]:
        return 0.0
    first = int(np.argmax(height >= 0.8 * height.max()))
    return float(peaks[first] + shift[first])


def _ink_of(profile: np.ndarray, peak: float) -> float:
    """Ink of a line in a profile across it, without a shade that lies over the paper on both sides."""
    shade = min(float(profile[0]), float(profile[-1]), 0.3 * peak)
    return float(np.maximum(profile - shade, 0).sum())


def _band(profile: np.ndarray) -> tuple[int, int]:
    """First and last row of the ink in the middle of a profile across a line."""
    middle = len(profile) // 2
    core = middle + int(np.argmax(profile[middle - 3 : middle + 4])) - 3
    pale = np.flatnonzero(profile < 0.5 * profile[core])
    after = int(np.searchsorted(pale, core))
    return (int(pale[after - 1]) + 1 if after else 0), (
        int(pale[after]) - 1 if after < len(pale) else len(profile) - 1
    )


def _is_part(line: _Line, others: list[_Line]) -> bool:
    """Whether most of a line lies on one of the others."""
    for other in others:
        shared = min(line.end, other.end) - max(line.start, other.start)
        middle = (max(line.start, other.start) + min(line.end, other.end)) / 2
        distance = abs(float(line.at(middle)) - float(other.at(middle)))
        if shared > 0.5 * line.length and distance <= (line.width + other.width) / 2 + 0.5:
            return True
    return False


def _runs(marked: np.ndarray) -> list[tuple[int, int]]:
    """First and last index of every group of neighbours that are marked."""
    cuts = np.flatnonzero(np.diff(np.r_[False, marked, False].astype(int)))
    return list(zip(cuts[::2].tolist(), (cuts[1::2] - 1).tolist(), strict=True))


def _straight(x: np.ndarray, y: np.ndarray) -> tuple[float, float]:
    """Least squares slope and offset."""
    middle, height = x.mean(), y.mean()
    away = x - middle
    slope = float(away @ (y - height)) / max(float(away @ away), 1e-9)
    return slope, height - slope * middle


def _fit(x: np.ndarray, y: np.ndarray) -> tuple[float, float]:
    """Line through the points, ignoring outliers such as touching letters."""
    x, y = np.asarray(x, float), np.asarray(y, float)
    if np.ptp(x) < 1:
        return float(np.median(y)), 0.0
    keep = np.ones(len(x), bool)
    for _ in range(3):
        slope, offset = _straight(x[keep], y[keep])
        error = np.abs(y - offset - slope * x)
        limit = max(0.5, 2.5 * float(np.median(error)))
        if (error <= limit).sum() < 3:
            break
        keep = error <= limit
    return float(offset), float(slope)


def _is_bent(error: np.ndarray, length: float) -> bool:
    """Arcs of stamps and logos leave the straight line in the middle; warped paper does so less."""
    third = len(error) // 3
    if third < 2:
        return False
    outside = np.concatenate([error[:third], error[-third:]])
    return abs(float(np.median(error[third:-third]) - np.median(outside))) > max(1.0, 0.006 * length)


def _join(pieces: list[_Line], largest_gap: float) -> list[_Line]:
    """Connect pieces of one line across crossing lines and small breaks."""
    joined: list[_Line] = []
    for piece in sorted(pieces, key=lambda line: line.start):
        best: _Line | None = None
        for line in joined:
            gap = piece.start - line.end
            middle = (piece.start + line.end) / 2
            aligned = abs(float(piece.at(middle)) - float(line.at(middle))) <= 2.5
            alike = max(piece.width, line.width) <= 2.5 * min(piece.width, line.width) + 1.5
            if gap <= largest_gap and piece.end > line.end and aligned and alike:
                best = line
                break
        if best is None:
            joined.append(replace(piece))
            continue
        weight = piece.length / (piece.length + best.length)
        ends = float(best.at(best.start)), float(piece.at(piece.end))
        if piece.length > 3 * piece.width and best.length > 3 * best.width:
            best.slope = (ends[1] - ends[0]) / (piece.end - best.start)
            best.offset = ends[0] - best.slope * best.start
        best.width = best.width * (1 - weight) + piece.width * weight
        if weight > 0.5:
            best.color = piece.color
        best.end = piece.end
    return joined


def _without_duplicates(lines: list[_Line]) -> list[_Line]:
    kept: list[_Line] = []
    for line in sorted(lines, key=lambda item: item.length, reverse=True):
        for other in kept:
            shared = min(line.end, other.end) - max(line.start, other.start)
            middle = (max(line.start, other.start) + min(line.end, other.end)) / 2
            distance = abs(float(line.at(middle)) - float(other.at(middle)))
            if shared > 0.5 * line.length and distance <= (line.width + other.width) / 2 + 0.5:
                break
        else:
            kept.append(line)
    return kept


def _paint(mask: np.ndarray, line: _Line, value: int, extra: float) -> None:
    """Draw a horizontal line into a mask."""
    height, width = mask.shape
    half = line.width / 2 + extra
    steps = max(1, int(np.ceil(abs(line.slope) * line.length)))
    edges = np.linspace(line.start - extra, line.end + extra, steps + 1)
    for left, right in pairwise(edges.tolist()):
        center = float(line.at((left + right) / 2)) + 0.5
        y0, y1 = max(0, round(center - half)), min(height, round(center + half))
        mask[y0:y1, max(0, int(left)) : min(width, int(np.ceil(right)))] = value


def paint_rules(shape: tuple[int, int], rules: list[Rule], extra: float) -> tuple[np.ndarray, np.ndarray]:
    """Masks of the pixels covered by horizontal and by vertical rules."""
    rows, columns = np.zeros(shape, np.uint8), np.zeros((shape[1], shape[0]), np.uint8)
    for rule in rules:
        if abs(rule.x2 - rule.x1) >= abs(rule.y2 - rule.y1):
            slope = (rule.y2 - rule.y1) / max(1e-6, rule.x2 - rule.x1)
            _paint(
                rows, _Line(rule.x1, rule.x2, rule.y1 - 0.5 - slope * rule.x1, slope, rule.width), 1, extra
            )
        else:
            slope = (rule.x2 - rule.x1) / max(1e-6, rule.y2 - rule.y1)
            _paint(
                columns, _Line(rule.y1, rule.y2, rule.x1 - 0.5 - slope * rule.y1, slope, rule.width), 1, extra
            )
    return rows, cv2.transpose(columns)


def _drop_letters(
    contrast: np.ndarray, rows: list[_Line], columns: list[_Line], scale: int
) -> tuple[list[_Line], list[_Line]]:
    """Remove straight strokes of large letters.

    A stroke belongs to a letter when its connected ink is letter-sized and either has more ink
    than straight lines explain or stands beside other ink of the same height.
    """
    largest = _LARGEST_LETTER * scale
    if all(line.length > largest for line in rows + columns):
        return rows, columns
    limit = max(24.0, 0.3 * float(np.percentile(contrast[::7, ::7], 99.5)))
    mask = (contrast >= limit).astype(np.uint8)
    count, labels, stats, _ = cv2.connectedComponentsWithStats(mask, connectivity=8)
    lines_only = np.zeros_like(mask)
    for line in rows:
        _paint(lines_only, line, 1, 1)
    turned = np.zeros(mask.shape[::-1], np.uint8)
    for line in columns:
        _paint(turned, line, 1, 1)
    lines_only |= cv2.transpose(turned)
    explained = np.bincount(labels[lines_only > 0], minlength=count) / np.maximum(1, stats[:, 4])

    def is_letter(line: _Line, vertical: bool) -> bool:
        if line.length > largest:
            return False
        along = np.linspace(line.start + 1, line.end - 2, 15).astype(int)
        across = np.rint(line.at(along)).astype(int)
        ys, xs = (along, across) if vertical else (across, along)
        ys, xs = np.clip(ys, 0, mask.shape[0] - 1), np.clip(xs, 0, mask.shape[1] - 1)
        found = labels[ys, xs]
        found = found[found > 0]
        if not len(found):
            return False
        index = int(np.bincount(found).argmax())
        x, y, width, height = (int(v) for v in stats[index, :4])
        if height > largest:
            return False
        if width > largest:  # Bengali and Hindi words are one piece of ink, however long they are.
            return bool(explained[index] < 0.5) and not _is_framed(line, columns if not vertical else rows)
        if explained[index] < 0.8:
            return True
        return height > 1.2 * width and _has_neighbours(stats, index, x, y, width, height)

    return [r for r in rows if not is_letter(r, False)], [c for c in columns if not is_letter(c, True)]


def _drop_headlines(
    horizontal: _Direction, rows: list[_Line], columns: list[_Line]
) -> tuple[list[_Line], list[_Line]]:
    """Remove the lines that join Bengali and Hindi letters, and the upright strokes of these letters."""
    framed = [column for column in columns if _is_framed(column, rows)]
    headlines = [row for row in rows if horizontal.is_headline(row, framed)]
    if not headlines:
        return rows, columns

    def is_stroke(column: _Line) -> bool:
        for line in headlines:
            top = float(line.at(float(column.at(column.start)))) + 0.5
            inside = line.start - line.width <= float(column.at(top)) <= line.end + line.width
            if inside and top - 9 * line.width <= column.start and column.end <= top + 18 * line.width:
                return True
        return False

    return [row for row in rows if row not in headlines], [c for c in columns if not is_stroke(c)]


def _is_framed(line: _Line, crossing: list[_Line]) -> bool:
    """Whether both ends of a line lie on other lines."""

    def is_joined(end: float) -> bool:
        across = float(line.at(end)) + 0.5
        return any(
            other.start - 3 <= across <= other.end + 3
            and abs(float(other.at(across)) + 0.5 - end) <= other.width / 2 + 3
            for other in crossing
        )

    return is_joined(line.start) and is_joined(line.end)


def _has_neighbours(stats: np.ndarray, index: int, x: int, y: int, width: int, height: int) -> bool:
    """Ink of about the same height directly to the left or right."""
    near = (stats[:, 0] < x + width + 0.6 * height) & (stats[:, 0] + stats[:, 2] > x - 0.6 * height)
    level = (np.abs(stats[:, 1] - y) < 0.35 * height) & (
        np.abs(stats[:, 1] + stats[:, 3] - y - height) < 0.35 * height
    )
    near[0] = near[index] = False
    return bool((near & level).any())
