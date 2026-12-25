"""The parts of an .xls file that xlrd skips: formulas without a result, pictures and text boxes.

An .xls sheet is a list of records (type, length, data). Drawings are an "Escher" tree that is cut
into pieces and spread over several of those records.
"""

import struct
from collections import Counter
from collections.abc import Callable, Iterator
from dataclasses import dataclass, field, replace
from typing import NamedTuple

from app.extractors.spreadsheet.model import Anchor, Drawing, Style

_BOF, _EOF, _CONTINUE = (0x0809, 0x0409, 0x0209, 0x0009), 0x000A, 0x003C
_FORMULA, _CONDITIONAL_FORMAT, _OBJECT, _TEXT_OBJECT = (0x0006, 0x0206, 0x0406), 0x01B0, 0x005D, 0x01B6
_DRAWING_GROUP, _DRAWING, _BITMAP = 0x00EB, 0x00EC, 0x007F
_FORMAT_COUNT, _FORMAT_EXTENSION, _THEME = 0x087C, 0x087D, 0x0896
_BLANK_RESULT = 3
_CHART_OBJECT = 5
_OLD_PICTURE = struct.pack("<IH", 1, 8)
"""Start of an object record in the Excel 5 form, which the xlwt library still writes."""
_EMU = 12700
_MAX_DEPTH = 12
_LINE_SHAPES = (20, 32)  # line and straight connector
_ROUNDED_BOX, _ELLIPSE = 2, 3
_GRADIENT = 6


class TrueColor(NamedTuple):
    """A colour as Excel 2007 and later adds it to an .xls file, beside the nearest palette colour."""

    kind: int
    """1 palette index, 2 red-green-blue, 3 theme index; anything else is automatic."""
    tint: float
    value: bytes


@dataclass(slots=True)
class _Shape:
    kind: int = 0
    anchor: tuple[int, ...] = ()
    child_anchor: tuple[int, int, int, int] | None = None
    group: tuple[int, int, int, int] | None = None
    """Coordinate system of the group this shape opens."""
    properties: dict[int, int] = field(default_factory=dict)
    object_type: int = -1
    flipped: bool = False
    text: str = ""
    horizontal: str = "left"
    vertical: str = "top"
    font: int = -1
    parent: "_Shape | None" = None


@dataclass(slots=True)
class SheetExtras:
    formulas: int = 0
    blank_results: list[tuple[int, int, int, bytes]] = field(default_factory=list)
    """Row, column, style index and compiled formula of formulas whose result is an empty text."""
    conditional_formats: int = 0
    shapes: list[_Shape] = field(default_factory=list)
    bitmaps: list[tuple[tuple[int, ...], bytearray]] = field(default_factory=list)
    """Anchor and data of pictures in the Excel 5 form."""
    missing: Counter[str] = field(default_factory=Counter)

    def drawings(
        self, pictures: list[bytes], font: Callable[[int], Style], color: Callable[[int], str | None]
    ) -> list[Drawing]:
        """Turn the shapes into drawings, and count those that cannot be drawn."""
        found = [
            Drawing("picture", *_corners(anchor), relative=True, image=_as_bitmap(bytes(data[8:])))
            for anchor, data in self.bitmaps
            if len(data) > 20
        ]
        for shape in self.shapes:
            if shape.object_type == _CHART_OBJECT:
                self.missing["chart"] += 1
                continue
            drawing = _to_drawing(shape, pictures, font, color)
            if drawing:
                found.append(drawing)
            elif shape.properties.get(0x0104):
                self.missing["picture"] += 1
        return found


class _TextParts:
    """Text of one shape: a header, then its characters and fonts in CONTINUE records."""

    def __init__(self, header: bytes) -> None:
        self._options, self._missing, self._fonts_missing = 0, 0, 0
        if len(header) >= 14:
            self._options = struct.unpack_from("<H", header)[0]
            self._missing, self._fonts_missing = struct.unpack_from("<HH", header, 10)
        self._text = ""
        self._font = -1

    def add(self, body: bytes) -> bool:
        """Take a record that belongs to the text; False when the text is already complete."""
        if self._missing > 0:
            part = body[1:].decode("utf-16-le" if body[:1] == b"\x01" else "latin-1", "replace")
            self._text += part[: self._missing]
            self._missing -= max(1, len(part))
            return True
        if self._fonts_missing > 0:
            if self._font < 0 and len(body) >= 4:
                self._font = struct.unpack_from("<H", body, 2)[0]
            self._fonts_missing -= max(1, len(body))
            return True
        return False

    def describe(self, shape: _Shape) -> None:
        shape.text = self._text.replace("\r\n", "\n").replace("\r", "\n").strip("\n")
        shape.font = self._font
        shape.horizontal = {2: "center", 3: "right", 4: "justify"}.get(self._options >> 1 & 7, "left")
        shape.vertical = {2: "center", 3: "bottom"}.get(self._options >> 4 & 7, "top")


