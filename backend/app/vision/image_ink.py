"""How strongly every pixel differs from the surface it is printed on."""

from collections.abc import Sequence

import cv2
import numpy as np

from app.vision.image_color import CleanPage, brightest_channel, darkest_channel, rule_thickness_limit
from app.vision.image_types import Box, Fill, from_hex

_EDGE = 3
_INKED = 40
"""Contrast of pixels that surely belong to ink."""


def stroke_kernel(shape: tuple[int, ...]) -> int:
    """Odd size, in pixels, that is wider than any pen stroke or ruling line."""
    return int(2 * rule_thickness_limit(shape)) | 1


def contrast_map(page: CleanPage, fills: Sequence[Fill], holes: Sequence[Box]) -> np.ndarray:
    """Ink strength 0..255 of dark ink on paper and of any ink on coloured areas.

    The darkest colour channel is used, so pale yellow or red ink counts as fully as black ink.
    """
    darkest = darkest_channel(page.rgb)
    if from_hex(page.paper).max() < 100:
        darkest = 255 - brightest_channel(page.rgb)
    kernel = np.ones((stroke_kernel(page.rgb.shape),) * 2, np.uint8)
    # Light text on a dark area would make its surroundings look light, so paint it over first.
    surface = darkest.copy()
    for fill in fills:
        if from_hex(fill.color).min() < 160:
            x0, y0, x1, y1 = (int(v) for v in fill.box)
            surface[y0 + 1 : y1 - 1, x0 + 1 : x1 - 1] = int(from_hex(fill.color).min())
    if page.noise > 0.5:
        # Closing picks the brightest pixels, which would lift the background by the noise.
        surface = cv2.medianBlur(surface, 5)
    contrast = cv2.subtract(cv2.morphologyEx(surface, cv2.MORPH_CLOSE, kernel), darkest)
    _light_on_dark(darkest, contrast, fills, kernel)
    for fill in fills:
        _ink_on_fill(page.rgb, contrast, fill, from_hex(page.paper), page.noise)
    for x0, y0, x1, y1 in holes:
        contrast[max(0, int(y0) - 4) : int(y1) + 4, max(0, int(x0) - 4) : int(x1) + 4] = 0
    return contrast


def blur_radius(contrast: np.ndarray) -> float:
    """Gaussian blur of the picture in pixels, from the steepest edges of its ink."""
    step = max(1, max(contrast.shape) // 800)
    across, down = _edge_blur(contrast[::step]), _edge_blur(contrast[:, ::step].T)
    # A page of nothing but horizontal lines has no edges from left to right.
    return across if across < 2 * down else down


def _edge_blur(rows: np.ndarray) -> float:
    inked = rows[rows >= _INKED]
    if rows.shape[1] < 3 or len(inked) < 20:
        return 0.5
    strong = float(np.percentile(inked, 94))
    steps = cv2.absdiff(rows[:, 1:], rows[:, :-1])[rows[:, 1:] > 0.5 * strong]
    if not len(steps):
        return 0.5
    apparent = 0.4 * strong / max(1.0, float(np.percentile(steps, 95)))
    # Even a perfectly sharp picture spreads an edge over one pixel. Fitted to pictures of known blur.
    return float(np.clip(max(0.0, 1.25 * apparent**2 - 0.42) ** 0.5, 0.25, 3.0))


def _light_on_dark(
    darkest: np.ndarray, contrast: np.ndarray, fills: Sequence[Fill], kernel: np.ndarray
) -> None:
    """Light ink on dark areas that are no plain rectangle, such as gradients and round buttons."""
    if min(darkest.shape) < 32:
        return
    small = cv2.resize(darkest, None, fx=0.25, fy=0.25, interpolation=cv2.INTER_AREA)
    count, areas = cv2.connectedComponents((cv2.medianBlur(small, 21) < 120).astype(np.uint8))
    # Large bold letters are dense too, but a dark area is darker than that even with text on it.
    total = np.maximum(np.bincount(areas.ravel(), minlength=count), 1)
    share = np.bincount(areas.ravel(), weights=(small < 120).ravel(), minlength=count) / total
    share[0] = 0
    dark = (share >= 0.75)[areas].astype(np.uint8)
    for fill in fills:
        x0, y0, x1, y1 = (int(v) // 4 for v in fill.box)
        dark[y0 : y1 + 1, x0 : x1 + 1] = 0
    if not dark.any():
        return
    light = cv2.subtract(darkest, cv2.morphologyEx(darkest, cv2.MORPH_OPEN, kernel))
    mask = cv2.resize(dark, (darkest.shape[1], darkest.shape[0]), interpolation=cv2.INTER_NEAREST) > 0
    contrast[mask] = light[mask]


def _ink_on_fill(
    rgb: np.ndarray, contrast: np.ndarray, fill: Fill, paper: np.ndarray, page_noise: float
) -> None:
    """Inside a coloured area, ink is whatever differs from its colour.

    JPEG lets strong colours bleed over their edges; a small allowance hides that.
    """
    x0, y0, x1, y1 = (int(v) for v in fill.box)
    x0, y0, x1, y1 = x0 + _EDGE, y0 + _EDGE, x1 - _EDGE, y1 - _EDGE
    if x1 <= x0 or y1 <= y0:
        return
    color = from_hex(fill.color)
    difference = brightest_channel(cv2.absdiff(rgb[y0:y1, x0:x1], tuple(float(v) for v in (*color, 0))))
    if page_noise > 0.5:
        difference = cv2.subtract(difference, int(0.08 * np.abs(color - paper).max()))
    if color.min() < 160:
        contrast[y0 - _EDGE : y1 + _EDGE, x0 - _EDGE : x1 + _EDGE] = 0
    contrast[y0:y1, x0:x1] = difference
