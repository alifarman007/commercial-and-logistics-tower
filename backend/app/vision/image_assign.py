"""Decide which ink every line of text read by the model belongs to.

The model knows what is written but only roughly where. All readings are therefore placed together:
every reading proposes several runs of letters, each with a cost for being too far away, too long,
too short or cut inside a word. Letters wanted by two readings become more expensive until the
readings agree, so a box that is off by a whole line is pushed to the line that is left over.
"""

from collections import deque
from collections.abc import Sequence
from dataclasses import dataclass

import numpy as np

from app.export.fonts import side_room, text_width
from app.vision.image_text import TextMap
from app.vision.image_types import Reading

CAPITAL = 0.716
"""Height of a capital letter as a share of the font size (Arial, Helvetica)."""

_MOST_BIDS = 20000
_PLAIN_MARKS = frozenset("☐☑☒□■✓✔✗✘•·-–—_.")
_SMALLEST_RAISE = 0.03
_REJECT = 13.0
"""Cost above which a reading rather has no place at all."""


@dataclass
class Spread:
    """Standard deviation of the model's boxes in pixels, and how wide this page's fonts run."""

    x: float
    y: float
    width_ratio: float = 1.0


@dataclass
class _Candidates:
    reading: np.ndarray
    first: np.ndarray
    last: np.ndarray
    cost: np.ndarray


def ink_width(text: str, font: str, bold: bool = False) -> float:
    """Width from the first to the last ink of a text in font sizes."""
    text = text.strip()
    return max(0.08, text_width(text, 1.0, category=font, bold=bold) - sum(side_room(text, font)))


def expected_widths(readings: Sequence[Reading]) -> np.ndarray:
    """Width of the ink of every reading in font sizes."""
    return np.array(
        [ink_width(reading.text, reading.font or "sans-serif", reading.bold) for reading in readings]
    )


def assign(
    ink: TextMap,
    boxes: np.ndarray,
    readings: Sequence[Reading],
    spread: Spread,
    blocked: np.ndarray | None = None,
) -> list[tuple[int, int] | None]:
    """First and last atom for every reading, or None when no ink fits."""
    result: list[tuple[int, int] | None] = [None] * len(readings)
    if not len(ink.line) or not readings:
        return result
    taken = np.zeros(len(ink.line)) if blocked is None else blocked.astype(float)
    options = _candidates(ink, boxes, readings, spread)
    if not len(options.cost):
        return result
    chosen = _negotiate(options, len(readings), taken)
    for reading, option in enumerate(chosen):
        if option >= 0:
            result[reading] = (int(options.first[option]), int(options.last[option]))
    return result


def _huber(z: np.ndarray, limit: float) -> np.ndarray:
    """Squared error that grows linearly for outliers."""
    z = np.abs(z)
    return np.where(z <= limit, 0.5 * z * z, limit * z - 0.5 * limit * limit)


