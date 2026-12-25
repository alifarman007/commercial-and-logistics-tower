"""Pictures for the AI model: loading, scaling and encoding them, and finding the way back to the page."""

from collections.abc import Sequence
from dataclasses import dataclass
from math import ceil, sqrt
from pathlib import Path

import cv2
import numpy as np
from PIL import Image

from app.core.errors import VisionError
from app.vision.boxes import area
from app.vision.client import Picture
from app.vision.image_analysis import Box, PageAnalysis, Placement, Reading, estimate_skew, rotate
from app.vision.scan import ScanLine

MAX_PATCHES = 10_000  # of 32 x 32 pixels: an A4 page at 300 dpi needs 8,580
MAX_SIDE = 8_000
MAX_BYTES = 15_000_000  # the service refuses pictures above 20 MB
READABLE_LETTER_HEIGHT = 26  # pixels; smaller print is enlarged before it is sent


@dataclass(frozen=True)
class Sent:
    """A picture as the model sees it, and how to get back to pixels of the page picture."""

    picture: Picture
    width: int
    height: int
    scale: float

    def to_page(self, box: Sequence[float]) -> Box:
        x0, y0, x1, y1 = (value / self.scale for value in box)
        return (min(x0, x1), min(y0, y1), max(x0, x1), max(y0, y1))


def prepare(rgb: np.ndarray, letter_height: float | None, longest_side: int = MAX_SIDE) -> Sent:
    """Choose the size at which the model reads best within its limits, and encode the picture."""
    height, width = rgb.shape[:2]
    scale = min(_enlargement(letter_height), _largest_scale(width, height), longest_side / max(width, height))
    picture = _resize(rgb, scale)
    sent_height, sent_width = picture.shape[:2]
    return Sent(encode(picture), sent_width, sent_height, sent_width / width)


def load(path: Path) -> np.ndarray:
    try:
        with Image.open(path) as image:
            if image.mode in ("RGBA", "LA", "P"):
                rgba = image.convert("RGBA")
                image = Image.new("RGB", rgba.size, "white")
                image.paste(rgba, mask=rgba.getchannel("A"))
            return np.asarray(image.convert("RGB"))
    except (OSError, ValueError, SyntaxError) as error:
        raise VisionError("picture_error", "The picture of this page could not be opened.") from error


def straighten(rgb: np.ndarray) -> np.ndarray:
    """Turn a page that was scanned at a slight angle. Returns the same array when it is straight."""
    skew = estimate_skew(rgb)
    if not skew:
        return rgb
    edges = np.concatenate([rgb[:8, :8], rgb[:8, -8:], rgb[-8:, :8], rgb[-8:, -8:]]).reshape(-1, 3)
    red, green, blue = np.median(edges, axis=0).astype(int)
    return rotate(rgb, skew, f"#{red:02x}{green:02x}{blue:02x}")


def encode(rgb: np.ndarray) -> Picture:
    bgr = cv2.cvtColor(rgb, cv2.COLOR_RGB2BGR)
    # Quality 95 without colour subsampling is visually lossless and a fraction of a PNG's size.
    for quality in (95, 88, 75):
        options = [
            cv2.IMWRITE_JPEG_QUALITY, quality,
            cv2.IMWRITE_JPEG_SAMPLING_FACTOR, cv2.IMWRITE_JPEG_SAMPLING_FACTOR_444,
        ]  # fmt: skip
        done, data = cv2.imencode(".jpg", bgr, options)
        if not done:
            raise VisionError("picture_error", "The page picture could not be prepared for the AI model.")
        if len(data) <= MAX_BYTES:
            break
    return Picture(data.tobytes(), "image/jpeg")


@dataclass(frozen=True)
class _Tile:
    """A part of the page inside the stack."""

    top: int
    left_on_page: int
    top_on_page: int
    scale_x: float
    scale_y: float


