"""What is known about one picture while it is being read, and how every later look changes it.

The first reading is never thrown away: later looks add lines, correct them, or remove them when the
ink agrees. Numbers are the most important content of business documents, so two texts only count as
the same when all their characters are equal. Boxes are pixels of the picture.
"""

import re
import unicodedata
from collections.abc import Callable, Sequence
from dataclasses import dataclass, field, replace
from difflib import SequenceMatcher
from statistics import median

import cv2
import numpy as np

from app.vision.boxes import area, corners, covered, covered_shape, grown, tiles, upright
from app.vision.image_analysis import Box, PageAnalysis, Placement, Reading
from app.vision.prompts import PageAnswer, ReadField, ReadLine, ReadPicture, ReadTable, table_cells

ToPage = Callable[[Sequence[float]], Box]
"""Turns a box in the picture the model saw into a box on the page."""

OVER_TEXT = frozenset({"signature", "stamp"})
"""Pictures that are ink on top of the page. Text can be printed below them."""
_VAGUE = frozenset({"picture", "photo", "diagram", "other"})
_FONT_CATEGORY = {"sans": "sans-serif", "serif": "serif", "mono": "monospace", "hand": "cursive"}

_CELL = re.compile(r"^(\d{1,2})\.(\d{1,4})\.(\d{1,3})$")

# Confidence is a review hint: below 0.7 a person should look at it.
_SURE, _GUESS, _NO_INK = 0.98, 0.5, 0.3


@dataclass(eq=False)
class ScanLine:
    """One line of text: the model's reading and its measured place."""

    id: int
    text: str
    model_box: Box
    role: str
    bold: bool
    italic: bool
    font: str
    angle: float
    block: int
    cell: tuple[int, int, int] | None
    """Table, row and column, counted from 1."""
    unsure: bool
    placement: Placement | None = None

    @classmethod
    def from_read(cls, read: ReadLine, box: Box) -> "ScanLine":
        angle = read.angle % 360
        cell = _CELL.match(read.cell.strip())
        return cls(
            id=read.id,
            text=read.text.strip(),
            model_box=box,
            role=read.role,
            bold="bold" in read.style,
            italic="italic" in read.style,
            font=read.font,
            angle=0.0 if min(angle, 360 - angle) < 2 else angle,
            block=read.block,
            cell=tuple(map(int, cell.groups())) if cell else None,
            unsure=read.unsure,
        )

    @property
    def found(self) -> bool:
        return self.placement is not None and self.placement.found

    @property
    def font_category(self) -> str:
        return _FONT_CATEGORY[self.font]

    @property
    def shape(self) -> np.ndarray:
        """The four corners of the area the text covers on the page."""
        if self.placement is None:
            return corners(self.model_box, 0)
        return corners(self.placement.box, self.angle)

    @property
    def box(self) -> Box:
        """The upright box around that area."""
        return upright(self.shape)

    @property
    def areas(self) -> list[Box]:
        """Upright boxes that cover the text closely, also when it is slanted."""
        if self.placement is None or not self.angle % 90:
            return [self.box]
        return tiles(self.placement.box, self.angle)

    @property
    def letter_height(self) -> float:
        x0, y0, x1, y1 = self.placement.box if self.placement else self.model_box
        return y1 - y0 if self.placement or self.angle % 180 != 90 else x1 - x0

    @property
    def confidence(self) -> float:
        return _NO_INK if not self.found else _GUESS if self.unsure else _SURE


@dataclass(eq=False)
class ScanPicture:
    read: ReadPicture
    box: Box

    def says(self, text: str) -> bool:
        """Whether the words inside the picture include this text."""
        wanted = squeeze(text).casefold()
        words = self.read.text
        if len(wanted) >= 4 and wanted in squeeze(words).casefold():
            return True
        return wanted in {squeeze(part).casefold() for part in (*words.splitlines(), *words.split())}


def squeeze(text: str) -> str:
    """A text without what two readings of the same ink may differ in: spaces and a final mark."""
    return re.sub(r"\s+", "", unicodedata.normalize("NFC", text)).strip(".,:;")