def _records(data: bytes, start: int) -> Iterator[tuple[int, bytes]]:
    """Records of one substream, without the substreams of the charts inside it."""
    position, depth = start, 0
    while position + 4 <= len(data):
        kind, length = struct.unpack_from("<HH", data, position)
        body = data[position + 4 : position + 4 + length]
        position += 4 + length
        if kind in _BOF:
            depth += 1
        elif kind == _EOF:
            depth -= 1
            if depth <= 0:
                return
        elif depth == 1:
            yield kind, body


def scan_sheet(book, index: int) -> SheetExtras:
    """Walk over the records of one sheet."""
    extras = SheetExtras()
    if book.biff_version < 80:
        return extras
    drawing = bytearray()
    objects: list[int] = []
    texts: list[_TextParts] = []
    previous = 0
    for kind, body in _records(book.mem, book._sh_abs_posn[index]):
        if kind == _BITMAP or (kind == _CONTINUE and previous == _BITMAP):
            previous = _BITMAP
            if extras.bitmaps:
                extras.bitmaps[-1][1].extend(body)
            continue
        if kind == _CONTINUE:
            # A long drawing goes on here even when an object or its text came in between.
            if previous == _TEXT_OBJECT and texts[-1].add(body):
                continue
            if previous in (_DRAWING, _OBJECT, _TEXT_OBJECT):
                drawing += body
            continue
        previous = kind
        if kind in _FORMULA and len(body) >= 22:
            extras.formulas += 1
            row, column, style = struct.unpack_from("<HHH", body)
            if body[6] == _BLANK_RESULT and body[12:14] == b"\xff\xff":
                size = struct.unpack_from("<H", body, 20)[0]
                extras.blank_results.append((row, column, style, body[22 : 22 + size]))
        elif kind == _CONDITIONAL_FORMAT:
            extras.conditional_formats += 1
        elif kind == _DRAWING:
            drawing += body
        elif kind == _OBJECT and body.startswith(_OLD_PICTURE) and len(body) >= 26:
            extras.bitmaps.append((struct.unpack_from("<8H", body, 10), bytearray()))
        elif kind == _OBJECT:
            objects.append(struct.unpack_from("<H", body, 4)[0] if len(body) >= 6 else -1)
        elif kind == _TEXT_OBJECT:
            texts.append(_TextParts(body))
    extras.shapes = _read_shapes(bytes(drawing), objects, texts)
    return extras


def read_pictures(book) -> list[bytes]:
    """All pictures of the workbook in the order shapes refer to them, starting at 1."""
    if book.biff_version < 80:
        return []
    group = bytearray()
    previous = 0
    for kind, body in _records(book.mem, book.base):
        if kind == _DRAWING_GROUP or (kind == _CONTINUE and previous == _DRAWING_GROUP):
            group += body
            continue
        previous = kind
    pictures: list[bytes] = []
    try:
        for kind, _, body in _walk(bytes(group)):
            if kind == 0xF007:
                pictures.append(_picture(body))
    except (struct.error, IndexError):
        pass  # keep the pictures before the damage
    return pictures


def read_true_colors(book) -> tuple[dict[int, dict[int, list[TrueColor]]], bytes]:
    """Exact colours by style index and property number, and the theme part they refer to.

    The styles themselves only hold the nearest of 56 palette colours.
    """
    extensions: dict[int, dict[int, list[TrueColor]]] = {}
    theme, styles = b"", 0
    if book.biff_version < 80:
        return extensions, theme
    for kind, body in _records(book.mem, book.base):
        if kind == _FORMAT_COUNT and len(body) >= 16:
            styles = struct.unpack_from("<H", body, 14)[0]
        elif kind == _FORMAT_EXTENSION and len(body) >= 20:
            extensions[struct.unpack_from("<H", body, 14)[0]] = _extension(body)
        elif kind == _THEME:
            theme = body[16:]
    # A program that does not know these records may have changed the styles they belong to.
    return (extensions if styles == len(book.xf_list) else {}), theme