def _candidates(ink: TextMap, boxes: np.ndarray, readings: Sequence[Reading], spread: Spread) -> _Candidates:
    line_middle = ink.baseline - ink.height / 2
    own_middle = (ink.box[:, 1] + ink.box[:, 3]) / 2
    gap_before = ink.gaps()
    gap_after = np.append(gap_before[1:], np.inf)
    cut_before = 3.2 * np.exp(-np.maximum(gap_before, 0) / (0.3 * ink.height))
    cut_after = 3.2 * np.exp(-np.maximum(gap_after, 0) / (0.3 * ink.height))
    wide_gap = np.where(np.isfinite(gap_before), np.maximum(gap_before / ink.height - 1.6, 0), 0)
    wide_gaps = np.cumsum(np.minimum(0.45 * wide_gap, 2.5))
    widths = expected_widths(readings)
    texts = [reading.text.strip() for reading in readings]
    letters = [len(text) for text in texts]
    latin = np.array([sum(ord(c) < 0x250 for c in t) >= 0.7 * max(1, len(t)) for t in texts])
    parts: list[tuple[np.ndarray, ...]] = []
    for index, (x0, y0, x1, y1) in enumerate(boxes):
        side = (spread.x**2 + (0.07 * (x1 - x0)) ** 2) ** 0.5
        center = (y0 + y1) / 2
        # A tick, dash or box looks like nothing in particular, so it must be where it was seen.
        plain = set(texts[index]) <= _PLAIN_MARKS
        reach, middle = (0.35, own_middle) if plain else (1.0, line_middle)
        near = np.abs(middle - center) <= 3.4 * reach * spread.y + 0.4 * ink.height
        near &= (ink.box[:, 2] >= x0 - 3.5 * reach * side) & (ink.box[:, 0] <= x1 + 3.5 * reach * side)
        atoms = np.flatnonzero(near)
        if not len(atoms):
            continue
        for line in np.split(atoms, np.flatnonzero(np.diff(ink.line[atoms])) + 1):
            starts = _best(line, np.abs(ink.box[line, 0] - x0) / side + cut_before[line])
            ends = _best(line, np.abs(ink.box[line, 2] - x1) / side + cut_after[line])
            first, last = (grid.ravel() for grid in np.meshgrid(starts, ends))
            valid = last >= first
            first, last = first[valid], last[valid]
            if not len(first):
                continue
            left, right = ink.box[first, 0], ink.box[last, 2]
            size = ink.height[first] / CAPITAL
            wanted = widths[index] * size * spread.width_ratio
            tolerance = 0.13 if latin[index] else 0.3
            stretch = np.log((right - left + 0.1 * size) / (wanted + 0.1 * size)) / (
                tolerance + 0.12 / widths[index]
            )
            cost = _huber((middle[first] - center) / spread.y, 2.5)
            cost += 0.7 * (_huber((left - x0) / side, 2.5) + _huber((right - x1) / side, 2.5))
            typewriter = np.log((right - left + 0.1 * size) / ((0.6 * letters[index] + 0.1) * size)) / 0.08
            cost += np.minimum(_huber(stretch, 2.5), 0.3 + _huber(typewriter, 2.5))
            if not plain:
                cost += _huber(np.log(max(y1 - y0, 1.0) / (1.25 * ink.height[first])) / 0.4, 2.0)
            cut = 2.0 if letters[index] <= 2 else 1.0
            cost += cut * (cut_before[first] + cut_after[last]) + wide_gaps[last] - wide_gaps[first]
            keep = np.argsort(cost)[:14]
            keep = keep[cost[keep] < _REJECT + 6]
            parts.append((np.full(len(keep), index), first[keep], last[keep], cost[keep]))
    if not parts:
        empty = np.zeros(0, int)
        return _Candidates(empty, empty, empty, np.zeros(0))
    return _Candidates(*(np.concatenate(column) for column in zip(*parts, strict=True)))


def _best(atoms: np.ndarray, cost: np.ndarray) -> np.ndarray:
    return atoms[np.argsort(cost, kind="stable")[:7]]


def _negotiate(options: _Candidates, readings: int, taken: np.ndarray) -> np.ndarray:
    """Auction: readings outbid each other for letters until everybody is served or gives up.

    A reading pays for its best run as much more as it would lose with its best other place. A whole
    column of readings that sits one line too low therefore moves up together.
    """
    begin = np.searchsorted(options.reading, np.arange(readings), side="left")
    end = np.searchsorted(options.reading, np.arange(readings), side="right")
    price = np.where(taken > 0, 1e3, 0.0)
    holder = np.full(len(taken), -1)
    plan = np.full(readings, -1)
    queue = deque(range(readings))
    for _ in range(_MOST_BIDS):
        if not queue:
            break
        reading = queue.popleft()
        own = slice(begin[reading], end[reading])
        if own.start == own.stop:
            continue
        first, last = options.first[own], options.last[own]
        total = np.concatenate([[0.0], np.cumsum(price)])
        cost = options.cost[own] + total[last + 1] - total[first]
        best = int(np.argmin(cost))
        if cost[best] >= _REJECT:
            continue
        run = slice(first[best], last[best] + 1)
        elsewhere = cost[(first > last[best]) | (last < first[best])]
        second = min(_REJECT, float(elsewhere.min())) if len(elsewhere) else _REJECT
        price[run] += (second - cost[best] + _SMALLEST_RAISE) / (run.stop - run.start)
        for loser in np.unique(holder[run]):
            if loser >= 0:
                holder[holder == loser] = -1
                plan[loser] = -1
                queue.append(int(loser))
        holder[run] = reading
        plan[reading] = own.start + best
    return _polish(options, plan, begin, end, holder, taken)


def _polish(
    options: _Candidates,
    plan: np.ndarray,
    begin: np.ndarray,
    end: np.ndarray,
    holder: np.ndarray,
    taken: np.ndarray,
) -> np.ndarray:
    """Let every reading move to a better run if all of its letters are free."""
    for _ in range(3):
        changed = False
        for reading in range(len(plan)):
            own = slice(begin[reading], end[reading])
            busy = np.concatenate([[0], np.cumsum((taken > 0) | ((holder >= 0) & (holder != reading)))])
            free = busy[options.last[own] + 1] == busy[options.first[own]]
            cost = np.where(free, options.cost[own], np.inf)
            if not len(cost) or cost.min() >= _REJECT:
                continue
            best = own.start + int(np.argmin(cost))
            if best != plan[reading]:
                holder[holder == reading] = -1
                holder[options.first[best] : options.last[best] + 1] = reading
                plan[reading] = best
                changed = True
        if not changed:
            break
    return plan
