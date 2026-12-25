"""Value types shared by the pixel analysis modules. Import them from ``image_analysis``."""

from dataclasses import dataclass
from typing import Literal

import numpy as np

Box = tuple[float, float, float, float]
"""x0, y0, x1, y1 in pixels of the analysed image."""

WHITE = "#ffffff"
BLACK = "#000000"


@dataclass(frozen=True)
class Rule:
    """A ruling line, given by its centre line."""

    x1: float
    y1: float
    x2: float
    y2: float
    width: float
    color: str
    style: Literal["solid", "dashed", "dotted"] = "solid"


@dataclass(frozen=True)
class Fill:
    """A uniformly coloured rectangle."""

    box: Box
    color: str


@dataclass(frozen=True)
class Reading:
    """One printed line as the model returned it. ``angle`` is clockwise degrees."""

    box: Box
    text: str
    angle: float = 0.0
    font: str | None = None
    """CSS generic family, when it is known."""
    bold: bool = False
    """Whether the letters look bold."""


@dataclass(frozen=True)
class Placement:
    """Where a reading really is and what it looks like."""

    box: Box
    """Tight box around the ink; before rotation, like the layout contract, when angle != 0."""
    baseline: float
    font_size: float
    color: str
    background: str | None
    found: bool
    """False when there is no ink for this text; ``box`` is then the calibrated model box."""
    size_error: float = 0.1
    """How far ``font_size`` may be off, as a share of it."""
    anchor: float = 0.0
    """The part of the text that was found exactly lies this many font sizes above the baseline."""


def to_hex(color: np.ndarray) -> str:
    """Lower-case ``#rrggbb`` of an RGB triple."""
    red, green, blue = (int(v) for v in np.clip(np.rint(color), 0, 255))
    return f"#{red:02x}{green:02x}{blue:02x}"


def from_hex(color: str) -> np.ndarray:
    return np.array([int(color[i : i + 2], 16) for i in (1, 3, 5)], np.float32)


def ink_hex(color: np.ndarray, surface: np.ndarray | None = None, *, black: float) -> str:
    """Colour of ink; unsaturated ink below ``black``, or nearly white ink, is plain black or white."""
    darkest, brightest = float(np.min(color)), float(np.max(color))
    if surface is not None and darkest > 210 and darkest > float(np.min(surface)) + 40:
        return WHITE
    if brightest < black and brightest - darkest < 30:
        return BLACK
    return to_hex(color)