def _extension(body: bytes) -> dict[int, list[TrueColor]]:
    found: dict[int, list[TrueColor]] = {}
    position = 20
    while position + 4 <= len(body):
        number, length = struct.unpack_from("<HH", body, position)
        content = body[position + 4 : position + length]
        if number == _GRADIENT:
            stops = range(48, len(content) - 21, 22)
            found[number] = [
                TrueColor(
                    struct.unpack_from("<H", content, stop)[0],
                    struct.unpack_from("<d", content, stop + 14)[0],
                    content[stop + 2 : stop + 6],
                )
                for stop in stops
            ]
        elif len(content) >= 8:
            kind, tint = struct.unpack_from("<Hh", content)
            found[number] = [TrueColor(kind, tint / 32767, content[4:8])]
        position += max(4, length)
    return found


def _escher(data: bytes) -> Iterator[tuple[int, int, bytes, bool]]:
    """Type, instance and body of the drawing records at one level, and whether each is a container."""
    position = 0
    while position + 8 <= len(data):
        options, kind, length = struct.unpack_from("<HHI", data, position)
        yield kind, options >> 4, data[position + 8 : position + 8 + length], options & 0xF == 0xF
        position += 8 + length


def _walk(data: bytes, depth: int = 0) -> Iterator[tuple[int, int, bytes]]:
    for kind, instance, body, container in _escher(data):
        yield kind, instance, body
        if container and depth < _MAX_DEPTH:
            yield from _walk(body, depth + 1)


def _picture(body: bytes) -> bytes:
    """Bytes of the picture inside a picture store entry; empty for kinds a browser cannot show."""
    start = 36 + body[33]
    if start + 8 > len(body):
        return b""
    options, kind, length = struct.unpack_from("<HHI", body, start)
    data = body[start + 8 : start + 8 + length]
    if kind not in (0xF01D, 0xF01E, 0xF01F, 0xF029, 0xF02A):
        return b""
    data = data[33 if (options >> 4) & 1 else 17 :]
    return _as_bitmap(data) if kind == 0xF01F else data


def _as_bitmap(data: bytes) -> bytes:
    """A .bmp file from bitmap data that lacks the file header."""
    header = struct.unpack_from("<I", data)[0]
    if header == 12:  # the oldest form: three bytes for each colour of the palette
        depth, colors, entry = struct.unpack_from("<H", data, 10)[0], 0, 3
    else:
        depth, colors, entry = struct.unpack_from("<H", data, 14)[0], struct.unpack_from("<I", data, 32)[0], 4
    palette = entry * (colors or (1 << depth if depth <= 8 else 0))
    return b"BM" + struct.pack("<IHHI", 14 + len(data), 0, 0, 14 + header + palette) + data


def _corners(anchor: tuple[int, ...]) -> tuple[Anchor, Anchor]:
    """Start and end of an anchor; offsets are parts of the column width and row height."""
    column1, dx1, row1, dy1, column2, dx2, row2, dy2 = anchor
    return (
        Anchor(row1 + 1, column1 + 1, dx1 / 1024, dy1 / 256),
        Anchor(row2 + 1, column2 + 1, dx2 / 1024, dy2 / 256),
    )