class Strips:
    """Parts of a page, enlarged and stacked into one picture so they need only one question."""

    _GAP = 40

    def __init__(self, rgb: np.ndarray, regions: Sequence[Box], letter_height: float | None) -> None:
        scale = min(
            _enlargement(letter_height, target=READABLE_LETTER_HEIGHT * 1.4),
            *(_largest_scale(b[2] - b[0], b[3] - b[1]) for b in regions),
        )
        height, width = rgb.shape[:2]
        chosen: list[tuple[tuple[int, int, int, int], np.ndarray]] = []
        self.regions: list[Box] = []
        """The parts that are in the picture."""
        self.left_out = 0
        """Parts for which there was no room."""
        total_width, total_height = 64, 0
        for region in sorted(regions, key=area, reverse=True):
            x0, y0 = max(0, int(region[0])), max(0, int(region[1]))
            x1, y1 = min(width, ceil(region[2])), min(height, ceil(region[3]))
            if x1 - x0 < 2 or y1 - y0 < 2:
                continue
            picture = _resize(rgb[y0:y1, x0:x1], scale)
            new_width = max(total_width, picture.shape[1])
            new_height = total_height + picture.shape[0] + self._GAP
            patches = ceil(new_width / 32) * ceil(new_height / 32)
            if chosen and (patches > MAX_PATCHES or new_height > MAX_SIDE):
                self.left_out += 1
                continue
            self.regions.append(region)
            chosen.append(((x0, y0, x1, y1), picture))
            total_width, total_height = new_width, new_height

        # Stacked in reading order, so the cells of one table row follow each other.
        row = 1.5 * (letter_height or READABLE_LETTER_HEIGHT)
        chosen.sort(key=lambda part: (round((part[0][1] + part[0][3]) / 2 / row), part[0][0]))
        self._tiles: list[_Tile] = []
        self._canvas = np.full((max(total_height, 64), total_width, 3), 255, np.uint8)
        top = 0
        for (x0, y0, x1, y1), picture in chosen:
            tall, wide = picture.shape[:2]
            self._canvas[top : top + tall, :wide] = picture
            # The size in whole pixels differs a little from the scale that was asked for.
            self._tiles.append(_Tile(top, x0, y0, wide / (x1 - x0), tall / (y1 - y0)))
            top += tall + self._GAP
        self.sent = prepare(self._canvas, None)

    def place(self, lines: Sequence[ScanLine]) -> list[ScanLine]:
        """Find the ink of these lines in the strips. Returns the ones with ink, placed on the page."""
        if not lines:
            return []
        analysis = PageAnalysis(self._canvas)
        placements = analysis.place([Reading(line.model_box, line.text, line.angle) for line in lines])
        placed = []
        for line, placement in zip(lines, placements, strict=True):
            middle = (placement.box[1] + placement.box[3]) / 2
            tile = next((tile for tile in reversed(self._tiles) if tile.top <= middle), None)
            if tile is None or not placement.found:
                continue
            x0, y0, x1, y1 = placement.box
            line.model_box = (
                tile.left_on_page + x0 / tile.scale_x,
                tile.top_on_page + (y0 - tile.top) / tile.scale_y,
                tile.left_on_page + x1 / tile.scale_x,
                tile.top_on_page + (y1 - tile.top) / tile.scale_y,
            )
            line.placement = Placement(
                box=line.model_box,
                baseline=placement.baseline / tile.scale_y,
                font_size=placement.font_size / tile.scale_y,
                color=placement.color,
                background=placement.background,
                found=True,
            )
            placed.append(line)
        return placed


def _enlargement(letter_height: float | None, target: float = READABLE_LETTER_HEIGHT) -> float:
    return min(3.0, max(1.0, target / letter_height)) if letter_height else 1.0


def _largest_scale(width: float, height: float) -> float:
    """The scale at which a picture just fits the model's limits.

    The service cuts pictures into 32-pixel patches. Staying inside the limit means it never resizes
    them, so the coordinates it returns belong to the picture we know.
    """
    size = max(width * height, 1)
    return min(MAX_SIDE / max(width, height, 1), sqrt(MAX_PATCHES * 0.97 * 32 * 32 / size))


def _resize(rgb: np.ndarray, scale: float) -> np.ndarray:
    if abs(scale - 1) < 0.02:
        return rgb
    height, width = rgb.shape[:2]
    size = (max(1, round(width * scale)), max(1, round(height * scale)))
    return cv2.resize(rgb, size, interpolation=cv2.INTER_CUBIC if scale > 1 else cv2.INTER_AREA)
