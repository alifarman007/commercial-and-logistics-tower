"""Everything on a PDF page that is not text: lines, boxes, shapes, pictures, and rendering.

Positions are converted once, when the page is walked, from PDF user space (origin bottom-left,
before /Rotate) to the upright page with its origin at the top-left corner.
"""

import ctypes
import hashlib
import itertools
import math
from collections.abc import Callable, Iterable, Iterator
from dataclasses import dataclass, field, replace
from pathlib import Path
from typing import NamedTuple
from uuid import uuid4

import numpy as np
import pypdfium2 as pdfium
import pypdfium2.raw as pdfium_c
from PIL import Image

from app.extractors.base import AssetFile, VisionRegion
from app.schemas.layout import BBox, ImageElement, LineElement, PathElement, RectElement

Matrix = tuple[float, float, float, float, float, float]
Point = tuple[float, float]
Ends = tuple[float, float, float, float]
"""Start and end of a line: x1, y1, x2, y2."""
Graphic = LineElement | RectElement | PathElement | ImageElement

IDENTITY: Matrix = (1.0, 0.0, 0.0, 1.0, 0.0, 0.0)
MAX_DEPTH = 12
MAX_OBJECTS = 40_000
MAX_OBJECT_SEGMENTS = 3_000
MAX_PAGE_SEGMENTS = 25_000
MAX_ELEMENTS = 6_000
MAX_PICTURES = 300
MAX_FILL_CHECKS = 400
MAX_DASHES = 64
MAX_ASSET_PIXELS = 2_000
RASTER_SCALE = 200 / 72
RULE_THICKNESS = 1.6
"""A filled rectangle thinner than this is how most programs draw a table line."""
THICK_RULE = 4.0
"""Up to here a filled bar can still be a thick table border; it is drawn as a rectangle."""


class Box(NamedTuple):
    x0: float
    y0: float
    x1: float
    y1: float

    @property
    def width(self) -> float:
        return self.x1 - self.x0

    @property
    def height(self) -> float:
        return self.y1 - self.y0

    @property
    def area(self) -> float:
        return max(self.width, 0) * max(self.height, 0)

    @property
    def empty(self) -> bool:
        return self.x1 <= self.x0 or self.y1 <= self.y0

    def grow(self, by: float) -> "Box":
        return Box(self.x0 - by, self.y0 - by, self.x1 + by, self.y1 + by)

    def meet(self, other: "Box") -> "Box":
        return Box(
            max(self.x0, other.x0), max(self.y0, other.y0), min(self.x1, other.x1), min(self.y1, other.y1)
        )

    def join(self, other: "Box") -> "Box":
        return Box(
            min(self.x0, other.x0), min(self.y0, other.y0), max(self.x1, other.x1), max(self.y1, other.y1)
        )

    def covers(self, other: "Box", slack: float = 0.0) -> bool:
        return (
            self.x0 - slack <= other.x0
            and self.y0 - slack <= other.y0
            and self.x1 + slack >= other.x1
            and self.y1 + slack >= other.y1
        )

    def to_bbox(self) -> BBox:
        return BBox(x=self.x0, y=self.y0, width=max(self.width, 0), height=max(self.height, 0))


def inside(box: Box, area: Box) -> bool:
    """Whether the middle of a box lies in an area."""
    x, y = (box.x0 + box.x1) / 2, (box.y0 + box.y1) / 2
    return area.x0 <= x <= area.x1 and area.y0 <= y <= area.y1


