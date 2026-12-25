"""Building blocks for tests about scanned pages: lines, pictures, and a page analysis without pixels."""

from typing import Any

import numpy as np

from app.vision.image_analysis import Placement
from app.vision.prompts import PageAnswer, ReadLine, ReadPicture
from app.vision.scan import Scan, ScanLine, ScanPicture
from tests.fake_azure import page_answer, read_line


class PlainAnalysis:
    """Every reading is found exactly where the model saw it, except the texts in ``lost``."""

    paper, text_height = "#ffffff", 20.0

    def __init__(self, lost=()) -> None:
        self.lost = set(lost)
        self.rules, self.fills = [], []
        self.asked_uncovered = None

    def place(self, readings, drawings=()):
        return [placement(unturned(r.box, r.angle), found=r.text not in self.lost) for r in readings]

    def uncovered(self, covered, watermarks=()):
        self.asked_uncovered = (list(covered), list(watermarks))
        return []

    def cut_out(self, box, erase=(), transparent=False):
        self.erased = list(erase)
        x0, y0, x1, y1 = map(round, box)
        return np.zeros((y1 - y0, x1 - x0, 4), np.uint8)


def unturned(box, angle):
    """The box before rotation, for text turned by a quarter; the model sees the turned one."""
    if angle % 180 != 90:
        return box
    x, y = (box[0] + box[2]) / 2, (box[1] + box[3]) / 2
    half_width, half_height = (box[3] - box[1]) / 2, (box[2] - box[0]) / 2
    return (x - half_width, y - half_height, x + half_width, y + half_height)


def placement(box, found=True) -> Placement:
    return Placement(
        box=tuple(map(float, box)),
        baseline=0.8 * (box[3] - box[1]),
        font_size=float(box[3] - box[1]),
        color="#000000",
        background=None,
        found=found,
    )


def entry(number, box, text, **changes) -> ReadLine:
    return ReadLine(**read_line(number, box, text, **changes))


def line(number, box, text, *, found=True, **changes) -> ScanLine:
    made = ScanLine.from_read(entry(number, box, text, **changes), tuple(map(float, box)))
    made.placement = placement(box, found)
    return made


def picture(box, kind="logo", text="", description="") -> dict[str, Any]:
    return ReadPicture(box=list(box), kind=kind, text=text, description=description).model_dump()


def same_box(box):
    return tuple(map(float, box))


def scan_of(*entries: ReadLine, lost=(), rgb=None, **answer) -> Scan:
    """A page after its first reading."""
    page = np.full((1000, 800, 3), 255, np.uint8) if rgb is None else rgb
    scan = Scan(rgb=page, analysis=PlainAnalysis(lost))
    scan.take(PageAnswer(**page_answer(lines=[e.model_dump() for e in entries], **answer)), same_box)
    return scan


def texts(scan: Scan) -> list[str]:
    return [one.text for one in scan.lines]


__all__ = [
    "PlainAnalysis", "ScanPicture", "entry", "line", "picture", "placement", "same_box", "scan_of", "texts",
]  # fmt: skip
