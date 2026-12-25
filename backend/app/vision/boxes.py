"""Arithmetic with boxes in pixels: x0, y0, x1, y1."""

import cv2
import numpy as np

from app.vision.image_types import Box


def area(box: Box) -> float:
    return max(0.0, box[2] - box[0]) * max(0.0, box[3] - box[1])


def covered(inner: Box, outer: Box) -> float:
    """Share of ``inner`` that lies within ``outer``."""
    size = area(inner)
    if size <= 0:
        return 0.0
    width = min(inner[2], outer[2]) - max(inner[0], outer[0])
    height = min(inner[3], outer[3]) - max(inner[1], outer[1])
    return max(0.0, width) * max(0.0, height) / size


def grown(box: Box, by: float) -> Box:
    return (box[0] - by, box[1] - by, box[2] + by, box[3] + by)


def corners(box: Box, angle: float) -> np.ndarray:
    """The corners of a box that is turned clockwise around its own centre."""
    x0, y0, x1, y1 = box
    points = np.array([[x0, y0], [x1, y0], [x1, y1], [x0, y1]], np.float64)
    if angle:
        turn = np.radians(angle)
        matrix = np.array([[np.cos(turn), np.sin(turn)], [-np.sin(turn), np.cos(turn)]])
        middle = points.mean(axis=0)
        points = (points - middle) @ matrix + middle
    return points.astype(np.float32)


def upright(shape: np.ndarray) -> Box:
    """The box around a turned shape."""
    (x0, y0), (x1, y1) = shape.min(axis=0), shape.max(axis=0)
    return (float(x0), float(y0), float(x1), float(y1))


def covered_shape(inner: np.ndarray, outer: np.ndarray) -> float:
    """Share of a turned box that lies within another one."""
    size = cv2.contourArea(inner)
    if size <= 0 or covered(upright(inner), upright(outer)) == 0:
        return 0.0
    return cv2.intersectConvexConvex(inner, outer)[0] / size


def tiles(box: Box, angle: float) -> list[Box]:
    """Small upright boxes that together cover a slanted one much more closely than one box would."""
    x0, y0, x1, y1 = box
    width, height = x1 - x0, y1 - y0
    step = max(height / 4, 2.0)
    count = max(1, round(width / step))
    along = (np.arange(count) + 0.5) * width / count + x0
    pieces = [corners((float(x) - step / 2, y0, float(x) + step / 2, y1), 0) for x in along]
    turn = np.radians(angle)
    matrix = np.array([[np.cos(turn), np.sin(turn)], [-np.sin(turn), np.cos(turn)]])
    middle = np.array([(x0 + x1) / 2, (y0 + y1) / 2])
    return [upright((piece - middle) @ matrix + middle) for piece in pieces]