class BoxIndex:
    """Finds the boxes at a place, as ascending positions in the list it was made from.

    Pages can hold thousands of characters and cells, so a question only looks at the boxes near the
    height it asks about.
    """

    _BAND = 24.0
    _SLACK = 1.0

    def __init__(self, boxes: Iterable[Box]) -> None:
        sides = np.array([*boxes], dtype=float).reshape(-1, 4).T
        self._everything = np.arange(sides.shape[1]), *sides
        self._near: dict[int, tuple[np.ndarray, ...]] = {}

    def covering(self, box: Box, slack: float = 0.0) -> np.ndarray:
        """Boxes that contain the whole box. ``slack`` is at most 1."""
        numbers, x0, y0, x1, y1 = self._around(box.y0, box.y1)
        return numbers[
            (x0 - slack <= box.x0) & (y0 - slack <= box.y0) & (x1 + slack >= box.x1) & (y1 + slack >= box.y1)
        ]

    def touching(self, box: Box) -> np.ndarray:
        numbers, x0, y0, x1, y1 = self._around(box.y0, box.y1)
        return numbers[(x0 < box.x1) & (x1 > box.x0) & (y0 < box.y1) & (y1 > box.y0)]

    def holding_middle(self, box: Box) -> np.ndarray:
        x, y = (box.x0 + box.x1) / 2, (box.y0 + box.y1) / 2
        numbers, x0, y0, x1, y1 = self._around(y, y)
        return numbers[(x0 <= x) & (x <= x1) & (y0 <= y) & (y <= y1)]

    def _around(self, top: float, bottom: float) -> tuple[np.ndarray, ...]:
        """The boxes that reach into the two bands of the page that begin above ``top``."""
        if len(self._everything[0]) < 50:
            return self._everything
        band = int(top // self._BAND)
        low, high = band * self._BAND, (band + 2) * self._BAND
        if bottom > high:
            return self._everything
        if band not in self._near:
            _, _, y0, _, y1 = self._everything
            near = np.flatnonzero((y0 <= high + self._SLACK) & (y1 >= low - self._SLACK))
            self._near[band] = tuple(side[near] for side in self._everything)
        return self._near[band]


def multiply(first: Matrix, second: Matrix) -> Matrix:
    """The matrix that applies ``first`` and then ``second``."""
    a, b, c, d, e, f = first
    g, h, i, j, k, m = second
    return (a * g + b * i, a * h + b * j, c * g + d * i, c * h + d * j, e * g + f * i + k, e * h + f * j + m)


def apply(m: Matrix, x: float, y: float) -> Point:
    return m[0] * x + m[2] * y + m[4], m[1] * x + m[3] * y + m[5]


def bounds(points: Iterable[Point]) -> Box:
    xs, ys = zip(*points, strict=True)
    return Box(min(xs), min(ys), max(xs), max(ys))


def join_all(boxes: Iterable[Box]) -> Box:
    """The box around several boxes."""
    x0, y0, x1, y1 = zip(*boxes, strict=True)
    return Box(min(x0), min(y0), max(x1), max(y1))


def transform_box(m: Matrix, x0: float, y0: float, x1: float, y1: float) -> Box:
    """Upright box around a transformed box. Called for every character, so kept free of loops."""
    a, b, c, d, e, f = m
    ax0, ax1, bx0, bx1 = a * x0, a * x1, b * x0, b * x1
    cy0, cy1, dy0, dy1 = c * y0, c * y1, d * y0, d * y1
    return Box(
        min(ax0, ax1) + min(cy0, cy1) + e,
        min(bx0, bx1) + min(dy0, dy1) + f,
        max(ax0, ax1) + max(cy0, cy1) + e,
        max(bx0, bx1) + max(dy0, dy1) + f,
    )


def transform_boxes(m: Matrix, sides: np.ndarray) -> np.ndarray:
    """Like transform_box, for many boxes at once. Each row of ``sides`` is one side: x0, y0, x1, y1."""
    a, b, c, d, e, f = m
    x0, y0, x1, y1 = sides
    ax0, ax1, bx0, bx1 = a * x0, a * x1, b * x0, b * x1
    cy0, cy1, dy0, dy1 = c * y0, c * y1, d * y0, d * y1
    low, high = np.minimum, np.maximum
    return np.array(
        [
            low(ax0, ax1) + low(cy0, cy1) + e,
            low(bx0, bx1) + low(dy0, dy1) + f,
            high(ax0, ax1) + high(cy0, cy1) + e,
            high(bx0, bx1) + high(dy0, dy1) + f,
        ]
    )


def address(handle: object) -> int:
    """PDFium returns a new wrapper object each time, so handles are compared by address."""
    return ctypes.addressof(handle.contents) if handle else 0


@dataclass(slots=True)
class PageObject:
    """One painted object. ``order`` is its position in the paint order of the whole page."""

    raw: object
    kind: int
    order: int
    matrix: Matrix
    """From object space to the upright page."""
    clip: Box
    shaped_clip: bool
    """Clipped by something other than an upright rectangle."""
    alpha: float
    """Opacity inherited from the surrounding form."""
    blended: bool
    """Painted with a blend mode or soft mask: PDFium does not say which."""
    optional: bool
    """Belongs to a layer that may be switched off."""


@dataclass
class Drawing:
    """The visual layer without its text, plus what the text and table steps need to know."""

    items: list[tuple[float, Graphic]] = field(default_factory=list)
    assets: list[AssetFile] = field(default_factory=list)
    regions: list[VisionRegion] = field(default_factory=list)
    covers: list[tuple[int, Box]] = field(default_factory=list)
    """Opaque areas: text painted earlier and lying completely below one of them is hidden."""
    veils: list[tuple[int, Box]] = field(default_factory=list)
    """Areas that let earlier text shine through although the replica paints them opaque."""
    shapes: list[tuple[int, Box]] = field(default_factory=list)
    """Bounds of opaque shapes that are no upright rectangle, such as a panel with round corners."""
    rulings: list[LineElement] = field(default_factory=list)
    """Straight lines and outlines, for splitting text and finding tables."""
    ruling_orders: list[int] = field(default_factory=list)
    """Paint order of the rulings. The last ones have none: they are made from several objects."""
    fills: list[Box] = field(default_factory=list)
    """Coloured rectangles; their edges bound table cells as well as lines do."""
    white_fills: list[Box] = field(default_factory=list)
    glyph_shapes: int = 0
    """Small filled outlines that look like letters."""

    def visible_rulings(self) -> list[LineElement]:
        """The rulings without the parts that a later opaque area hides, such as a grid below a text box."""
        ends = np.array([(r.x1, r.y1, r.x2, r.y2) for r in self.rulings]).reshape(-1, 4)
        orders = np.full(len(ends), np.inf)
        orders[: len(self.ruling_orders)] = self.ruling_orders
        low, high = np.minimum(ends[:, :2], ends[:, 2:]), np.maximum(ends[:, :2], ends[:, 2:])
        hidden: dict[int, list[Box]] = {}
        for order, box in self.covers:
            # A line on the edge of an area stays: it is the border of a coloured cell.
            inner = box.grow(-0.5)
            below = (orders < order) & (low < inner[2:]).all(axis=1) & (high > inner[:2]).all(axis=1)
            for number in np.flatnonzero(below).tolist():
                hidden.setdefault(number, []).append(inner)
        result = []
        for number, ruling in enumerate(self.rulings):
            parts = [Box(*low[number].tolist(), *high[number].tolist())]
            if number not in hidden or min(parts[0].width, parts[0].height) > 0.5:
                result.append(ruling)
                continue
            upright = parts[0].height > parts[0].width
            for area in hidden[number]:
                rest = []
                for part in parts:
                    before = part._replace(y1=area.y0) if upright else part._replace(x1=area.x0)
                    after = part._replace(y0=area.y1) if upright else part._replace(x0=area.x1)
                    rest += [one for one in (before, after) if one.x0 <= one.x1 and one.y0 <= one.y1]
                parts = rest
            result += [
                ruling.model_copy(update={"x1": part.x0, "y1": part.y0, "x2": part.x1, "y2": part.y1})
                for part in parts
            ]
        return result


class Canvas:
    """A loaded page: its geometry, its objects in paint order, and pictures of any part of it."""

    def __init__(self, pdf: pdfium.PdfDocument, page: pdfium.PdfPage, *, draw_forms: bool = False) -> None:
        self.pdf = pdf
        self.page = page
        self._draw_forms = draw_forms and page.formenv is not None
        self.width, self.height = page.get_size()
        left, bottom, right, top = page.get_bbox()
        self.to_page: Matrix = {
            0: (1.0, 0.0, 0.0, -1.0, -left, top),
            90: (0.0, 1.0, 1.0, 0.0, -bottom, -left),
            180: (-1.0, 0.0, 0.0, 1.0, right, -bottom),
            270: (0.0, -1.0, -1.0, 0.0, top, right),
        }[page.get_rotation()]
        self.area = Box(0, 0, self.width, self.height)
        self.truncated = False
        self._all_hidden = False
        self.objects = list(self._walk(page.raw, self.to_page, self.area, False, 1.0, False, False, 0))

    def _walk(
        self,
        parent: object,
        matrix: Matrix,
        clip: Box,
        shaped: bool,
        alpha: float,
        blended: bool,
        optional: bool,
        depth: int,
        counter: list[int] | None = None,
    ) -> Iterator[PageObject]:
        counter = counter if counter is not None else [0]
        if depth:
            count, get = pdfium_c.FPDFFormObj_CountObjects, pdfium_c.FPDFFormObj_GetObject
        else:
            count, get = pdfium_c.FPDFPage_CountObjects, pdfium_c.FPDFPage_GetObject
        for index in range(max(count(parent), 0)):
            raw = get(parent, index)
            if not raw:
                continue
            if counter[0] >= MAX_OBJECTS:
                self.truncated = True
                return
            counter[0] += 1
            kind = pdfium_c.FPDFPageObj_GetType(raw)
            own_clip, own_shaped = _clip_box(raw, matrix)
            obj_clip = clip.meet(own_clip) if own_clip else clip
            obj_blended, own_alpha = blended, 1.0
            if pdfium_c.FPDFPageObj_HasTransparency(raw):
                fill, stroke = fill_color(raw), stroke_color(raw)
                own_alpha = fill[1] if fill else 1.0
                obj_blended = blended or (own_alpha == 1.0 and (stroke is None or stroke[1] == 1.0))
            obj_optional = optional or _in_layer(raw)
            obj_matrix = multiply(_matrix(raw), matrix)
            if kind == pdfium_c.FPDF_PAGEOBJ_FORM:
                if depth < MAX_DEPTH:
                    yield from self._walk(
                        raw, obj_matrix, obj_clip, shaped or own_shaped,
                        combine_alpha(alpha, own_alpha), obj_blended, obj_optional, depth + 1, counter,
                    )  # fmt: skip
                continue
            yield PageObject(
                raw,
                kind,
                counter[0],
                obj_matrix,
                obj_clip,
                shaped or own_shaped,
                alpha,
                obj_blended,
                obj_optional,
            )

    def activate(self, wanted: Callable[[PageObject], bool]) -> None:
        """Choose which objects the next renderings show."""
        self._all_hidden = False
        for obj in self.objects:
            pdfium_c.FPDFPageObj_SetIsActive(obj.raw, wanted(obj))

    def render_only(self, objects: list[PageObject], scale: float, box: Box) -> np.ndarray:
        """Pixels (RGBA) of just these objects on a transparent background."""
        if not self._all_hidden:
            self.activate(lambda obj: False)
            self._all_hidden = True
        for obj in objects:
            pdfium_c.FPDFPageObj_SetIsActive(obj.raw, True)
        try:
            return self.render(scale, box, transparent=True)
        finally:
            for obj in objects:
                pdfium_c.FPDFPageObj_SetIsActive(obj.raw, False)

    def render(self, scale: float, box: Box | None = None, *, transparent: bool = False) -> np.ndarray:
        """Pixels (RGB, or RGBA when transparent) of the page or of the part inside ``box``."""
        full_w, full_h = max(1, round(self.width * scale)), max(1, round(self.height * scale))
        x0, y0, x1, y1 = pixel_box(box, scale, full_w, full_h) if box else (0, 0, full_w, full_h)
        bitmap = pdfium.PdfBitmap.new_native(
            x1 - x0,
            y1 - y0,
            pdfium_c.FPDFBitmap_BGRA if transparent else pdfium_c.FPDFBitmap_BGR,
            rev_byteorder=True,
        )
        try:
            bitmap.fill_rect((255, 255, 255, 0 if transparent else 255), 0, 0, x1 - x0, y1 - y0)
            flags = pdfium_c.FPDF_ANNOT | pdfium_c.FPDF_REVERSE_BYTE_ORDER
            args = (bitmap, self.page, -x0, -y0, full_w, full_h, 0, flags)
            pdfium_c.FPDF_RenderPageBitmap(*args)
            if self._draw_forms:
                pdfium_c.FPDF_FFLDraw(self.page.formenv, *args)
            return bitmap.to_numpy()  # the array keeps its memory alive
        finally:
            bitmap.close()


def pixel_box(box: Box, scale: float, full_w: int, full_h: int) -> tuple[int, int, int, int]:
    """Whole pixels closest to ``box``, at least one pixel in each direction."""
    x0 = min(max(round(box.x0 * scale), 0), full_w - 1)
    y0 = min(max(round(box.y0 * scale), 0), full_h - 1)
    return (
        x0,
        y0,
        max(x0 + 1, min(round(box.x1 * scale), full_w)),
        max(y0 + 1, min(round(box.y1 * scale), full_h)),
    )


def combine_alpha(outer: float, inner: float) -> float:
    # A form that is not a transparency group hands its opacity down to its content, and PDFium then
    # reports it on both. Multiplying the two would apply it twice.
    return outer if outer == inner else outer * inner


def _matrix(raw: object) -> Matrix:
    m = pdfium_c.FS_MATRIX()
    if not pdfium_c.FPDFPageObj_GetMatrix(raw, m):
        return IDENTITY
    return m.a, m.b, m.c, m.d, m.e, m.f


def _color(getter: Callable[..., int], raw: object) -> tuple[str, float] | None:
    r, g, b, a = (ctypes.c_uint() for _ in range(4))
    if not getter(raw, r, g, b, a):
        return None
    return f"#{r.value:02x}{g.value:02x}{b.value:02x}", a.value / 255


def fill_color(raw: object) -> tuple[str, float] | None:
    return _color(pdfium_c.FPDFPageObj_GetFillColor, raw)


def stroke_color(raw: object) -> tuple[str, float] | None:
    return _color(pdfium_c.FPDFPageObj_GetStrokeColor, raw)


def stroke_width(raw: object) -> float:
    width = ctypes.c_float()
    return abs(width.value) if pdfium_c.FPDFPageObj_GetStrokeWidth(raw, width) else 1.0


def _in_layer(raw: object) -> bool:
    for index in range(pdfium_c.FPDFPageObj_CountMarks(raw)):
        mark = pdfium_c.FPDFPageObj_GetMark(raw, index)
        name, length = (ctypes.c_ushort * 8)(), ctypes.c_ulong()
        if (
            mark
            and pdfium_c.FPDFPageObjMark_GetName(mark, name, ctypes.sizeof(name), length)
            and length.value == 6
            and bytes(name)[:4] == "OC".encode("utf-16-le")
        ):
            return True
    return False


@dataclass(slots=True)
class SubPath:
    points: list[Point]
    commands: list[str]
    """SVG letters: M and L take one point, C takes three, Z none."""
    closed: bool = False
    curved: bool = False

    def data(self) -> str:
        """SVG path data."""
        places = iter([f"{x:.2f} {y:.2f}" for x, y in self.points])
        return "".join(
            letter + " ".join(itertools.islice(places, {"C": 3, "Z": 0}.get(letter, 1)))
            for letter in self.commands
        )

    def is_rect(self) -> bool:
        points = (
            self.points[:-1]
            if len(self.points) == 5 and _near(self.points[0], self.points[-1])
            else self.points
        )
        if self.curved or len(points) != 4 or not (self.closed or len(self.points) == 5):
            return False
        (ax, ay), (bx, by), (cx, cy), (dx, dy) = points
        flat = _same(ay, by) and _same(cy, dy) and _same(bx, cx) and _same(dx, ax)
        tall = _same(ax, bx) and _same(cx, dx) and _same(by, cy) and _same(dy, ay)
        return flat or tall

    def is_line(self) -> bool:
        if self.curved or len(self.points) < 2:
            return False
        return len(self.points) == 2 or (len(self.points) == 3 and _near(self.points[0], self.points[2]))


def _same(a: float, b: float) -> bool:
    return abs(a - b) < 0.05


def _near(a: Point, b: Point) -> bool:
    return _same(a[0], b[0]) and _same(a[1], b[1])


def _read_segments(count: int, get: Callable[[int], object], matrix: Matrix) -> list[SubPath]:
    paths: list[SubPath] = []
    control: list[Point] = []
    x, y = ctypes.c_float(), ctypes.c_float()
    for index in range(count):
        segment = get(index)
        if not segment or not pdfium_c.FPDFPathSegment_GetPoint(segment, x, y):
            continue
        point = apply(matrix, x.value, y.value)
        if not (math.isfinite(point[0]) and math.isfinite(point[1])):
            continue
        kind = pdfium_c.FPDFPathSegment_GetType(segment)
        if kind == pdfium_c.FPDF_SEGMENT_MOVETO or not paths:
            paths.append(SubPath([point], ["M"]))
            control.clear()
        elif kind == pdfium_c.FPDF_SEGMENT_BEZIERTO:
            control.append(point)
            if len(control) == 3:
                paths[-1].points.extend(control)
                paths[-1].commands.append("C")
                paths[-1].curved = True
                control.clear()
        elif not _near(point, paths[-1].points[-1]) or len(paths[-1].points) == 1:
            paths[-1].points.append(point)
            paths[-1].commands.append("L")
        if pdfium_c.FPDFPathSegment_GetClose(segment):
            paths[-1].closed = True
            paths[-1].commands.append("Z")
    return [path for path in paths if len(path.points) > 1]


def _clip_box(raw: object, matrix: Matrix) -> tuple[Box | None, bool]:
    """Upright rectangle that contains the visible part of an object, and whether it is only a bound."""
    clip = pdfium_c.FPDFPageObj_GetClipPath(raw)
    count = pdfium_c.FPDFClipPath_CountPaths(clip) if clip else 0
    box: Box | None = None
    shaped = False
    for index in range(max(count, 0)):
        segments = pdfium_c.FPDFClipPath_CountPathSegments(clip, index)
        if segments > MAX_OBJECT_SEGMENTS:
            shaped = True
            continue
        paths = _read_segments(
            segments, lambda i, n=index: pdfium_c.FPDFClipPath_GetPathSegment(clip, n, i), matrix
        )
        if not paths:
            continue
        one = bounds(point for path in paths for point in path.points)
        shaped = shaped or len(paths) > 1 or not paths[0].is_rect()
        box = box.meet(one) if box else one
    return box, shaped


class GraphicsReader:
    """Turn the page objects into elements. Whatever has no exact element becomes a picture."""

    def __init__(self, canvas: Canvas, base: np.ndarray, base_scale: float, work_dir: Path) -> None:
        self.canvas = canvas
        self.base = base
        """The page without its text, used to check that a fill really looks the way PDFium says."""
        self.base_scale = base_scale
        self.work_dir = work_dir
        self.out = Drawing()
        self._rasters: list[tuple[int, Box]] = []
        self._raster_pictures: list[Box] = []
        self._pictures: list[tuple[list[PageObject], Box]] = []
        self._asset_ids: dict[bytes, AssetFile] = {}
        self._bars: list[LineElement] = []
        """Filled bars and rows of dashes that are borders when they are joined to other lines."""
        self._clipped: dict[Box, list[LineElement]] = {}
        """Lines inside each clip that is not a rectangle, such as a card with round corners."""
        self._segments = 0
        self._checks_left = MAX_FILL_CHECKS

    def read(self) -> Drawing:
        if self.canvas.truncated:
            self._rasters.append((self.canvas.objects[-1].order, self.canvas.area))
        for obj in self.canvas.objects:
            if obj.kind == pdfium_c.FPDF_PAGEOBJ_TEXT or obj.clip.empty:
                continue
            if obj.kind == pdfium_c.FPDF_PAGEOBJ_PATH:
                self._path(obj)
                new = len(self.out.rulings) - len(self.out.ruling_orders)
                self.out.ruling_orders += [obj.order] * new
            elif obj.kind == pdfium_c.FPDF_PAGEOBJ_IMAGE:
                box = transform_box(obj.matrix, 0, 0, 1, 1).meet(obj.clip)
                if not box.empty and self._layer_visible(obj, box):
                    self._pictures.append(([obj], box))
            elif obj.kind == pdfium_c.FPDF_PAGEOBJ_SHADING:
                self._rasters.append((obj.order, obj.clip))
        self._limit()
        self._merge_strips()
        self._merge_dots()
        self._add_pictures()
        self._add_bar_rulings()
        self._add_clip_rulings()
        self._add_rasters()
        self._drop_duplicates()
        self.out.items.sort(key=lambda item: item[0])
        return self.out

    # Paths

    def _path(self, obj: PageObject) -> None:
        mode, stroked = ctypes.c_int(), ctypes.c_int()
        if not pdfium_c.FPDFPath_GetDrawMode(obj.raw, mode, stroked):
            return
        fill = fill_color(obj.raw) if mode.value else None
        stroke = stroke_color(obj.raw) if stroked.value else None
        fill = (fill[0], combine_alpha(obj.alpha, fill[1])) if fill and fill[1] else None
        stroke = (stroke[0], combine_alpha(obj.alpha, stroke[1])) if stroke and stroke[1] else None
        if fill is None and stroke is None:
            return
        scale = _scale(obj.matrix)
        width = stroke_width(obj.raw) * scale if stroke else 0.0
        count = pdfium_c.FPDFPath_CountSegments(obj.raw)
        if count > MAX_OBJECT_SEGMENTS:
            box = _object_bounds(obj, self.canvas).meet(obj.clip)
            if not box.empty and self._layer_visible(obj, box):
                self._rasters.append((obj.order, box))
            return
        self._segments += max(count, 0)
        paths = _read_segments(count, lambda i: pdfium_c.FPDFPath_GetPathSegment(obj.raw, i), obj.matrix)
        if not paths:
            return
        shape = bounds(point for path in paths for point in path.points)
        visible = shape.grow(max(width / 2, 0.01)).meet(obj.clip)
        if visible.empty or not self._layer_visible(obj, visible):
            return
        self.out.glyph_shapes += _glyph_like(paths) if fill else 0
        if obj.shaped_clip or (fill and self._is_pattern(obj, paths, visible, fill)):
            self._rasters.append((obj.order, visible))
            # What fills the whole clip shows the shape of the clip, such as a round badge.
            if obj.shaped_clip and visible.area < 0.9 * obj.clip.area:
                self._note_clipped(obj, paths, shape, _Paint(fill, stroke, width))
            return
        paint = _Paint(fill, stroke, width, mode.value == pdfium_c.FPDF_FILLMODE_ALTERNATE)
        if stroke:
            _read_line_style(obj.raw, scale, paint)
        self._draw(obj, paths, shape, visible, paint)

    def _note_clipped(self, obj: PageObject, paths: list[SubPath], shape: Box, paint: "_Paint") -> None:
        """Keep the lines and cell colours of an object that is shown as part of a picture."""
        out = self.out
        drawn = (out.items, out.covers, out.veils, out.shapes, self._rasters)
        counts, ruled = [len(entries) for entries in drawn], len(out.rulings)
        self._draw(obj, paths, shape, shape, paint)
        self._clipped.setdefault(obj.clip, []).extend(out.rulings[ruled:])
        for entries, count in zip(drawn, counts, strict=True):
            del entries[count:]

    def _draw(self, obj: PageObject, paths: list[SubPath], shape: Box, visible: Box, paint: "_Paint") -> None:
        if _is_simple(paths, paint):
            for path in paths:
                if path.is_rect():
                    self._rect(obj, bounds(path.points), paint)
                else:
                    self._line(obj, path.points[0], path.points[1], paint)
        elif obj.clip.covers(shape, 0.5):
            self._shape(obj, paths, shape, paint)
        else:
            self._rasters.append((obj.order, visible))

    def _add(self, obj: PageObject, element: Graphic) -> None:
        self.out.items.append((obj.order, element))

    def _rect(self, obj: PageObject, box: Box, paint: "_Paint") -> None:
        fill, stroke = paint.fill, paint.stroke
        uneven = _stretch(obj.matrix, 1, 0) != 1
        if stroke and (uneven or not obj.clip.covers(box.grow(paint.width / 2), 0.3)):
            # Only some sides are visible, or they differ in width, so draw each side on its own.
            if fill:
                self._rect(obj, box, _Paint(fill, None))
            outline = replace(paint, fill=None, cap=paint.width / 2)
            corners = [(box.x0, box.y0), (box.x1, box.y0), (box.x1, box.y1), (box.x0, box.y1)]
            for start, end in zip(corners, corners[1:] + corners[:1], strict=True):
                self._line(obj, start, end, outline)
            return
        if fill and not stroke:
            box = box.meet(obj.clip)
            if box.width < 0 or box.height < 0 or max(box.width, box.height) < 0.02:
                return
            if self._as_rule(obj, box, fill):
                return
        if fill and fill[0] == "#ffffff" and not self.out.items and box.covers(self.canvas.area, 1):
            return  # A white sheet painted on white paper.
        self._add(
            obj,
            RectElement(
                id="",
                bbox=box.to_bbox(),
                fill=fill[0] if fill else None,
                stroke=stroke[0] if stroke else None,
                stroke_width=paint.width,
                stroke_style=paint.style,
                dash=paint.dash(_scale(obj.matrix)),
                opacity=_opacity(fill or stroke),
            ),
        )
        if fill:
            if fill[1] > 0.99:
                (self.out.veils if obj.blended else self.out.covers).append((obj.order, box))
            (self.out.white_fills if fill[0] == "#ffffff" else self.out.fills).append(box)
            if not stroke:
                self._note_bar(box)
        if stroke:
            for x1, y1, x2, y2 in (
                (box.x0, box.y0, box.x1, box.y0),
                (box.x0, box.y1, box.x1, box.y1),
                (box.x0, box.y0, box.x0, box.y1),
                (box.x1, box.y0, box.x1, box.y1),
            ):
                self.out.rulings.append(LineElement(id="", x1=x1, y1=y1, x2=x2, y2=y2, width=paint.width))

    def _as_rule(self, obj: PageObject, box: Box, fill: tuple[str, float]) -> bool:
        short, long = sorted((box.width, box.height))
        if short > RULE_THICKNESS or long < 3 * short or long < 1:
            return False
        if box.width >= box.height:
            y = (box.y0 + box.y1) / 2
            ends = (box.x0, y, box.x1, y)
        else:
            x = (box.x0 + box.x1) / 2
            ends = (x, box.y0, x, box.y1)
        self._add_line(obj, ends, short, _Paint(fill, None))
        return True

    def _note_bar(self, box: Box) -> None:
        short, long = sorted((box.width, box.height))
        if short > THICK_RULE or long < max(3 * short, 3):
            return
        x, y = (box.x0 + box.x1) / 2, (box.y0 + box.y1) / 2
        x1, y1, x2, y2 = (box.x0, y, box.x1, y) if box.width >= box.height else (x, box.y0, x, box.y1)
        self._bars.append(LineElement(id="", x1=x1, y1=y1, x2=x2, y2=y2, width=short))

    def _add_bar_rulings(self) -> None:
        """Add the bars that are borders.

        A border ends at another line or, in a table without sides, where the other borders end. The
        bars of a chart end anywhere, and a bar beside or below a heading stands alone.
        """
        if not self._bars:
            return
        lines = np.array([(r.x1, r.y1, r.x2, r.y2, r.width) for r in self._bars + self.out.rulings])
        lines[:, :4] = np.hstack(
            (np.minimum(lines[:, :2], lines[:, 2:4]), np.maximum(lines[:, :2], lines[:, 2:4]))
        )
        kinds: dict[tuple[bool, float], list[tuple[LineElement, bool]]] = {}
        for index, bar in enumerate(self._bars):
            flat = bar.y1 == bar.y2
            joined = _is_joined(index, lines if flat else lines[:, [1, 0, 3, 2, 4]])
            kinds.setdefault((flat, round(bar.width, 1)), []).append((bar, joined))
        for bars in kinds.values():
            borders = [bar for bar, joined in bars if joined]
            if len(borders) > 0.5 * len(bars):  # Some bars of a chart end at a grid line by chance.
                self.out.rulings += borders

    def _add_clip_rulings(self) -> None:
        """The edge of a card closes the cells of the table in it when the lines between them run up to it."""
        for clip, lines in self._clipped.items():
            x0, y0, x1, y1 = clip
            boxes = [bounds(((line.x1, line.y1), (line.x2, line.y2))) for line in lines]
            tall = [box for box in boxes if box.height > box.width]
            flat = [box for box in boxes if box.height < box.width]
            for ends, edge in (
                ([abs(box.y0 - y0) for box in tall], (x0, y0, x1, y0)),
                ([abs(box.y1 - y1) for box in tall], (x0, y1, x1, y1)),
                ([abs(box.x0 - x0) for box in flat], (x0, y0, x0, y1)),
                ([abs(box.x1 - x1) for box in flat], (x1, y0, x1, y1)),
            ):
                if sum(distance < 1 for distance in ends) >= 2:
                    left, top, right, bottom = edge
                    self.out.rulings.append(LineElement(id="", x1=left, y1=top, x2=right, y2=bottom, width=0))

    def _line(self, obj: PageObject, start: Point, end: Point, paint: "_Paint") -> None:
        length = math.dist(start, end)
        if length == 0:
            return
        ux, uy = (end[0] - start[0]) / length, (end[1] - start[1]) / length
        stretch = _stretch(obj.matrix, ux, uy)
        cap = paint.cap * stretch
        start, end = (start[0] - ux * cap, start[1] - uy * cap), (end[0] + ux * cap, end[1] + uy * cap)
        seen = _visible_line(start, end, paint.width / stretch, obj.clip)
        if seen is None:
            return
        ends, width = seen
        dashes = None
        if paint.dashes:
            if (ends[2] - ends[0]) * ux + (ends[3] - ends[1]) * uy < 0:
                ends = (*ends[2:], *ends[:2])  # Dashes are counted from the end where the line starts.
            hidden = max((ends[0] - start[0]) * ux + (ends[1] - start[1]) * uy, 0.0)
            dashes = paint.dashes.scaled(_scale(obj.matrix) * stretch).moved(hidden)
        self._add_line(obj, ends, width, paint, dashes)

    def _add_line(
        self, obj: PageObject, ends: Ends, width: float, paint: "_Paint", dashes: "_Dashes | None" = None
    ) -> None:
        color = paint.stroke or paint.fill

        def line(ends: Ends, dash: list[float] | None) -> LineElement:
            x1, y1, x2, y2 = ends
            style = paint.style if dash else "solid"
            return LineElement(
                id="", x1=x1, y1=y1, x2=x2, y2=y2,
                width=width, color=color[0], style=style, dash=dash, opacity=_opacity(color),
            )  # fmt: skip

        whole = line(ends, None)
        self.out.rulings.append(whole)
        if dashes is None:
            self._add(obj, whole)
            return
        for piece, dash in dashes.pieces(ends):
            self._add(obj, line(piece, dash))

    def _shape(self, obj: PageObject, paths: list[SubPath], box: Box, paint: "_Paint") -> None:
        fill, stroke = paint.fill, paint.stroke
        parts = [(fill, stroke)]
        if fill and stroke and fill[1] != stroke[1]:
            parts = [(fill, None), (None, stroke)]
        for part_fill, part_stroke in parts:
            self._add(
                obj,
                PathElement(
                    id="",
                    bbox=box.to_bbox(),
                    d="".join(path.data() for path in paths),
                    fill=part_fill[0] if part_fill else None,
                    fill_rule="evenodd" if paint.even_odd else "nonzero",
                    stroke=part_stroke[0] if part_stroke else None,
                    stroke_width=paint.width if part_stroke else 0,
                    stroke_style=paint.style if part_stroke else "solid",
                    dash=paint.dash(_scale(obj.matrix)) if part_stroke else None,
                    opacity=_opacity(part_fill or part_stroke),
                ),
            )
        if fill and fill[1] > 0.99:
            (self.out.veils if obj.blended else self.out.shapes).append((obj.order, box))
        if not any(path.curved for path in paths):
            self._shape_rulings(paths, paint.width if stroke else 0.0)

    def _shape_rulings(self, paths: list[SubPath], width: float) -> None:
        """Frames are often one path with many corners; their straight sides still bound cells."""
        if not width and len(paths) > 1:
            self._note_bar(bounds(point for path in paths for point in path.points))  # A dashed line.
        for path in paths:
            if not width and not path.is_rect():
                continue
            points = [*path.points, path.points[0]] if path.closed or not width else path.points
            for (x1, y1), (x2, y2) in itertools.pairwise(points):
                if (_same(x1, x2) or _same(y1, y2)) and not _near((x1, y1), (x2, y2)):
                    self.out.rulings.append(LineElement(id="", x1=x1, y1=y1, x2=x2, y2=y2, width=width))

    # Checks against the rendered page

    def _is_pattern(self, obj: PageObject, paths: list[SubPath], box: Box, fill: tuple[str, float]) -> bool:
        """Whether a fill is more than one flat colour: a tiling, gradient, blend or soft mask.

        PDFium only names tilings. It reports gradients as plain white and says nothing about blend
        modes, so doubtful fills are compared with what is really painted.
        """
        bitmap = pdfium_c.FPDFPageObj_GetRenderedFillPattern(self.canvas.pdf, obj.raw)
        if bitmap:
            pdfium_c.FPDFBitmap_Destroy(bitmap)
            return True
        blended = obj.blended and bool(pdfium_c.FPDFPageObj_HasTransparency(obj.raw))
        if not (fill[0] == "#ffffff" or (blended and fill[1] > 0.99)):
            return False
        if min(box.width, box.height) * self.base_scale < 2 or self._checks_left <= 0:
            return False
        if not blended and len(paths) == 1 and paths[0].is_rect() and self._looks_white(box):
            return False
        self._checks_left -= 1
        target = np.array([int(fill[0][i : i + 2], 16) for i in (1, 3, 5)])
        pixels = self.canvas.render_only([obj], self.base_scale, box).astype(int)
        flat = (pixels[..., 3] >= 250 * fill[1]) & (np.abs(pixels[..., :3] - target).max(axis=2) <= 3)
        if flat.sum() < 0.6 * (pixels[..., 3] > 0).sum():
            return True
        height, width = self.base.shape[:2]
        x0, y0, x1, y1 = pixel_box(box, self.base_scale, width, height)
        shown = np.abs(self.base[y0:y1, x0:x1].astype(int) - target).max(axis=2) <= 3
        # Drawn as a plain fill, a blended one would hide the lines and colours that show through it.
        return blended and (shown & flat).sum() < 0.998 * flat.sum()

    def _looks_white(self, box: Box) -> bool:
        for fx in (0.15, 0.5, 0.85):
            for fy in (0.2, 0.5, 0.8):
                x = min(int((box.x0 + box.width * fx) * self.base_scale), self.base.shape[1] - 1)
                y = min(int((box.y0 + box.height * fy) * self.base_scale), self.base.shape[0] - 1)
                if self.base[y, x].min() < 252:
                    return False
        return True

    def _layer_visible(self, obj: PageObject, box: Box) -> bool:
        """Objects of a switched-off layer are listed by PDFium but not painted."""
        if not obj.optional:
            return True
        scale = min(2.0, 400 / max(box.width, box.height, 0.1))
        return bool(self.canvas.render_only([obj], scale, box.grow(1))[..., 3].any())

    # Pictures

    def _limit(self) -> None:
        """Maps and drawings have too many shapes to send one by one: show them as one picture."""
        too_many = self._segments > MAX_PAGE_SEGMENTS or len(self.out.items) > MAX_ELEMENTS
        if too_many and self.out.items:
            boxes = [element_box(element) for _, element in self.out.items]
            whole = boxes[0]
            for box in boxes[1:]:
                whole = whole.join(box)
            self._rasters.append((int(self.out.items[-1][0]), whole.grow(1).meet(self.canvas.area)))
        if len(self._pictures) > MAX_PICTURES:
            for objects, box in self._pictures:
                self._rasters.append((objects[-1].order, box))
                self._raster_pictures.append(box)
            self._pictures.clear()

    def _merge_strips(self) -> None:
        """Many programs cut one picture into strips; put them together again."""
        merged = True
        while merged:
            merged = False
            result: list[tuple[list[PageObject], Box]] = []
            for objects, box in self._pictures:
                if result and _continues(result[-1][1], box):
                    before, before_box = result[-1]
                    result[-1] = (before + objects, before_box.join(box))
                    merged = True
                else:
                    result.append((objects, box))
            self._pictures = result

    def _add_pictures(self) -> None:
        for objects, box in self._pictures:
            order = objects[-1].order
            source = [_pixel_size(obj.raw) for obj in objects]
            stretched = len(objects) == 1 and min(source[0]) <= 2
            thin = min(box.width, box.height) <= RULE_THICKNESS
            if box.width < 1.5 and box.height < 1.5:
                continue
            if any(obj.shaped_clip or obj.blended for obj in objects) and not self._same_as_page(
                objects, box
            ):
                self._rasters.append((order, box))
                self._raster_pictures.append(box)
                continue
            if (stretched or thin) and self._plain_picture(objects[0], box):
                continue
            density = max(
                size[0] / max(math.hypot(o.matrix[0], o.matrix[1]), 0.1)
                for size, o in zip(source, objects, strict=True)
            )
            if stretched:
                matrix = objects[0].matrix
                density = max(density, source[0][1] / max(math.hypot(matrix[2], matrix[3]), 0.1))
                density *= 4  # The bars of a barcode must keep their widths between the new pixels.
                self.out.fills.append(box)  # A gradient is the background of a cell like a plain colour.
            if thin:
                self._note_bar(box)
            scale = max(density, 1.0) if max(source[0]) > 64 else max(density, 2.0)
            scale = min(scale, MAX_ASSET_PIXELS / max(box.width, box.height))
            pixels = self.canvas.render_only(objects, scale, box)
            if not pixels[..., 3].any():
                continue
            opaque = _is_opaque(pixels)
            if opaque:
                pixels = pixels[..., :3]
            asset = self._save(pixels, photo=opaque and _is_photo(objects[0].raw))
            element = self._place(asset, box, order, scale)
            if opaque and not any(obj.blended for obj in objects):
                self.out.covers.append((order, box))
            wide = asset.width if density >= scale else asset.width * density / scale
            tall = asset.height if density >= scale else asset.height * density / scale
            if not stretched:
                self._note_region(element, wide, tall)

    def _same_as_page(self, objects: list[PageObject], box: Box) -> bool:
        """Whether painting these pictures normally gives what the page shows."""
        if any(obj.shaped_clip for obj in objects):
            return True  # The isolated rendering already applies the clip.
        pixels = self.canvas.render_only(objects, self.base_scale, box).astype(np.float32)
        height, width = self.base.shape[:2]
        x0, y0, x1, y1 = pixel_box(box, self.base_scale, width, height)
        alpha = pixels[..., 3:] / 255
        flat = pixels[..., :3] * alpha + 255 * (1 - alpha)
        return float(np.abs(flat - self.base[y0:y1, x0:x1]).mean()) < 2.0

    def _plain_picture(self, obj: PageObject, box: Box) -> bool:
        """Draw a picture stretched into a rule or a coloured area; False when it has several colours."""
        pixels = self.canvas.render_only([obj], max(self.base_scale, 2.0), box).reshape(-1, 4)
        painted = pixels[pixels[:, 3] > 0]
        if not painted.size:
            return True
        r, g, b, a = middle = np.median(painted, axis=0)
        inner = painted[painted[:, 3] >= 0.9 * a]  # Pixels at the edge are only partly painted.
        if (np.abs(inner - middle).max(axis=1) > 12).mean() > 0.02 or len(inner) < 0.3 * len(painted):
            return False
        fill = (f"#{int(r):02x}{int(g):02x}{int(b):02x}", 1.0 if a > 250 else float(a) / 255)
        self._rect(obj, box, _Paint(fill, None))
        return True

    def _add_rasters(self) -> None:
        """Picture every area that has no exact element, with the text taken out."""
        areas: list[tuple[int, Box]] = []
        for order, box in self._rasters:
            box = box.meet(self.canvas.area)
            if box.empty or max(box.width, box.height) < 0.5:
                continue
            overlapping = [area for area in areas if not area[1].meet(box).empty]
            while overlapping:
                for area in overlapping:
                    areas.remove(area)
                    order, box = max(order, area[0]), box.join(area[1])
                overlapping = [area for area in areas if not area[1].meet(box).empty]
            areas.append((order, box))
        if not areas:
            return
        self.canvas.activate(lambda obj: obj.kind != pdfium_c.FPDF_PAGEOBJ_TEXT)
        for order, box in areas:
            scale = min(RASTER_SCALE, MAX_ASSET_PIXELS / max(box.width, box.height))
            pixels = self.canvas.render(scale, box)
            asset = self._save(pixels, photo=False)
            kept = [
                item
                for item in self.out.items
                if isinstance(item[1], ImageElement) or not box.covers(element_box(item[1]), 0.1)
            ]
            self.out.items = kept
            element = self._place(asset, box, order, scale)
            self.out.veils.append((order, box))
            if (
                sum(box.meet(picture).area for picture in self._raster_pictures)
                >= 0.06 * self.canvas.area.area
            ):
                self._note_region(element, asset.width, asset.height)

    def picture_of(self, objects: list[PageObject], box: Box, scale: float) -> ImageElement:
        """Picture of text that cannot be written as characters, on the background it stands on."""
        chosen = {obj.order for obj in objects}
        self.canvas.activate(lambda obj: obj.kind != pdfium_c.FPDF_PAGEOBJ_TEXT or obj.order in chosen)
        pixels = self.canvas.render(scale, box)
        asset = self._save(pixels, photo=False)
        return self._place(asset, box, max(obj.order for obj in objects) + 0.6, scale)

    def _place(self, asset: AssetFile, box: Box, order: float, scale: float) -> ImageElement:
        """Put the asset exactly on the pixels it was rendered from."""
        full_w, full_h = (
            max(1, round(self.canvas.width * scale)),
            max(1, round(self.canvas.height * scale)),
        )
        x0, y0, x1, y1 = pixel_box(box, scale, full_w, full_h)
        sx, sy = self.canvas.width / full_w, self.canvas.height / full_h
        element = ImageElement(
            id=f"img-{len(self.out.assets)}-{asset.id[:8]}-{int(order)}",
            bbox=Box(x0 * sx, y0 * sy, x1 * sx, y1 * sy).to_bbox(),
            asset_id=asset.id,
        )
        self.out.items.append((order, element))
        return element

    def _note_region(self, element: ImageElement, pixels_wide: float, pixels_high: float) -> None:
        box = element.bbox
        if (
            box.width * box.height >= 0.06 * self.canvas.area.area
            and pixels_wide >= 300
            and pixels_high >= 100
        ):
            self.out.regions.append(
                VisionRegion(element_id=element.id, asset_id=element.asset_id, bbox=element.bbox)
            )

    def _save(self, pixels: np.ndarray, *, photo: bool) -> AssetFile:
        """Write a picture once, even when the page shows it many times."""
        key = hashlib.sha256(repr(pixels.shape).encode() + pixels.tobytes()).digest()
        if key in self._asset_ids:
            return self._asset_ids[key]
        image = Image.fromarray(pixels)
        name = uuid4().hex
        path = f"assets/{name}.{'jpg' if photo else 'png'}"
        (self.work_dir / "assets").mkdir(parents=True, exist_ok=True)
        save_picture(image, self.work_dir / path)
        asset = AssetFile(
            id=name,
            path=path,
            mime_type="image/jpeg" if photo else "image/png",
            width=image.width,
            height=image.height,
        )
        self._asset_ids[key] = asset
        self.out.assets.append(asset)
        return asset

    # Clean-up

    def _merge_dots(self) -> None:
        """Some programs draw dotted and dashed borders as a row of tiny boxes; make each row one line."""
        merged: list[tuple[float, Graphic]] = []
        index = 0
        items = self.out.items
        boxes = [element_box(element) for _, element in items]
        while index < len(items):
            end = _dot_run(items, boxes, index)
            if end - index < 5:
                merged.append(items[index])
                index += 1
                continue
            first, last = boxes[index], boxes[end - 1]
            whole = first.join(last)
            flat = whole.width >= whole.height
            mark, thickness = (first.width, first.height) if flat else (first.height, first.width)
            step = abs(last.x0 - first.x0 if flat else last.y0 - first.y0) / (end - index - 1)
            closed = step <= mark * 1.05
            middle = (whole.y0 + whole.y1) / 2 if flat else (whole.x0 + whole.x1) / 2
            line = LineElement(
                id="",
                x1=whole.x0 if flat else middle,
                y1=middle if flat else whole.y0,
                x2=whole.x1 if flat else middle,
                y2=middle if flat else whole.y1,
                width=thickness,
                color=_solid_color(items[index][1]) or "#000000",
                style="solid" if closed else "dotted" if mark <= 1.5 * thickness else "dashed",
                dash=None if closed else [mark, step - mark],
            )
            merged.append((items[end - 1][0], line))
            self.out.rulings.append(line)
            index = end
        self.out.items = merged

    def _drop_duplicates(self) -> None:
        """Drop exact repeats, keeping the last one because it is the one on top."""
        seen: set[str] = set()
        kept: list[tuple[float, Graphic]] = []
        for order, element in reversed(self.out.items):
            opaque = element.opacity == 1
            key = element.model_dump_json(exclude={"id"})
            if opaque and not isinstance(element, ImageElement) and key in seen:
                continue
            seen.add(key)
            kept.append((order, element))
        self.out.items = kept[::-1]


class _Dashes(NamedTuple):
    """How a stroke is interrupted: dashes and gaps in turns, and where in them the stroke begins."""

    lengths: list[float]
    offset: float

    def scaled(self, by: float) -> "_Dashes":
        return _Dashes([length * by for length in self.lengths], self.offset * by)

    def moved(self, by: float) -> "_Dashes":
        return self._replace(offset=self.offset + by)

    def nearest(self) -> list[float]:
        """The pattern alone, turned so that it begins with the dash nearest to the start."""
        index, passed = self._start()
        if index % 2:
            return self._turned(index + 1)
        return self._turned(index + 2 if passed > self.lengths[index] / 2 else index)

    def pieces(self, ends: Ends) -> Iterator[tuple[Ends, list[float] | None]]:
        """Lines that together show every dash in its place, each with its pattern or None when solid.

        The contract has no offset. A line that begins inside a dash gets the rest of this dash as a
        line of its own, and one that begins inside a gap begins with the next dash.
        """
        x1, y1, x2, y2 = ends
        length = math.hypot(x2 - x1, y2 - y1)

        def piece(low: float, high: float) -> Ends:
            low, high = low / length, high / length
            return x1 + (x2 - x1) * low, y1 + (y2 - y1) * low, x1 + (x2 - x1) * high, y1 + (y2 - y1) * high

        index, passed = self._start()
        begin = 0.0
        if index % 2 == 0 and passed:
            begin = self.lengths[index] - passed
            yield piece(0, min(begin, length)), None
            index, passed = index + 1, 0.0
        if index % 2:
            begin += self.lengths[index] - passed
            index += 1
        if begin < length:
            yield piece(begin, length), self._turned(index)

    def _start(self) -> tuple[int, float]:
        """The dash or gap at the start of the stroke, and how much of it lies before the start."""
        index, passed = 0, self.offset % sum(self.lengths)
        while index < len(self.lengths) and passed > self.lengths[index] - 0.05:
            passed -= self.lengths[index]
            index += 1
        return index % len(self.lengths), passed if passed > 0.05 else 0.0

    def _turned(self, index: int) -> list[float]:
        index %= len(self.lengths)
        return self.lengths[index:] + self.lengths[:index]


@dataclass(slots=True)
class _Paint:
    fill: tuple[str, float] | None
    """Colour and opacity."""
    stroke: tuple[str, float] | None
    width: float = 0.0
    even_odd: bool = False
    cap: float = 0.0
    """How far a line reaches beyond its ends."""
    style: str = "solid"
    dashes: _Dashes | None = None
    """In the units of the object."""

    def dash(self, scale: float) -> list[float] | None:
        return self.dashes.scaled(scale).nearest() if self.dashes else None


def _opacity(paint: tuple[str, float]) -> float:
    """PDFium counts in steps of 1/255; two decimals bring back what the file says."""
    return round(paint[1], 2)


def _scale(m: Matrix) -> float:
    return math.sqrt(abs(m[0] * m[3] - m[1] * m[2]))


def _stretch(m: Matrix, ux: float, uy: float) -> float:
    """How much more a matrix lengthens lines of one direction than on average; they get thinner by as much."""
    across = math.hypot(m[3] * ux - m[2] * uy, m[0] * uy - m[1] * ux)
    stretch = _scale(m) / across if across else 1.0
    return stretch if abs(stretch - 1) > 0.001 else 1.0


def _is_joined(index: int, lines: np.ndarray) -> bool:
    """Whether both ends of a flat line meet another line, or lie below the ends of two others.

    Each row of ``lines`` is x0, y0, x1, y1, width.
    """
    x0, y, x1, _, width = lines[index]
    others = np.delete(lines, index, axis=0)
    flat = others[:, 2] - others[:, 0] >= others[:, 3] - others[:, 1]
    level = flat & (np.abs(others[:, 1] - y) < 1)
    reach = 1 + (others[:, 4] + width) / 2
    crossing = ~flat & (others[:, 1] - reach <= y) & (y <= others[:, 3] + reach)
    for x, goes_on in (
        (x0, (others[:, 0] < x0 - 1) & (others[:, 2] >= x0 - 1)),
        (x1, (others[:, 2] > x1 + 1) & (others[:, 0] <= x1 + 1)),
    ):
        meets = (crossing & (np.abs(others[:, 0] - x) <= reach)) | (level & goes_on)
        ends = flat & ~level & (np.abs(others[:, [0, 2]] - x).min(axis=1) < 1)
        if not meets.any() and ends.sum() < 2:
            return False
    return True


def _is_simple(paths: list[SubPath], paint: _Paint) -> bool:
    """Whether every part can be drawn as its own line or rectangle without changing the picture."""
    if paint.fill and paint.stroke and paint.fill[1] != paint.stroke[1]:
        return False
    if not paint.fill:
        return all(path.is_rect() or path.is_line() for path in paths)
    if len(paths) == 1:
        return paths[0].is_rect() or paths[0].is_line()
    if len(paths) > 400 or not all(path.is_rect() for path in paths):
        return False
    boxes = sorted(bounds(path.points) for path in paths)
    for index, box in enumerate(boxes):
        for other in boxes[index + 1 :]:
            if other.x0 >= box.x1 - 0.01:
                break
            if box.meet(other).area > 0.01:
                return False
    return True


def _glyph_like(paths: list[SubPath]) -> int:
    """How many letters these outlines could be."""
    if sum(len(path.points) for path in paths) < 6:
        return 0
    count = 0
    for path in paths:
        box = bounds(path.points)
        count += 2.5 <= box.height <= 40 and box.width <= 40 and len(path.points) >= 5 and not path.is_rect()
    return count


def _read_line_style(raw: object, scale: float, paint: _Paint) -> None:
    """Read the dashes and the shape of the line ends.

    The contract only has lines with flat ends. Round and square ends make a line, and each of its
    dashes, longer by half the line width on both sides.
    """
    cap = pdfium_c.FPDFPageObj_GetLineCap(raw)
    longer = 0.0 if cap == pdfium_c.FPDF_LINECAP_BUTT else stroke_width(raw)
    lengths, offset = _dash_array(raw)
    dashes, gaps = lengths[::2], [max(gap - longer, 0.0) for gap in lengths[1::2]]
    if scale and any(gaps):
        paint.style = "dotted" if max(dashes) * scale <= max(1.5 * paint.width, 1.1) else "dashed"
        # PDFium shows a dash without a length as a tiny one.
        pairs = zip([(dash or 0.1) + longer for dash in dashes], gaps, strict=True)
        paint.dashes = _Dashes([*itertools.chain.from_iterable(pairs)], offset)
    if cap == pdfium_c.FPDF_LINECAP_PROJECTING_SQUARE or paint.dashes:
        paint.cap = longer * scale / 2


def _dash_array(raw: object) -> tuple[list[float], float]:
    """Dashes and gaps in turns, and the offset at which a stroke begins, in the units of the object."""
    count = pdfium_c.FPDFPageObj_GetDashCount(raw)
    if count <= 0:
        return [], 0.0
    values, offset = (ctypes.c_float * count)(), ctypes.c_float()
    if not pdfium_c.FPDFPageObj_GetDashArray(raw, values, count):
        return [], 0.0
    pdfium_c.FPDFPageObj_GetDashPhase(raw, offset)
    lengths = [max(value, 0.0) for value in values]
    if count % 2:
        lengths *= 2  # Dashes and gaps change places when the pattern starts again.
    return lengths[:MAX_DASHES], offset.value


def _visible_line(start: Point, end: Point, width: float, clip: Box) -> tuple[Ends, float] | None:
    """The part of a line inside ``clip``, and its visible width."""
    (x1, y1), (x2, y2) = start, end
    if not (_same(y1, y2) or _same(x1, x2)):
        cut = _cut_line(start, end, clip)
        return ((*cut[0], *cut[1]), width) if cut else None
    flat = _same(y1, y2) and not (_same(x1, x2) and abs(y2 - y1) > abs(x2 - x1))
    box, half = bounds((start, end)), width / 2
    if flat:
        box = Box(box.x0, box.y0 - half, box.x1, box.y1 + half)
    else:
        box = Box(box.x0 - half, box.y0, box.x1 + half, box.y1)
    seen = box.meet(clip)
    if seen.width < 0 or seen.height < 0:
        return None
    x, y = (seen.x0 + seen.x1) / 2, (seen.y0 + seen.y1) / 2
    if flat:
        return (seen.x0, y, seen.x1, y), seen.height
    return (x, seen.y0, x, seen.y1), seen.width


def _cut_line(start: Point, end: Point, clip: Box) -> tuple[Point, Point] | None:
    """The part of a slanted line inside ``clip``."""
    (x1, y1), (x2, y2) = start, end
    dx, dy = x2 - x1, y2 - y1
    low, high = 0.0, 1.0
    for p, q in ((-dx, x1 - clip.x0), (dx, clip.x1 - x1), (-dy, y1 - clip.y0), (dy, clip.y1 - y1)):
        if p == 0:
            if q < 0:
                return None
        elif p < 0:
            low = max(low, q / p)
        else:
            high = min(high, q / p)
    if low >= high:
        return None
    return (x1 + low * dx, y1 + low * dy), (x1 + high * dx, y1 + high * dy)


def _object_bounds(obj: PageObject, canvas: Canvas) -> Box:
    """Bounds of an object that is too large to read point by point."""
    left, bottom, right, top = (ctypes.c_float() for _ in range(4))
    if not pdfium_c.FPDFPageObj_GetBounds(obj.raw, left, bottom, right, top):
        return canvas.area
    # PDFium has already applied the object's own matrix, so only the parents' part is left.
    own = _matrix(obj.raw)
    determinant = own[0] * own[3] - own[1] * own[2]
    if determinant == 0:
        return canvas.area
    a, b, c, d, e, f = own
    inverse: Matrix = (
        d / determinant,
        -b / determinant,
        -c / determinant,
        a / determinant,
        (c * f - d * e) / determinant,
        (b * e - a * f) / determinant,
    )
    return transform_box(multiply(inverse, obj.matrix), left.value, bottom.value, right.value, top.value)


def element_box(element: Graphic) -> Box:
    if isinstance(element, LineElement):
        box = bounds(((element.x1, element.y1), (element.x2, element.y2)))
        half = element.width / 2
        if element.y1 == element.y2:
            return Box(box.x0, box.y0 - half, box.x1, box.y1 + half)
        if element.x1 == element.x2:
            return Box(box.x0 - half, box.y0, box.x1 + half, box.y1)
        return box.grow(half)
    b = element.bbox
    return Box(b.x, b.y, b.x + b.width, b.y + b.height)


def _solid_color(element: Graphic) -> str | None:
    if element.opacity < 1:
        return None
    if isinstance(element, LineElement):
        return element.color if element.style == "solid" else None
    return element.fill if isinstance(element, RectElement) and element.stroke is None else None


def _dot_run(items: list[tuple[float, Graphic]], boxes: list[Box], start: int) -> int:
    """End of the row of equal, evenly spaced small marks that begins at ``start``."""
    color, first = _solid_color(items[start][1]), boxes[start]
    if color is None or max(first.width, first.height) > 12 or min(first.width, first.height) > 3:
        return start + 1
    end, previous, step = start + 1, first, None
    while end < len(items) and _solid_color(items[end][1]) == color:
        box = boxes[end]
        if abs(box.width - first.width) > 0.1 or abs(box.height - first.height) > 0.1:
            break
        dx, dy = box.x0 - previous.x0, box.y0 - previous.y0
        if step is None:
            straight = (abs(dy) < 0.05) != (abs(dx) < 0.05)
            size = first.width if abs(dx) > abs(dy) else first.height
            if not straight or max(abs(dx), abs(dy)) > max(6 * size, 4):
                break
            step = (dx, dy)
        elif abs(dx - step[0]) > 0.15 or abs(dy - step[1]) > 0.15:
            break
        previous = box
        end += 1
    return end


def _continues(first: Box, second: Box) -> bool:
    """Whether two pictures share a whole edge."""
    slack = 0.6
    stacked = abs(first.x0 - second.x0) < slack and abs(first.x1 - second.x1) < slack
    beside = abs(first.y0 - second.y0) < slack and abs(first.y1 - second.y1) < slack
    return (stacked and min(abs(first.y1 - second.y0), abs(second.y1 - first.y0)) < slack) or (
        beside and min(abs(first.x1 - second.x0), abs(second.x1 - first.x0)) < slack
    )


def _pixel_size(raw: object) -> tuple[int, int]:
    width, height = ctypes.c_uint(), ctypes.c_uint()
    if not pdfium_c.FPDFImageObj_GetImagePixelSize(raw, width, height):
        return 1, 1
    return width.value, height.value


def _is_photo(raw: object) -> bool:
    """Whether the source was already compressed with loss, so a JPEG loses nothing more to see."""
    name = ctypes.create_string_buffer(32)
    for index in range(pdfium_c.FPDFImageObj_GetImageFilterCount(raw)):
        pdfium_c.FPDFImageObj_GetImageFilter(raw, index, name, len(name))
        if name.value in (b"DCTDecode", b"JPXDecode"):
            return True
    return False


def _is_opaque(pixels: np.ndarray) -> bool:
    alpha = pixels[..., 3]
    if min(alpha.shape) > 4:
        alpha = alpha[1:-1, 1:-1]  # An edge that falls between two pixels is half transparent.
    return bool(alpha.min() >= 250)


def picture_coverage(objects: list[PageObject], area: Box) -> float:
    """Share of the page that lies under pictures; a stretched pixel is only a background colour."""
    grid = np.zeros((60, 60), dtype=bool)
    for obj in objects:
        if obj.kind == pdfium_c.FPDF_PAGEOBJ_IMAGE and min(_pixel_size(obj.raw)) > 2:
            box = transform_box(obj.matrix, 0, 0, 1, 1).meet(obj.clip)
            if not box.empty:
                x0, x1 = round(box.x0 / area.width * 60), round(box.x1 / area.width * 60)
                y0, y1 = round(box.y0 / area.height * 60), round(box.y1 / area.height * 60)
                grid[y0:y1, x0:x1] = True
    return float(grid.mean())


def save_picture(image: Image.Image, path: Path) -> None:
    if path.suffix == ".jpg":
        image.save(path, "JPEG", quality=92, subsampling=0)
    else:
        image.save(path, "PNG", compress_level=3)