def _read_shapes(data: bytes, objects: list[int], texts: list[_TextParts]) -> list[_Shape]:
    """Shapes in file order. Object and text records follow in the same order as the shapes."""
    shapes: list[_Shape] = []
    next_object, next_text = iter(objects), iter(texts)

    def read_group(body: bytes, parent: _Shape | None, depth: int) -> None:
        leader: _Shape | None = None
        for kind, _, content, _ in _escher(body):
            if kind == 0xF003 and depth < _MAX_DEPTH:
                read_group(content, leader, depth + 1)
            elif kind == 0xF004:
                shape = read_shape(content, leader or parent)
                if leader is None:
                    leader = shape
                else:
                    shapes.append(shape)

    def read_shape(body: bytes, parent: _Shape | None) -> _Shape:
        shape = _Shape(parent=parent)
        for kind, instance, content, _ in _escher(body):
            if kind == 0xF00A:
                shape.kind = instance
                flags = struct.unpack_from("<I", content, 4)[0] if len(content) >= 8 else 0
                shape.flipped = (flags >> 6 & 1) != (flags >> 7 & 1)
            elif kind == 0xF009 and len(content) >= 16:
                shape.group = struct.unpack_from("<4i", content)
            elif kind == 0xF00B:
                for number in range(min(instance, len(content) // 6)):
                    key, value = struct.unpack_from("<HI", content, number * 6)
                    shape.properties[key & 0x3FFF] = value
            elif kind == 0xF010 and len(content) >= 18:
                shape.anchor = struct.unpack_from("<9H", content)[1:]
            elif kind == 0xF00F and len(content) >= 16:
                shape.child_anchor = struct.unpack_from("<4i", content)
            elif kind == 0xF011:
                shape.object_type = next(next_object, -1)
            elif kind == 0xF00D and (text := next(next_text, None)):
                text.describe(shape)
        return shape

    for kind, _, body, _ in _escher(data):
        if kind == 0xF002:
            for inner, _, content, _ in _escher(body):
                if inner == 0xF003:
                    read_group(content, None, 0)
    return shapes


def _to_drawing(
    shape: _Shape,
    pictures: list[bytes],
    font: Callable[[int], Style],
    color: Callable[[int], str | None],
) -> Drawing | None:
    placed = _placement(shape)
    if placed is None:
        return None
    anchor, box = placed
    drawing = Drawing("shape", *_corners(anchor), box=box, relative=True)
    properties = shape.properties
    index = properties.get(0x0104, 0)
    if index:
        if not 0 < index <= len(pictures) or not pictures[index - 1]:
            return None
        drawing.kind, drawing.image = "picture", pictures[index - 1]
        drawing.crop = tuple(  # top, bottom, left, right are stored as 16.16 fractions
            max(0.0, min(0.95, _signed(properties.get(key, 0)) / 65536))
            for key in (0x0102, 0x0100, 0x0103, 0x0101)
        )
        return drawing
    if shape.object_type not in (-1, 0, 1, 2, 3, 6, 30):  # buttons, comments, filter arrows, ...
        return None
    if properties.get(0x03BF, 0) & 0x0002:  # hidden
        return None
    line_flags, fill_flags = properties.get(0x01FF, 0), properties.get(0x01BF, 0)
    if not (line_flags >> 19 & 1 and not line_flags >> 3 & 1):
        drawing.stroke = _shape_color(properties.get(0x01C0, 0), color)
        drawing.stroke_width = min(50.0, properties.get(0x01CB, 9525) / _EMU)
    if shape.kind in _LINE_SHAPES:
        drawing.kind, drawing.flipped = "line", shape.flipped
        return drawing if drawing.stroke else None
    if not (fill_flags >> 20 & 1 and not fill_flags >> 4 & 1):
        drawing.fill = _shape_color(properties.get(0x0181, 0xFFFFFF), color)
    drawing.ellipse = shape.kind == _ELLIPSE
    drawing.radius = 0.17 if shape.kind == _ROUNDED_BOX else 0.0
    drawing.text = shape.text
    drawing.style = replace(font(shape.font), wrap=True, vertical=shape.vertical, horizontal=shape.horizontal)
    return drawing if drawing.text or drawing.fill or drawing.stroke else None


def _placement(shape: _Shape) -> tuple[tuple[int, ...], tuple[float, float, float, float]] | None:
    """Cell anchor and the part of it that the shape covers; group members are placed in the group."""
    if shape.anchor:
        return shape.anchor, (0.0, 0.0, 1.0, 1.0)
    group = shape.parent
    if group is None or group.group is None or shape.child_anchor is None:
        return None
    outer = _placement(group)
    if outer is None:
        return None
    anchor, (left, top, right, bottom) = outer
    x1, y1, x2, y2 = group.group
    width, height = (right - left) / ((x2 - x1) or 1), (bottom - top) / ((y2 - y1) or 1)
    inner = shape.child_anchor
    return anchor, (
        left + (inner[0] - x1) * width,
        top + (inner[1] - y1) * height,
        left + (inner[2] - x1) * width,
        top + (inner[3] - y1) * height,
    )


def _signed(value: int) -> int:
    return value - (1 << 32) if value >= 1 << 31 else value


def _shape_color(value: int, color: Callable[[int], str | None]) -> str:
    if value >> 24 & 0x08:  # an index into the palette
        index = value & 0xFFFF
        return color(index) or ("#ffffff" if index == 65 else "#000000")
    return f"#{value & 0xFF:02x}{value >> 8 & 0xFF:02x}{value >> 16 & 0xFF:02x}"