def read_entry(entry: ReadLine, to_page: ToPage) -> list[ScanLine]:
    """The printed lines of one entry. Normally one, but the model may return several lines as one.

    An entry without a usable box gives nothing. Its ink then stays unexplained and is read again.
    """
    rows = [row.strip() for row in entry.text.splitlines() if row.strip()]
    if not rows or len(entry.box) != 4:
        return []
    line = ScanLine.from_read(entry, to_page(entry.box))
    x0, y0, x1, y1 = line.model_box
    width, height = (x1 - x0) / len(rows), (y1 - y0) / len(rows)
    lines = []
    for number, row in enumerate(rows):
        following = len(rows) - 1 - number
        box = (
            (x0, y0 + number * height, x1, y0 + (number + 1) * height),
            (x0 + following * width, y0, x0 + (following + 1) * width, y1),  # reads downwards
            (x0, y0 + following * height, x1, y0 + (following + 1) * height),  # upside down
            (x0 + number * width, y0, x0 + (number + 1) * width, y1),  # reads upwards
        )[round(line.angle / 90) % 4]
        lines.append(replace(line, text=row, model_box=box))
    return lines


@dataclass
class Scan:
    """Everything known about one picture."""

    rgb: np.ndarray
    analysis: PageAnalysis
    turned: int = 0
    """Degrees by which the picture was turned clockwise to make it upright."""
    language: str | None = None
    document_type: str | None = None
    lines: list[ScanLine] = field(default_factory=list)
    """In reading order."""
    pictures: list[ScanPicture] = field(default_factory=list)
    fields: list[ReadField] = field(default_factory=list)
    """They name lines by id. An id is never used for a second line."""
    warnings: list[str] = field(default_factory=list)
    changed: bool = False
    """Lines came or went since the model assigned fields and tables."""
    _last_id: int = 0
    _drawings: list[Box] = field(default_factory=list)
    """Where the model saw signatures and stamps; their ink may touch the text."""

    # --- the first reading ----------------------------------------------------------------------

    def take(self, answer: PageAnswer, to_page: ToPage) -> None:
        """Start from the first reading: number the lines, find their ink, and outline the pictures."""
        self.language = answer.language.strip() or None
        self.document_type = answer.document_type.strip() or None
        self._last_id = max([0, *(entry.id for entry in answer.lines)])
        numbers: dict[int, list[int]] = {}
        for entry in answer.lines:
            lines = read_entry(entry, to_page)
            for position, line in enumerate(lines):
                # Fields name lines by id, so the first entry keeps an id that was used twice.
                if position or entry.id <= 0 or entry.id in numbers:
                    line.id = self._new_id()
            if lines and entry.id > 0:
                numbers.setdefault(entry.id, [line.id for line in lines])
            self.lines += lines
        self.fields = [
            ReadField(
                key=read.key,
                label_ids=[number for said in read.label_ids for number in numbers.get(said, ())],
                value_ids=[number for said in read.value_ids for number in numbers.get(said, ())],
            )
            for read in answer.fields
        ]
        self._drawings = [
            to_page(read.box) for read in answer.pictures if read.kind in OVER_TEXT and len(read.box) == 4
        ]
        self._measure(self.lines)
        for read in answer.pictures:
            if len(read.box) == 4:
                self._take_picture(ScanPicture(read, to_page(read.box)))
        in_fields = {number for read in self.fields for number in (*read.label_ids, *read.value_ids)}
        self.lines = [
            line
            for line in self.lines
            if line.id in in_fields
            or not any(covered(line.box, p.box) > 0.6 and p.says(line.text) for p in self.pictures)
        ]

    def _take_picture(self, picture: ScanPicture) -> None:
        if self._is_page_itself(picture):
            return
        outside = [box for line in self.lines if covered(line.box, picture.box) < 0.8 for box in line.areas]
        picture.box = _outline(self.rgb, self.analysis.paper, picture.box, outside)
        self.pictures.append(picture)

    def _is_page_itself(self, picture: ScanPicture) -> bool:
        """The model listed the page as a picture: text lies on it, and only paper between the text."""
        height, width = self.rgb.shape[:2]
        if picture.read.kind not in _VAGUE or area(picture.box) < 0.85 * width * height:
            return False
        on_it = [line for line in self.lines if covered(line.box, picture.box) > 0.8]
        if not on_it:
            return False
        step = max(1, min(height, width) // 600)
        plain = _difference(self.rgb[::step, ::step], self.analysis.paper) < 64
        beside = np.ones(plain.shape, bool)
        for x0, y0, x1, y1 in (box for line in on_it for box in line.areas):
            rows = slice(max(0, int(y0 / step)), max(0, int(y1 / step) + 1))
            beside[rows, max(0, int(x0 / step)) : max(0, int(x1 / step) + 1)] = False
        return bool(beside.any()) and float(plain[beside].mean()) > 0.85

    # --- later looks ----------------------------------------------------------------------------

    def unexplained(self) -> list[Box]:
        """Parts of the page with text that nothing read so far explains."""
        watermarks = self.watermarks()
        boxes = [picture.box for picture in self.pictures]
        for line in self.lines:
            if line.found and line not in watermarks:
                boxes += line.areas
        return self.analysis.uncovered(boxes, [(line.placement.box, line.angle) for line in watermarks])

    def add(self, lines: Sequence[ScanLine]) -> int:
        """Take over lines that a later look found on the ink. Returns how many were useful."""
        useful = 0
        watermarks = self.watermarks()
        for line in lines:
            if self._is_explained(line, watermarks) or self._joins_picture(line):
                continue
            useful += 1
            if known := self._lost_twin(line):
                # It keeps its id and its cell, so fields and tables stay right.
                self._replace(known, line)
            elif parts := self._parts_of(line):
                self._replace(parts[0], line)
                for part in parts[1:]:
                    self._remove(part)
            else:
                self._insert(line)
        return useful

    def apply_check(self, entries: Sequence[ReadLine], to_page: ToPage) -> None:
        """Apply what the comparison of the finished text with the page brought."""
        by_id = {line.id: line for line in self.lines}
        said: dict[int, list[ReadLine]] = {}
        new: list[ReadLine] = []
        for entry in entries:
            if entry.id in by_id:
                said.setdefault(entry.id, []).append(entry)
            else:
                new.append(entry)
        resized: list[ScanLine] = []
        for number, answers in said.items():
            line = by_id[number]
            texts = [entry for entry in answers if entry.text.strip()]
            if not texts:
                self._reject(line)
                continue
            if _is_elsewhere(line, texts[0], to_page):
                new.append(texts[0])
            elif _correct(line, texts[0], to_page):
                resized.append(line)
            new += texts[1:]  # one entry held more than one piece of text
        late = [line for entry in new for line in read_entry(entry, to_page)]
        if not resized and not late:
            return
        self._measure([*resized, *late])
        self.add([line for line in late if line.found])
        for line in late:
            known = any(squeeze(other.text) == squeeze(line.text) for other in self.lines)
            if not line.found and not known and not any(p.says(line.text) for p in self.pictures):
                self._insert(line)

    def assign(self, fields: Sequence[ReadField], tables: Sequence[ReadTable]) -> bool:
        """Take over fields and tables that were found again with all lines known.

        Returns False when the new tables are less complete than the old ones, which then stay.
        """
        if fields or not self.fields:
            self.fields = list(fields)
        cells = table_cells(tables, {line.id for line in self.lines})
        before = [line for line in self.lines if line.cell]
        if sum(line.id in cells for line in before) < 0.9 * len(before):
            return False
        for line in self.lines:
            line.cell = cells.get(line.id)
        return True

    # --- details --------------------------------------------------------------------------------

    def _new_id(self) -> int:
        self._last_id += 1
        return self._last_id

    def _measure(self, lines: Sequence[ScanLine]) -> None:
        """Find the ink of these lines. The others help to find the scale of the model's boxes."""
        chosen = set(lines)
        others = [line for line in self.lines if line not in chosen]
        readings = [
            Reading(line.model_box, line.text, line.angle, line.font_category, line.bold)
            for line in (*others, *lines)
        ]
        placements = self.analysis.place(readings, self._drawings)
        for line, placement in zip(lines, placements[len(others) :], strict=True):
            if placement.found or line.placement is None:
                line.placement = placement

    def _insert(self, line: ScanLine) -> None:
        line.id = self._new_id()
        line.block, line.cell = 0, None
        self.lines.insert(self._reading_position(line), line)
        self.changed = True

    def _remove(self, line: ScanLine) -> None:
        self.lines.remove(line)
        self.changed = True

    @staticmethod
    def _replace(known: ScanLine, line: ScanLine) -> None:
        known.text, known.unsure, known.angle = line.text, line.unsure, line.angle
        known.model_box, known.placement = line.model_box, line.placement

    def _reject(self, line: ScanLine) -> None:
        """The check says this line is not on the page. Believe it only if the ink agrees."""
        if not line.found or self._is_explained(line, self.watermarks()):
            self._remove(line)
        else:
            line.unsure = True

    def _is_explained(self, line: ScanLine, watermarks: set[ScanLine]) -> bool:
        """Whether the ink under this line belongs to other lines. A watermark below it does not count."""
        shape, text = line.shape, squeeze(line.text)
        shared = 0.0
        for known in self.lines:
            if known is line or not known.found:
                continue
            turn = abs(known.angle - line.angle) % 360
            crossing = min(turn, 360 - turn) > 15
            much_larger = len(text) >= 4 and known.letter_height > 2.5 * line.letter_height
            if squeeze(known.text) == text or not (crossing or much_larger or known in watermarks):
                shared += covered_shape(shape, known.shape)
        return shared > 0.5

    def watermarks(self) -> set[ScanLine]:
        """Text so large that lines of normal text run across it."""
        found = [line for line in self.lines if line.found]
        if not found:
            return set()
        large = 2.5 * median(line.letter_height for line in found)
        return {
            line
            for line in found
            if line.letter_height > large
            and any(
                other.letter_height < 0.4 * line.letter_height
                and covered_shape(other.shape, line.shape) > 0.3
                for other in found
            )
        }

    def _joins_picture(self, line: ScanLine) -> bool:
        """Words of a logo or photo are kept with the picture, so they are not drawn a second time."""
        for picture in self.pictures:
            if covered(line.box, picture.box) < 0.6:
                continue
            if picture.says(line.text):
                return True
            if picture.read.kind not in OVER_TEXT:
                picture.read.text = f"{picture.read.text}\n{line.text}".strip()
                return True
        return False

    def _lost_twin(self, line: ScanLine) -> ScanLine | None:
        """The closest line with the same text whose ink was not found."""
        text = squeeze(line.text)
        twins = [known for known in self.lines if not known.found and squeeze(known.text) == text]
        return min(twins, key=lambda known: _distance(known.model_box, line.box), default=None)

    def _parts_of(self, line: ScanLine) -> list[ScanLine]:
        """Lines that turn out to be only a part of this one."""
        text, shape = squeeze(line.text), line.shape
        return [
            known
            for known in self.lines
            if known.found and squeeze(known.text) in text and covered_shape(known.shape, shape) > 0.8
        ]

    def _reading_position(self, line: ScanLine) -> int:
        """Where a line belongs in reading order, which is also the order of copying."""
        x0, y0, x1, y1 = line.box
        height = max(y1 - y0, 1.0)
        best, position = float("inf"), len(self.lines)
        for index, known in enumerate(self.lines):
            if known.angle != line.angle:
                continue
            a, b, c, d = known.box
            if _on_one_row(known.box, line.box):
                after = (a + c) / 2 < (x0 + x1) / 2
                gap = max(0.0, x0 - c if after else a - x1) / (4 * height)
                cost, place = 0.1 * gap if known.cell else gap, index + after
            elif min(x1, c) > max(x0, a):
                after = d <= (y0 + y1) / 2  # below the known line
                gap = max(0.0, y0 - d if after else b - y1) / height
                cost, place = gap + (0 if abs(a - x0) < height else 1), index + after
                # The row of the known line is read to its end before the next one begins.
                beside = place if after else place - 1
                while 0 <= beside < len(self.lines) and _on_one_row(known.box, self.lines[beside].box):
                    beside += 1 if after else -1
                place = beside if after else beside + 1
            else:
                continue
            if cost < best:
                best, position = cost, place
        return position


def _on_one_row(one: Box, other: Box) -> bool:
    shared = min(one[3], other[3]) - max(one[1], other[1])
    return shared > 0.5 * min(one[3] - one[1], other[3] - other[1])


def _is_elsewhere(line: ScanLine, entry: ReadLine, to_page: ToPage) -> bool:
    """The model gave the id of one line to an unrelated text at another place."""
    if len(entry.box) != 4 or _likeness(line.text, entry.text) >= 0.5:
        return False
    return covered(to_page(entry.box), grown(line.box, line.letter_height)) == 0


def _correct(line: ScanLine, entry: ReadLine, to_page: ToPage) -> bool:
    """Take over a corrected text. Returns True when its ink has to be looked for again."""
    text = " ".join(row.strip() for row in entry.text.splitlines()).strip()
    if text == line.text:
        return False
    resized = abs(len(text) - len(line.text)) > max(2, 0.2 * len(line.text))
    # A correction normally changes a few characters. A different text means doubt.
    line.unsure = entry.unsure or _likeness(line.text, text) < 0.5
    line.text = text
    if resized and len(entry.box) == 4:
        line.model_box = to_page(entry.box)
        return True
    return False


def _likeness(one: str, other: str) -> float:
    return SequenceMatcher(None, one, other, autojunk=False).ratio()


def _distance(one: Box, other: Box) -> float:
    return abs(one[0] + one[2] - other[0] - other[2]) + abs(one[1] + one[3] - other[1] - other[3])


def _difference(rgb: np.ndarray, paper: str) -> np.ndarray:
    """How far every pixel is from the colour of the paper."""
    color = np.array([int(paper[i : i + 2], 16) for i in (1, 3, 5)], np.int16)
    return np.abs(rgb.astype(np.int16) - color).max(axis=2)


def _outline(rgb: np.ndarray, paper: str, box: Box, keep_out: Sequence[Box]) -> Box:
    """Move the approximate outline of a picture to its real edges, so nothing is cut off."""
    height, width = rgb.shape[:2]
    x0, y0, x1, y1 = box
    margin = max(12.0, 0.08 * max(x1 - x0, y1 - y0))
    left, top = max(0, int(x0 - margin)), max(0, int(y0 - margin))
    right, bottom = min(width, int(x1 + margin) + 1), min(height, int(y1 + margin) + 1)
    if right - left < 3 or bottom - top < 3:
        return box
    ink = (_difference(rgb[top:bottom, left:right], paper) > 48).astype(np.uint8)
    for a, b, c, d in keep_out:
        rows = slice(max(0, int(b) - top), max(0, int(d) + 1 - top))
        ink[rows, max(0, int(a) - left) : max(0, int(c) + 1 - left)] = 0
    # Join the letters of a logo or the strokes of a signature into one shape. The border keeps the
    # shape whole where the picture touches the edge of the page.
    half = max(1, int(0.025 * min(x1 - x0, y1 - y0)))
    ink = cv2.copyMakeBorder(ink, half, half, half, half, cv2.BORDER_CONSTANT, value=0)
    joined = cv2.dilate(ink, np.ones((2 * half + 1, 2 * half + 1), np.uint8))
    count, _, stats, _ = cv2.connectedComponentsWithStats(joined)
    shapes = [
        (left + x, top + y, left + x + w - 2 * half, top + y + h - 2 * half)
        for x, y, w, h, _ in stats[1:count].tolist()
    ]
    shapes = [shape for shape in shapes if covered(shape, box) > 0.5]
    if not shapes:
        return box
    fitted = tuple(
        float(edge(values))
        for edge, values in zip((min, min, max, max), zip(*shapes, strict=True), strict=True)
    )
    return fitted if area(fitted) > 0.25 * area(box) else box
