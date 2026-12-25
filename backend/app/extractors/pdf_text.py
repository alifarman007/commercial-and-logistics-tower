"""Exact text of a PDF page: characters, runs, paragraphs and reading order.

PDFium's text page gives every character with its position. This module groups the characters into
runs that can be drawn and copied on their own. It never guesses a character: what cannot be read
is reported, so that the caller can show a picture of it or hand the page to the AI model.
"""

import ctypes
import itertools
import math
import re
import unicodedata
from bisect import bisect, bisect_left
from collections import Counter, defaultdict
from collections.abc import Callable, Iterable, Sequence
from dataclasses import dataclass, field, replace
from functools import cached_property
from statistics import median
from typing import NamedTuple

import cv2
import numpy as np
import pypdfium2.raw as pdfium_c

from app.export.fonts import font_category, text_width
from app.extractors.pdf_graphics import (
    Box,
    BoxIndex,
    Canvas,
    PageObject,
    address,
    apply,
    combine_alpha,
    fill_color,
    inside,
    join_all,
    stroke_color,
    stroke_width,
    transform_boxes,
)
from app.schemas.layout import LineElement, TextElement, TextStyle

COMPLEX_SCRIPT = re.compile(
    "[\u0900-\u0dff\u0e00-\u0eff\u0f00-\u0fff\u1000-\u109f\u1780-\u17ff\u1cd0-\u1cff"
    "\ua8e0-\ua8ff\ua9e0-\ua9ff\uaa60-\uaa7f\u200c\u200d]"
)
"""Scripts whose glyphs are drawn in another order than the characters are typed."""
_JOINED = re.compile(f"[\u0600-\u08ff\u1800-\u18af\ufb50-\ufdff\ufe70-\ufefc]|{COMPLEX_SCRIPT.pattern}")
"""Scripts that join or stack their letters."""
_LEGACY_BANGLA = re.compile(r"MJ(?=$|[^A-Za-z])|[Ss]utonny|SUTONNY|[Bb]ijoy|BIJOY")

_AMOUNT = re.compile(r"[-+(]?[$€£¥৳]?(\d+(,\d{2,3})*\.\d{2,4}|\d+(\.\d{3})*,\d{2})[-)%]?")
_CURRENCY = re.compile(
    r"(US|HK|S|A|C)?\$|[€£¥৳₹]|Tk\.?|Rs\.?|"
    "AED|AUD|BDT|BHD|CAD|CHF|CNY|DKK|EGP|EUR|GBP|HKD|IDR|INR|JPY|KRW|KWD|LKR|MMK|MYR|NOK|NPR|NZD|OMR|"
    "PHP|PKR|QAR|RMB|SAR|SEK|SGD|THB|TRY|TWD|USD|VND|ZAR"
)

_LIGATURES = {"ﬀ": "ff", "ﬁ": "fi", "ﬂ": "fl", "ﬃ": "ffi", "ﬄ": "ffl", "ﬅ": "st", "ﬆ": "st"}
_DROPPED = {"\u200b", "\u2060", "\ufeff", "\u200e", "\u200f"}
# Wingdings and Symbol glyphs that business documents use as bullets, ticks and boxes.
_WINGDINGS = {
    0x6C: "●", 0x6D: "❍", 0x6E: "■", 0x6F: "□", 0x70: "❐", 0x71: "❑", 0x72: "❒", 0x74: "⧫", 0x75: "◆",
    0x76: "❖", 0x77: "⬥", 0x9F: "•", 0xA0: "▪", 0xA1: "○", 0xA7: "▪", 0xA8: "◻", 0xAB: "★", 0xD8: "➢",
    0xDF: "←", 0xE0: "→", 0xE1: "↑", 0xE2: "↓", 0xE8: "➔", 0xF0: "⇨", 0xFB: "✗", 0xFC: "✓", 0xFD: "☒",
    0xFE: "☑", 0x28: "☎", 0x2A: "✉", 0x46: "☞", 0x4A: "☺", 0x51: "✈", 0x20: " ",
}  # fmt: skip
_WINGDINGS_2 = {
    0x20: " ", 0x4F: "✗", 0x50: "✓", 0x51: "☒", 0x52: "☑", 0x53: "☒", 0x54: "☒", 0x55: "⊗", 0x56: "⊗",
    0x57: "⊘", 0x58: "⊘", 0x95: "·", 0x96: "•", 0x97: "●", 0x98: "●", 0x99: "○", 0x9A: "○", 0x9F: "▪",
    0xA0: "▪", 0xA1: "■", 0xA2: "■", 0xA3: "□", 0xAE: "◆", 0xAF: "◇", 0xBE: "■", 0xBF: "◆", 0xCD: "×",
    0xCE: "×", 0xCF: "×", 0xEA: "★",
}  # fmt: skip
_WINGDINGS_3 = {
    0x20: " ", 0x21: "←", 0x22: "→", 0x23: "↑", 0x24: "↓", 0x25: "↖", 0x26: "↗", 0x27: "↙", 0x28: "↘",
    0x31: "↔", 0x32: "↕", 0x66: "←", 0x67: "→", 0x68: "↑", 0x69: "↓", 0x6A: "↖", 0x6B: "↗", 0x6C: "↙",
    0x6D: "↘", 0x6E: "↔", 0x6F: "↕", 0x70: "▲", 0x71: "▼", 0x72: "△", 0x73: "▽", 0x74: "◀", 0x75: "▶",
    0x76: "◁", 0x77: "▷", 0x81: "▲", 0x82: "▼", 0x83: "◀", 0x84: "▶", 0x86: "➤",
}  # fmt: skip
_WEBDINGS = {
    0x20: " ", 0x33: "◀", 0x34: "▶", 0x35: "▲", 0x36: "▼", 0x3C: "■", 0x3D: "●", 0x61: "✓", 0x63: "□",
    0x67: "■", 0x69: "ℹ", 0x6E: "●", 0x72: "✗", 0x78: "⊘", 0xC5: "✆", 0xC9: "☎",
}  # fmt: skip
_SYMBOL_FONTS = {
    "wingdings": _WINGDINGS, "wingdings2": _WINGDINGS_2, "wingdings3": _WINGDINGS_3, "webdings": _WEBDINGS,
}  # fmt: skip
_SYMBOL = {
    0xB7: "•", 0xB0: "°", 0xB1: "±", 0xB4: "×", 0xB8: "÷", 0xA3: "≤", 0xB3: "≥", 0xB9: "≠", 0xBB: "≈",
    0xAE: "→", 0xAC: "←", 0xAD: "↑", 0xAF: "↓", 0xD2: "®", 0xD3: "©", 0xD4: "™", 0xA5: "∞", 0x6D: "μ",
    0x57: "Ω", 0x44: "Δ", 0x53: "Σ", 0x20: " ",
}  # fmt: skip


_BARCODE_FONT = re.compile(
    r"bar ?code|3 ?of ?9|2 ?of ?5|(?<![a-z])code ?(?:39|93|128)|idautomation|interleaved|codabar|plessey"
    r"|postnet|pdf ?417|data ?matrix|(?<![a-z])ean ?(?:8|13)|(?<![a-z])upc ?[ae]?(?![a-z])"
    r"|^c(?:39|128)(?:hr)?p\d",
    re.IGNORECASE,
)
"""Names of barcode fonts. Letters before "upc" are excluded for the sake of Thai fonts such as AngsanaUPC."""

_NO_CHARACTER = 0xFFFF
_SPACE_WIDTHS = {
    "aptos": 0.203, "aptos narrow": 0.187, "arial narrow": 0.228, "bookman old style": 0.32, "calibri": 0.226,
    "cambria": 0.22, "candara": 0.217, "century schoolbook": 0.278, "consolas": 0.55, "corbel": 0.2,
    "georgia": 0.241, "lucida sans unicode": 0.316, "open sans": 0.26, "roboto": 0.247, "tahoma": 0.313,
    "trebuchet ms": 0.301, "verdana": 0.352,
}  # fmt: skip
"""Width of a space where it differs from other fonts of the same category."""


@dataclass(slots=True)
class FontInfo:
    family: str | None
    category: str
    bold: bool
    italic: bool
    ascent: float
    descent: float
    """Share of the font size above and below the baseline, both positive."""
    symbols: dict[int, str] | None
    legacy: bool
    space: float
    """Width of a space in shares of the font size."""
    unit: float = 1.0
    """Font size on paper for a stated size of 1; only bitmap fonts differ, whose glyphs have any scale."""
    barcode: bool = False
    """The letters are drawn as bars."""


@dataclass(slots=True)
class TextObject:
    """What all characters of one PDF text object have in common."""

    source: PageObject
    order: int
    font_raw: object
    font: FontInfo
    size: float
    """Font size on the page."""
    glyph_scale: float
    """From the font's own units to widths on the page."""
    tf: float
    dx: float
    dy: float
    """Writing direction on the page."""
    color: str
    alpha: float
    bold: bool
    hidden: bool
    square: bool
    """Neither turned nor slanted by its matrix, so boxes on the page tell the width of a glyph."""

    @property
    def angle(self) -> float:
        return math.degrees(math.atan2(self.dy, self.dx))

    @property
    def width_of_space(self) -> float:
        return self.font.space * self.tf * self.glyph_scale


@dataclass(slots=True)
class Char:
    text: str | None
    """None when the file does not say which character this glyph is."""
    x: float
    y: float
    width: float
    box: Box
    obj: TextObject
    space_before: bool = False
    start: float = field(init=False)
    """Position along the writing direction."""
    level: float = field(init=False)
    """Position of the baseline, measured across the writing direction."""
    blank: bool = field(init=False)

    def __post_init__(self) -> None:
        self.start = self.x * self.obj.dx + self.y * self.obj.dy
        self.level = self.y * self.obj.dx - self.x * self.obj.dy
        self.blank = self.text is not None and not self.text.strip()

    @property
    def end(self) -> float:
        return self.start + self.width

    def set_text(self, text: str) -> None:
        self.text = text
        self.blank = not text.strip()


@dataclass
class Run:
    """Characters that become one text element."""

    chars: list[Char]
    """In the order in which they stand on the line, without spaces."""
    text: str
    order: float
    spaces: list[int]
    """How many spaces are typed before each character."""
    space: float
    """Width of a space in the font of the run."""
    spacing: float
    """Rough extra space between the letters, in shares of the font size."""
    box: Box
    """Bounds on the page, after rotation."""
    block: str = ""

    @cached_property
    def obj(self) -> TextObject:
        return _main_object(self.chars)

    @cached_property
    def start(self) -> float:
        return min(c.start for c in self.chars)

    @cached_property
    def end(self) -> float:
        return max(c.end for c in self.chars)

    @cached_property
    def core(self) -> Box:
        """The inside of the box; a line may touch the edge of a text without crossing it."""
        return self.box.grow(-0.2 * min(self.box.width, self.box.height))


class _Glyph(NamedTuple):
    text: str | None
    obj: TextObject
    listed: float
    """Advance width according to the font."""
    space_before: bool


class TextReader:
    """Reads the characters of one page."""

    def __init__(self, canvas: Canvas) -> None:
        self.canvas = canvas
        self._sources = {
            address(obj.raw): obj for obj in canvas.objects if obj.kind == pdfium_c.FPDF_PAGEOBJ_TEXT
        }
        self._objects: dict[int, TextObject | None] = {}
        self._fonts: dict[tuple[int, bool], FontInfo] = {}
        self._widths: dict[tuple[int, int, bool], float] = {}
        self._characters: dict[tuple[int, int, bool], str | None] = {}

    def read(self) -> list[Char]:
        page = self.canvas.page.get_textpage()
        try:
            self._measure_bitmap_fonts(page)
            chars = self._read_chars(page)
            _name_thickened_copies(chars)
            chars = self._add_lost_spaces(_straighten(chars))
            self._find_overprinted()
        finally:
            page.close()
        return _drop_overprints(chars)

    def _measure_bitmap_fonts(self, page: object) -> None:
        """Take the size of fonts whose stated size says nothing from the ink of their capitals and digits.

        The glyphs of a Type 3 font, which has no name, are often drawn at full size or in the dots of
        a printer while the font size is 1.
        """
        nominal: dict[int, tuple[object, float, bool]] = {}
        for key, source in self._sources.items():
            obj = self._describe(source.raw, source)
            if (
                obj
                and obj.font.family is None
                and not _font_string(pdfium_c.FPDFFont_GetBaseFontName, obj.font_raw)
            ):
                nominal[key] = (obj.font_raw, obj.size, abs(obj.dx) > 0.9)
        if not nominal:
            return
        heights: dict[int, list[tuple[bool, float]]] = defaultdict(list)
        sides = [ctypes.c_double() for _ in range(4)]
        for index in range(max(pdfium_c.FPDFText_CountChars(page.raw), 0)):
            raw = pdfium_c.FPDFText_GetTextObject(page.raw, index)
            if not raw or (key := address(raw)) not in nominal:
                continue
            font_raw, size, level = nominal[key]
            pdfium_c.FPDFText_GetCharBox(page.raw, index, *sides)
            left, right, bottom, top = (side.value for side in sides)
            x0, y0, x1, y1 = transform_boxes(
                self.canvas.to_page, np.array([[left], [bottom], [right], [top]])
            )
            height = float((y1 - y0 if level else x1 - x0)[0])
            if height > 0:
                char = chr(pdfium_c.FPDFText_GetUnicode(page.raw, index))
                tall = char.isascii() and (char.isupper() or char.isdigit())
                heights[address(font_raw)].append((tall, height / size))
        for key, measured in heights.items():
            unit = median([h for tall, h in measured if tall] or [h for _, h in measured]) / 0.72
            if unit > 2:
                for slanted in (False, True):
                    if font := self._fonts.get((key, slanted)):
                        font.unit = unit

    def _read_chars(self, page: object) -> list[Char]:
        glyphs, numbers = self._read_glyphs(page)
        chars: list[Char] = []
        space = False
        for glyph, (x, y, *sides, width, cell_end) in zip(glyphs, self._places(glyphs, numbers), strict=True):
            text, obj, box = glyph.text, glyph.obj, Box(*sides)
            space = space or glyph.space_before
            if not math.isfinite(sum((x, y, *sides))):
                continue
            if text is None and box.width <= 0:
                text = " "  # It prints nothing and only moves the next glyph.
            if chars and chars[-1].obj is obj and chars[-1].text and text:
                last = chars[-1]
                if abs(last.x - x) < 0.01 and abs(last.y - y) < 0.01:
                    # One glyph that stands for several letters, such as "ffi".
                    last.set_text(text + last.text if _typed_before(text, box, last) else last.text + text)
                    last.width = max(last.width, cell_end - last.start)
                    last.box = last.box.join(box)
                    continue
            chars.append(Char(text, x, y, width, box, obj, space))
            space = False
        return chars

    def _read_glyphs(self, page: object) -> tuple[list[_Glyph], list[tuple[float, ...]]]:
        """Ask PDFium about every glyph. The numbers are its origin and the sides of its ink and its cell."""
        glyphs: list[_Glyph] = []
        numbers: list[tuple[float, ...]] = []
        x, y = ctypes.c_double(), ctypes.c_double()
        left, right, bottom, top = (ctypes.c_double() for _ in range(4))
        cell = pdfium_c.FS_RECTF()
        space = False
        high: int | None = None
        raw_page = page.raw
        for index in range(max(pdfium_c.FPDFText_CountChars(raw_page), 0)):
            code = pdfium_c.FPDFText_GetUnicode(raw_page, index)
            raw = pdfium_c.FPDFText_GetTextObject(raw_page, index)
            if not raw or (code <= 0x20 and pdfium_c.FPDFText_IsGenerated(raw_page, index) == 1):
                # Not in the file: PDFium read a gap as a space or a line end.
                space = space or code == 0x20
                continue
            if 0xD800 <= code < 0xDC00:
                high = code
                continue
            if 0xDC00 <= code < 0xE000 and high is not None:
                code = 0x10000 + ((high - 0xD800) << 10) + (code - 0xDC00)
            high = None
            obj = self._object(raw)
            if obj is None or obj.hidden:
                continue
            failed = pdfium_c.FPDFText_HasUnicodeMapError(raw_page, index) == 1
            text = self._character(code, obj.font, failed)
            if text == "":
                continue
            pdfium_c.FPDFText_GetCharOrigin(raw_page, index, x, y)
            pdfium_c.FPDFText_GetCharBox(raw_page, index, left, right, bottom, top)
            # The cell of slanted text is unknown.
            known = obj.square and pdfium_c.FPDFText_GetLooseCharBox(raw_page, index, cell)
            around = (cell.left, cell.bottom, cell.right, cell.top) if known else (math.nan,) * 4
            glyphs.append(_Glyph(text, obj, self._listed_width(obj, code), space))
            numbers.append((x.value, y.value, left.value, bottom.value, right.value, top.value, *around))
            space = False
        return glyphs, numbers

    def _places(self, glyphs: list[_Glyph], numbers: list[tuple[float, ...]]) -> list[list[float]]:
        """Place on the upright page: x, y, the four sides of the ink, advance width, end of the cell.

        The font lists widths per character, but two glyphs can share a character (small capitals,
        old-style digits). The cell PDFium keeps for the glyph then tells the true width, unless
        the ink sticks out of it, as in "f".
        """
        if not glyphs:
            return []
        table = np.array(numbers).T
        x, y = apply(self.canvas.to_page, table[0], table[1])
        ink = transform_boxes(self.canvas.to_page, table[2:6])
        cells = transform_boxes(self.canvas.to_page, table[6:])
        dx, dy, size, listed = np.array([(g.obj.dx, g.obj.dy, g.obj.size, g.listed) for g in glyphs]).T

        def end_of(box: np.ndarray) -> np.ndarray:
            return np.maximum(box[0] * dx, box[2] * dx) + np.maximum(box[1] * dy, box[3] * dy)

        start = x * dx + y * dy
        cell_end = np.nan_to_num(end_of(cells), nan=-np.inf)
        cell = np.maximum(cell_end - start, 0)
        by_font = (listed > 0) & (listed <= cell + 0.02 * size) & (end_of(ink) - start > cell - 0.002 * size)
        width = np.where(by_font | (cell == 0), listed, cell)
        return np.vstack([x, y, ink, width, cell_end]).T.tolist()

    def _add_lost_spaces(self, chars: list[Char]) -> list[Char]:
        """Put back the spaces that are text objects of their own, which PDFium leaves out."""
        spaces = []
        for key, source in self._sources.items():
            if key not in self._objects and _object_bounds(source).area == 0:
                obj = self._describe(source.raw, source)
                if obj and not obj.hidden:
                    x, y = apply(source.matrix, 0, 0)
                    spaces.append(Char(" ", x, y, obj.width_of_space, Box(x, y, x, y), obj))
        if not spaces:
            return chars
        spaces.sort(key=lambda char: char.obj.order)
        orders = [char.obj.order for char in spaces]
        result = chars[:1]
        for before, char in itertools.pairwise(chars):
            if before.obj is not char.obj:
                slack = 0.1 * char.obj.size
                low, high = min(before.start, char.start) - slack, max(before.start, char.start) + slack
                between = spaces[bisect(orders, before.obj.order) : bisect(orders, char.obj.order)]
                result += [c for c in between if low < c.start < high and abs(c.level - char.level) < slack]
            result.append(char)
        return result

    def _character(self, code: int, font: FontInfo, failed: bool) -> str | None:
        key = (id(font), code, failed)
        if key not in self._characters:
            self._characters[key] = _character(code, font, failed)
        return self._characters[key]

    def _listed_width(self, obj: TextObject, code: int) -> float:
        key = (id(obj.font), code, obj.square)
        if key not in self._widths:
            width = _glyph_width(obj.font_raw, code)
            if obj.font.symbols and obj.square and width == _glyph_width(obj.font_raw, _NO_CHARACTER):
                width = 0.0  # The font does not list this sign. Its cell tells how wide it is.
            self._widths[key] = width
        return self._widths[key] * obj.tf / obj.font.unit * obj.glyph_scale

    def _object(self, raw: object) -> TextObject | None:
        key = address(raw)
        if key not in self._objects:
            self._objects[key] = self._describe(raw, self._sources.get(key))
        return self._objects[key]

    def _describe(self, raw: object, source: PageObject | None) -> TextObject | None:
        font_raw = pdfium_c.FPDFTextObj_GetFont(raw)
        size = ctypes.c_float()
        if source is None or not font_raw or not pdfium_c.FPDFTextObj_GetFontSize(raw, size):
            return None
        a, b, c, d, _, _ = source.matrix
        across = math.hypot(a, b)
        tf = size.value
        if not across or not tf:
            return None
        up = abs(a * d - b * c) / across
        sign = 1 if tf > 0 else -1
        mode = pdfium_c.FPDFTextObj_GetTextRenderMode(raw)
        paint = stroke_color(raw) if mode in (1, 5) else fill_color(raw)
        color, alpha = paint or ("#000000", 1.0)
        alpha = combine_alpha(source.alpha, alpha)
        # Programs slant the letters of a font that has no italic face by 11 to 20 degrees. In a mirror
        # they would lean the other way.
        leaning = (a * c + b * d) / (across * up) if a * d - b * c < 0 else 0.0
        font = self._font(font_raw, slanted=0.15 < leaning < 0.45)
        tf *= font.unit
        outline = stroke_color(raw) if mode in (2, 6) else None
        thick = (
            outline is not None and outline[0] == color and stroke_width(raw) * across > 0.01 * abs(tf) * up
        )
        return TextObject(
            source=source,
            order=source.order,
            font_raw=font_raw,
            font=font,
            size=abs(tf) * up,
            glyph_scale=across,
            tf=abs(tf),
            dx=a / across * sign,
            dy=b / across * sign,
            color=color,
            alpha=alpha,
            bold=font.bold or thick,
            hidden=mode in (3, 7) or alpha == 0 or abs(tf) * up < 0.3,
            square=max(abs(a), abs(b)) > 0.9999 * across and abs(a * c + b * d) < 0.001 * across * up,
        )

    def _font(self, raw: object, *, slanted: bool = False) -> FontInfo:
        key = (address(raw), slanted)
        if key not in self._fonts:
            font = self._font(raw) if slanted else _font_info(raw)
            self._fonts[key] = replace(font, italic=True) if slanted and not font.italic else font
        return self._fonts[key]

    def _find_overprinted(self) -> None:
        """Mark text as bold when it was printed twice with a tiny shift.

        PDFium leaves the second copy out of the text page, so it only shows up as a text object
        that no character belongs to.
        """
        spare = [
            box
            for key, source in self._sources.items()
            if self._objects.get(key) is None
            and pdfium_c.FPDFTextObj_GetTextRenderMode(source.raw) not in (3, 7)
            and not (box := _object_bounds(source)).empty
        ]
        if not spare:
            return
        shown: dict[int, list[tuple[Box, TextObject]]] = defaultdict(list)
        for key, source in self._sources.items():
            known = self._objects.get(key)
            if known is not None and not known.hidden:
                box = _object_bounds(source)
                shown[round(box.width)].append((box, known))
        for box in spare[:2000]:
            for width in (round(box.width) - 1, round(box.width), round(box.width) + 1):
                for other, obj in shown.get(width, ()):
                    shift = max(abs(box.x0 - other.x0), abs(box.y0 - other.y0))
                    same = abs(box.width - other.width) < 0.1 and abs(box.height - other.height) < 0.1
                    if same and 0.01 < shift < 0.08 * obj.tf:
                        obj.bold = True


def _name_thickened_copies(chars: list[Char]) -> None:
    """Find the font behind letters that a browser made bold itself, for lack of a bold face.

    Such letters come in fonts without a name. They keep the advance width of the original, while
    their ink grows by the same small amount in every direction.
    """
    shapes: dict[int, dict[str, tuple[float, float, float]]] = defaultdict(dict)
    fonts: dict[int, FontInfo] = {}
    objects: dict[int, dict[int, TextObject]] = defaultdict(dict)
    for char in chars:
        obj = char.obj
        fonts[id(obj.font)] = obj.font
        objects[id(obj.font)][id(obj)] = obj
        if char.text and not char.blank and obj.square and abs(obj.dx) > 0.9 and char.box.area:
            shape = (char.width / obj.size, char.box.width / obj.size, char.box.height / obj.size)
            shapes[id(obj.font)].setdefault(char.text, shape)
    originals = [key for key, font in fonts.items() if font.family and not font.bold and not font.symbols]
    nameless = {key for key, font in fonts.items() if font.family is None}
    alike: dict[int, tuple[int, int]] = {}
    other: set[int] = set()
    for key in nameless:
        for original in originals:
            shared = shapes[key].keys() & shapes[original].keys()
            if not all(_is_thickened(shapes[key][text], shapes[original][text]) for text in shared):
                other.add(key)
            elif len(shared) > alike.get(key, (0, 0))[0]:
                alike[key] = len(shared), original
    # One letter can agree by chance, unless the page has such a copy of the same font anyway.
    sure = {original for count, original in alike.values() if count > 1}
    found = {key: fonts[original] for key, (_, original) in alike.items() if original in sure}
    # One font can be spread over several nameless ones, such as one for its capitals. Words join them.
    words = {
        pair
        for before, char in itertools.pairwise(chars if found else [])
        if before.obj.font is not char.obj.font and _in_one_word(before, char)
        for pair in ((id(before.obj.font), id(char.obj.font)), (id(char.obj.font), id(before.obj.font)))
    }
    waiting = list(found)
    while waiting:
        key = waiting.pop()
        for first, second in words:
            if first == key and second in nameless - other - found.keys():
                found[second] = found[key]
                waiting.append(second)
    for key, original in found.items():
        font = fonts[key]
        font.family, font.category, font.bold = original.family, original.category, True
        font.ascent, font.descent, font.space = original.ascent, original.descent, original.space
        for obj in objects[key].values():
            obj.bold = True


def _in_one_word(first: Char, second: Char) -> bool:
    size = first.obj.size
    return (
        (first.text or "").isalnum()
        and (second.text or "").isalnum()
        and abs(size - second.obj.size) < 0.01 * size
        and abs(first.level - second.level) < 0.01 * size
        and abs(second.start - first.end) < 0.1 * size
    )


def _is_thickened(copy: tuple[float, float, float], original: tuple[float, float, float]) -> bool:
    advance, wider, higher = (a - b for a, b in zip(copy, original, strict=True))
    return abs(advance) < 0.003 and 0.01 < wider < 0.08 and 0.01 < higher < 0.08


def _straighten(chars: list[Char]) -> list[Char]:
    """Put upside-down text back into the order of the file.

    PDFium takes it for right-to-left text and mixes up some of its letters.
    """
    turned = [char for char in chars if char.obj.dx < -0.9]
    ordered = iter(sorted(turned, key=lambda char: (char.obj.order, char.start)))
    return [next(ordered) if char.obj.dx < -0.9 else char for char in chars]


def _object_bounds(obj: PageObject) -> Box:
    left, bottom, right, top = (ctypes.c_float() for _ in range(4))
    pdfium_c.FPDFPageObj_GetBounds(obj.raw, left, bottom, right, top)
    return Box(left.value, bottom.value, right.value, top.value)


def _typed_before(text: str, box: Box, last: Char) -> bool:
    """Whether a right-to-left letter comes before the letter that PDFium lists first for one glyph."""
    if not _is_right_to_left(text):
        return False
    # The letters lam and alef share a glyph that is only ever typed in this order.
    on_the_right = box.x0 > (last.box.x0 + last.box.x1) / 2 - 0.1 * box.width
    return on_the_right or (text == "\u0644" and last.text in ("\u0627", "\u0622", "\u0623", "\u0625"))


def _extent(box: Box, obj: TextObject) -> tuple[float, float]:
    """Range of a box along the writing direction."""
    across, down = (box.x0 * obj.dx, box.x1 * obj.dx), (box.y0 * obj.dy, box.y1 * obj.dy)
    return min(across) + min(down), max(across) + max(down)


def _character(code: int, font: FontInfo, failed: bool) -> str | None:
    """The text of one character code; "" when it prints nothing, None when it is unknown."""
    if font.symbols is not None and (code < 0x100 or 0xF000 <= code <= 0xF0FF):
        return font.symbols.get(code & 0xFF)
    if code in (0x09, 0x0A, 0x0D, 0xA0) and not failed:
        return " "
    if code in (0x02, 0xAD):  # PDFium's mark for a hyphen at the end of a line, and a printed soft hyphen
        return "-"
    char = chr(code) if code <= 0x10FFFF else "\ufffd"
    if char in _DROPPED:
        return ""
    if 0xF000 <= code <= 0xF0FF and code & 0xFF in (0xB7, 0x20):
        return _SYMBOL[code & 0xFF]
    if failed or code == 0 or unicodedata.category(char) in ("Cc", "Co", "Cs", "Cn") or char == "\ufffd":
        return None
    if unicodedata.category(char) == "Zs":
        return " "
    return _LIGATURES.get(char, char)


def _font_info(raw: object) -> FontInfo:
    base = _font_string(pdfium_c.FPDFFont_GetBaseFontName, raw)
    face = _font_string(pdfium_c.FPDFFont_GetFamilyName, raw)
    flags = max(pdfium_c.FPDFFont_GetFlags(raw), 0)
    family, bold, italic = clean_font_name(base, face)
    angle = ctypes.c_int()
    if pdfium_c.FPDFFont_GetItalicAngle(raw, angle) and angle.value:
        italic = True
    named = re.search(r"regular|light|book|roman|medium", base, re.IGNORECASE)
    if not bold and not named:
        # PDFium derives the weight from the width of the stems. Some programs write a multiple of the
        # true width for fonts such as SimSun, which gives weights that no font has.
        bold = bool(flags & (1 << 18)) or 700 <= pdfium_c.FPDFFont_GetWeight(raw) <= 950
    category = font_category(family)
    if family is None or category == "sans-serif":
        if flags & 1:
            category = "monospace"
        elif flags & 2 and font_category(base) == "sans-serif" and "sans" not in base.lower():
            category = "serif"
    up, down = ctypes.c_float(), ctypes.c_float()
    pdfium_c.FPDFFont_GetAscent(raw, ctypes.c_float(1.0), up)
    pdfium_c.FPDFFont_GetDescent(raw, ctypes.c_float(1.0), down)
    ascent, descent = up.value, abs(down.value)
    if not (0.4 <= ascent <= 1.4 and descent <= 0.6 and ascent + descent >= 0.7):
        ascent, descent = 0.9, 0.22
    squashed = f"{base} {face}".lower().replace(" ", "")
    symbols = None
    if found := re.search(r"wingdings[23]?|webdings", squashed):
        symbols = _SYMBOL_FONTS[found[0]]
        bold = bool(re.search("bold", base, re.IGNORECASE))  # The stems of signs say nothing.
    elif re.search(r"^(?:[a-z]{6}\+)?symbol", squashed):
        symbols = _SYMBOL if flags & 4 and not squashed.startswith("symbol ") else None
    return FontInfo(
        family,
        category,
        bold,
        italic or bool(flags & (1 << 6)),
        ascent,
        descent,
        symbols,
        bool(_LEGACY_BANGLA.search(base) or _LEGACY_BANGLA.search(face)),
        _space_width(raw, family, category),
        # Without the font in the file, every program shows letters.
        barcode=pdfium_c.FPDFFont_GetIsEmbedded(raw) == 1
        and any(_BARCODE_FONT.search(re.sub(r"^[A-Z]{6}\+|[-_]", "", name)) for name in (base, face)),
    )


def _space_width(raw: object, family: str | None, category: str) -> float:
    expected = _SPACE_WIDTHS.get((family or "").lower()) or text_width(" ", 1, category=category)
    listed = _glyph_width(raw, 0x20)
    # Fonts are often embedded without a space. PDFium then gives the width of a missing character.
    known = 0.1 < listed < 0.7 and listed != _glyph_width(raw, _NO_CHARACTER)
    return listed if known or abs(listed - expected) < 0.25 * expected else expected


def _glyph_width(raw: object, code: int) -> float:
    """Advance width for a font size of 1, or 0 when it is unknown."""
    value = ctypes.c_float()
    ok = pdfium_c.FPDFFont_GetGlyphWidth(raw, code, ctypes.c_float(1000.0), value)
    return value.value / 1000 if ok else 0.0


def _font_string(getter: object, raw: object) -> str:
    buffer = ctypes.create_string_buffer(256)
    getter(raw, buffer, len(buffer))
    return buffer.value.decode("utf-8", errors="ignore")


_STYLE_WORDS = re.compile(
    r"(?:[-, ]|(?<=[a-z]))(?:Bold|Italic|Oblique|BoldItalic|BoldOblique|Regular|Roman|Normal|BoldMT|"
    r"ItalicMT|BoldItalicMT|SemiBold|Semibold|DemiBold|Demi|It|Bd|BdIt|ItalicPS|Heavy|Black)(?:MT)?$"
)


def clean_font_name(base: str, face: str = "") -> tuple[str | None, bool, bool]:
    """Family, bold and italic from a PDF font name such as ``ABCDEF+Arial-BoldMT``."""
    name = re.sub(r"^[A-Z]{6}\+", "", base).strip()
    bold = bool(re.search(r"bold|black|heavy|demi|(?:^|[-, ])bd", name, re.IGNORECASE))
    italic = bool(re.search(r"italic|oblique|[-,]it$", name, re.IGNORECASE))
    while (shorter := _STYLE_WORDS.sub("", name)) != name and shorter:
        name = shorter
    name = re.sub(r"(?<=[a-zA-Z])(?:PS)?(?:MT)$|PS$", "", name).strip(" -,")
    if re.fullmatch(r"(?:CIDFont\+)?[A-Z]{1,3}\d*(?:[+_-]\w+)?|", name):
        name = face  # A made-up name such as "F1" or "TT0".
        if re.fullmatch(r"(?:CIDFont\+)?[A-Z]{1,3}\d+|Chrom.*|", name):
            return None, bold, italic
    if face and re.fullmatch(
        re.escape(face.replace(" ", "")) + r"\d*", re.sub(r"[ -]", "", name), re.IGNORECASE
    ):
        return face, bold, italic  # The font file spells the name with its spaces.
    if " " not in name:
        name = re.sub(r"(?<=[a-z])(?=[A-Z])", " ", name)
    return name.replace("-", " ").strip() or None, bold, italic


def _drop_overprints(chars: list[Char]) -> list[Char]:
    """Keep one of several identical characters printed on the same spot in the same colour."""
    grid: dict[tuple[str, int, int], list[Char]] = defaultdict(list)
    kept: list[Char] = []
    for char, crowded in zip(chars, _has_equal_nearby(chars), strict=True):
        if not crowded or not char.text or char.blank:
            kept.append(char)
            continue
        cx, cy = round(char.x), round(char.y)
        limit = min(0.08 * char.obj.size, 1.0)
        twin = next(
            (
                other
                for gx in (cx - 1, cx, cx + 1)
                for gy in (cy - 1, cy, cy + 1)
                for other in grid.get((char.text, gx, gy), ())
                if other.obj is not char.obj
                and other.obj.color == char.obj.color
                and abs(other.obj.size - char.obj.size) < 0.1
                and math.hypot(other.x - char.x, other.y - char.y) <= limit
            ),
            None,
        )
        if twin is None:
            grid[(char.text, cx, cy)].append(char)
            kept.append(char)
        elif math.hypot(twin.x - char.x, twin.y - char.y) > 0.01:
            twin.obj.bold = True
    return kept


def _has_equal_nearby(chars: list[Char]) -> list[bool]:
    """Quick test: only these characters can have the same character within 1 pt of their origin."""
    letters: dict[str | None, int] = {}
    codes = np.array([letters.setdefault(char.text, len(letters)) for char in chars], dtype=np.int64)
    places = np.clip(np.array([(char.x, char.y) for char in chars]).reshape(-1, 2), -1e5, 1e5)
    found = np.zeros(len(chars), dtype=bool)
    # Two points within 1 pt of each other share a square of 2 pt in one of four overlapping grids.
    for shift in ((0, 0), (0, 1), (1, 0), (1, 1)):
        column, row = np.floor((places + shift) / 2).astype(np.int64).T
        _, square, members = np.unique(
            (column * 200_000 + row) * len(letters) + codes, return_inverse=True, return_counts=True
        )
        found |= members[square] > 1
    return found.tolist()


# What can be seen


def in_sight(chars: Iterable[Char]) -> list[Char]:
    """Characters whose middle lies on the page and inside the clip they are painted with.

    Spreadsheet programs clip long text at the edge of its cell; the rest was never visible.
    """
    return [char for char in chars if inside(char.box, char.obj.source.clip)]


def drop_unpainted(chars: list[Char], full: np.ndarray, base: np.ndarray, scale: float) -> list[Char]:
    """Drop characters that change no pixel of the page: clipped, covered, or white on white.

    ``full`` and ``base`` are the page with and without its text.
    """
    unchanged = cv2.inRange(cv2.absdiff(full, base), (0, 0, 0), (0, 0, 0))
    total = cv2.integral(cv2.compare(unchanged, 0, cv2.CMP_EQ) & 1)
    height, width = full.shape[:2]
    corners = np.array([char.box for char in chars]) * scale
    x0, y0 = (np.clip(corners[:, i].astype(int), 0, end) for i, end in ((0, width), (1, height)))
    x1, y1 = (np.clip(corners[:, i].astype(int) + 1, 0, end) for i, end in ((2, width), (3, height)))
    painted = total[y1, x1] - total[y0, x1] - total[y1, x0] + total[y0, x0]
    kept = [char for char, pixels in zip(chars, painted, strict=True) if pixels or char.blank]
    return _drop_loose_blanks(chars, kept)


def _drop_loose_blanks(before: list[Char], kept: list[Char]) -> list[Char]:
    """Drop spaces whose neighbours were all dropped."""
    if len(before) == len(kept):
        return kept
    seen = {id(c.obj) for c in kept if not c.blank}
    return [c for c in kept if not c.blank or id(c.obj) in seen]


def drop_covered(
    chars: list[Char], covers: list[tuple[int, Box]], veils: list[tuple[int, Box]]
) -> list[Char]:
    """Drop characters below a later opaque area, even when new text was written on top of it.

    A veil may let the text shine through or leave a part of it uncovered. Text that was painted later
    on the same spot proves that the old text is gone, because nobody writes over text that can still
    be read. A watermark proves nothing.
    """
    if not covers and not veils:
        return chars
    printed = [c for c in chars if not c.blank and c.obj.alpha > 0.99]
    printed_boxes, printed_orders = BoxIndex(c.box for c in printed), np.array([c.obj.order for c in printed])
    cover_boxes, cover_orders = BoxIndex(box for _, box in covers), np.array([order for order, _ in covers])
    veil_boxes, veil_orders = BoxIndex(box for _, box in veils), np.array([order for order, _ in veils])

    def written_over(char: Char, veil: int) -> bool:
        near = printed_boxes.touching(char.box)
        return any(
            printed[i].box.meet(char.box).area > 0.15 * min(printed[i].box.area, char.box.area)
            and _parallel(printed[i].obj, char.obj)
            for i in near[printed_orders[near] > veil]
        )

    def gone(char: Char) -> bool:
        order = char.obj.order
        if (cover_orders[cover_boxes.covering(char.box, 0.4)] > order).any():
            return True
        veiled = veil_orders[veil_boxes.covering(char.box, 0.4)]
        veiled = veiled[veiled > order]
        return bool(veiled.size) and written_over(char, veiled.min())

    below = _objects_below(chars, covers + veils)
    kept = [char for char in chars if id(char.obj) not in below or not gone(char)]
    return _drop_loose_blanks(chars, kept)


def _parallel(first: TextObject, second: TextObject) -> bool:
    return abs(first.dx - second.dx) < 0.01 and abs(first.dy - second.dy) < 0.01


def _objects_below(chars: list[Char], areas: list[tuple[int, Box]]) -> set[int]:
    """Text objects that a later area reaches."""
    last = max(order for order, _ in areas)
    bounds: dict[int, tuple[int, Box]] = {}
    for char in chars:
        if char.obj.order < last:
            _, box = bounds.get(id(char.obj), (0, char.box))
            bounds[id(char.obj)] = char.obj.order, box.join(char.box)
    index, orders = BoxIndex(box for _, box in areas), np.array([order for order, _ in areas])
    return {
        key for key, (order, box) in bounds.items() if (orders[index.touching(box.grow(0.5))] > order).any()
    }


def fix_colors(chars: list[Char], full: np.ndarray, base: np.ndarray, scale: float) -> None:
    """Find the colour of text that is filled with a gradient or pattern: PDFium calls it white."""
    white: dict[int, list[Char]] = defaultdict(list)
    for char in chars:
        if not char.blank and char.obj.color == "#ffffff":
            white[id(char.obj)].append(char)
    for group in white.values():
        obj = group[0].obj
        shown, behind = [], []
        for char in group[:20]:
            x0, y0 = max(int(char.box.x0 * scale), 0), max(int(char.box.y0 * scale), 0)
            x1, y1 = int(char.box.x1 * scale) + 1, int(char.box.y1 * scale) + 1
            with_text, without = full[y0:y1, x0:x1].astype(int), base[y0:y1, x0:x1].astype(int)
            change = np.abs(with_text - without).max(axis=2, initial=0)
            if change.size and change.max() > 0:
                row, column = np.unravel_index(int(change.argmax()), change.shape)
                shown.append(with_text[row, column])
                behind.append(without[row, column])
        if not shown:
            continue
        # What shines through see-through text is not its own colour.
        color = (np.median(shown, axis=0) - np.median(behind, axis=0) * (1 - obj.alpha)) / obj.alpha
        # Strokes that are thinner than a pixel do not show their full colour, so small text needs less.
        if color.min() > 200 * min(0.08 * obj.size * scale, 1):
            continue
        obj.color = "#" + "".join(f"{min(max(round(float(v)), 0), 255):02x}" for v in color)


# Can the text layer be trusted


@dataclass(frozen=True)
class TextQuality:
    printed: int
    broken: int
    complex: int

    def reason(self) -> str | None:
        if self.broken >= 5 and self.broken > 0.12 * self.printed:
            return "broken_text_layer"
        if self.complex >= 3 and self.complex > 0.1 * self.printed:
            return "complex_script"
        return None


def is_complex(char: Char) -> bool:
    if char.blank or not char.text:
        return False
    if char.obj.font.legacy:
        return True
    if char.text.isascii():
        return False
    # Digits and the taka or baht sign are safe: they are never reordered.
    return bool(COMPLEX_SCRIPT.search(char.text)) and unicodedata.category(char.text[0]) not in ("Nd", "Sc")


def judge(chars: list[Char]) -> TextQuality:
    printed = [c for c in chars if not c.blank]
    return TextQuality(
        len(printed),
        sum(c.text is None and not c.obj.font.barcode for c in printed),
        sum(is_complex(c) for c in printed),
    )


def barcode_text(chars: list[Char]) -> str | None:
    """What a barcode says, without the signs that only a scanner needs."""
    text = "".join(char.text or "\ufffd" for char in chars).strip()
    if len(text) > 2 and text[0] == text[-1] == "*":
        return text[1:-1]  # Code 39 starts and ends with a star.
    return _code_128(text) or text.replace("\ufffd", "") or None


def _code_128(text: str) -> str | None:
    """Decode the usual letters of Code 128 fonts; None when the check digit does not agree."""
    values = [0 if c in " \u00c2" else ord(c) - (32 if ord(c) < 127 else 100) for c in text]
    if len(values) < 4 or values[0] not in (103, 104, 105) or values[-1] != 106:
        return None
    start, *data, check, _ = values
    if (start + sum(place * value for place, value in enumerate(data, 1))) % 103 != check:
        return None
    digits, result = start == 105, ""
    for value in data:
        if value in (99, 100) and digits != (value == 99):
            digits = value == 99  # Switches between pairs of digits and single characters.
        elif digits and value < 100:
            result += f"{value:02}"
        elif value < 95:
            result += chr(value + 32)
    return result


# Runs


def _main_object(chars: list[Char]) -> TextObject:
    """The object whose font most characters use; single glyphs can come from a fallback font."""
    ((font, _),) = Counter(id(char.obj.font) for char in chars).most_common(1)
    return next(char.obj for char in chars if id(char.obj.font) == font)


def _style(obj: TextObject) -> tuple[object, ...]:
    return (obj.font.family, obj.font.italic, obj.bold, round(obj.size, 1), obj.color, round(obj.alpha, 2))


def build_runs(chars: list[Char], rulings: list[LineElement], drawings: Iterable[Box] = ()) -> list[Run]:
    """Group characters into runs with one line, one style and no column gap, ruling or drawing inside."""
    obstacles = _Obstacles(chars, rulings, drawings)
    chains = [chain for line in _lines(chars) for chain in _chains(line)]
    runs = [
        _make_run(piece, spacing)
        for part, spacing in _parts_by_spacing(chains)
        for piece in _split(part, obstacles, spacing)
    ]
    return _join_combs(_join_neighbours(runs, obstacles), obstacles)


class _Obstacles:
    """What can stand between two characters of one line: other text, a ruling, a check box or a column gap."""

    def __init__(self, chars: list[Char], rulings: list[LineElement], drawings: Iterable[Box]) -> None:
        self._drawings = [*drawings]
        self._edges = _ColumnEdges(chars)
        self._chars = [char for char in chars if not char.blank]
        self._boxes = BoxIndex(char.box for char in self._chars)
        self._levels = np.array([char.level for char in self._chars])
        self._directions = np.array([char.obj.dx for char in self._chars])
        self._rulings = np.array([(r.x1, r.y1, r.x2, r.y2) for r in rulings]).reshape(-1, 4).T
        self._across: dict[tuple[float, float], tuple[np.ndarray, ...]] = {}

    def other_text(self, chain: list[Char]) -> list[Char]:
        """Characters on the line of a chain that are not its own, such as a lowered "2" or a bold colon."""
        first = chain[0]
        near = self._boxes.touching(join_all(char.box for char in chain))
        beside = np.abs(self._levels[near] - first.level) < 0.6 * first.obj.size
        near = near[beside & (np.abs(self._directions[near] - first.obj.dx) < 0.01)]
        own = {id(char) for char in chain}
        return [char for i in near if id(char := self._chars[i]) not in own]

    def drawing_between(self, first: Char, second: Char) -> bool:
        """Whether a small drawing, such as a check box, fills the gap between two characters."""
        size, dx, dy = first.obj.size, first.obj.dx, first.obj.dy
        for box in self._drawings:
            x, y = (box.x0 + box.x1) / 2, (box.y0 + box.y1) / 2
            along, half = x * dx + y * dy, (abs(box.width * dx) + abs(box.height * dy)) / 2
            if (
                half > 0.2 * size
                and first.end - 0.1 * size <= along - half
                and along + half <= second.start + 0.1 * size
                and -size <= y * dx - x * dy - first.level <= 0.3 * size
            ):
                return True
        return False

    def columns_between(
        self, chain: list[Char], before: int, after: int, spacing: float, crossings: list[float]
    ) -> bool:
        """Whether two texts that nearly touch stand in different columns."""
        first, second = chain[before], chain[after]
        if first.obj is second.obj or _is_right_to_left((first.text or "") + (second.text or "")):
            return False
        gap = (second.start - first.end) / first.obj.size - spacing
        # A border can also pass through the last letter of a text that is as wide as its column.
        ruled = any(first.start < at < second.end for at in crossings)
        if after - before > 1 and gap < 0.2 and not ruled:
            return False
        if _both_amounts(chain, before, after):
            return True
        if not ruled and gap < 0.5 and _is_money(chain, before, after):
            return False
        return (ruled or gap > 0.2) and self._edges.separate(chain, before, after)

    def separators(self, first: Char, last: Char) -> list[float] | None:
        """Places of the short lines between the boxes of a form field, or None when it is a real table."""
        size, level = first.obj.size, first.level - 0.3 * first.obj.size
        at, top, bottom = self._rulings_across(first.obj.dx, first.obj.dy)
        near = (at > first.start) & (at < last.end)
        places = []
        for place in np.unique(at[near & (top <= level) & (level <= bottom)]).tolist():
            here = near & (np.abs(at - place) < 0.5)
            above, below = level, level
            for _ in range(3):  # Tables often draw a line cell by cell.
                joined = here & (top < below + 1) & (bottom > above - 1)
                above, below = float(top[joined].min()), float(bottom[joined].max())
            if below - above > 2.4 * size:
                return None
            places.append(place)
        return places

    def aligned_rows(self, chars: list[Char]) -> bool:
        """Whether a line close by has characters at the same places, as in a table without lines."""
        size = chars[0].obj.size
        reach = join_all(char.box for char in chars).grow(3 * size)
        near = [self._chars[i] for i in self._boxes.touching(reach)]
        rows = [char for char in near if 0.5 * size < abs(char.level - chars[0].level) < 2.5 * size]
        places = [sum(abs(other.start - char.start) < 0.1 * size for other in rows) > 0 for char in chars]
        return sum(places) >= 0.5 * len(chars)

    def framed(self, first: Char, last: Char, pitch: float) -> bool:
        """Whether one box stands closely around a line of text."""
        size = first.obj.size
        level, begins, ends = self._rulings_across(-first.obj.dy, first.obj.dx)
        around = (-ends > first.start - pitch) & (-ends <= first.start) & (-begins >= last.end)
        near = level[around & (-begins < last.end + pitch)] - first.level + 0.3 * size
        above, below = near[near < 0], near[near > 0]
        return bool(above.size and below.size) and float(below.min() - above.max()) < 2.4 * size

    def crossings(self, chain: list[Char]) -> list[float]:
        """Positions along the line of text where a ruling cuts through it."""
        first = chain[0]
        size = first.obj.size
        low, high = first.start, max(c.end for c in chain)
        level = first.level - 0.3 * size  # the middle of a lower-case letter
        at, top, bottom = self._rulings_across(first.obj.dx, first.obj.dy)
        cut = (at > low) & (at < high) & (top <= level) & (level <= bottom) & (bottom - top > 0.8 * size)
        return sorted({round(place, 1) for place in at[cut].tolist()})

    def _rulings_across(self, dx: float, dy: float) -> tuple[np.ndarray, ...]:
        """Place along the text, top and bottom of all rulings at a right angle to this writing direction."""
        if (dx, dy) not in self._across:
            x1, y1, x2, y2 = self._rulings
            start, end = x1 * dx + y1 * dy, x2 * dx + y2 * dy
            one, two = y1 * dx - x1 * dy, y2 * dx - x2 * dy
            across = np.abs(start - end) <= 0.5
            self._across[dx, dy] = start[across], np.minimum(one, two)[across], np.maximum(one, two)[across]
        return self._across[dx, dy]


class _ColumnEdges:
    """Finds columns without lines: edges that neighbouring lines of the page have in common."""

    def __init__(self, chars: list[Char]) -> None:
        pieces: list[tuple[Char, Char]] = []
        texts: list[str] = []
        for char in chars:
            if char.blank:
                if texts:
                    texts[-1] += " "
                continue
            first, last = pieces[-1] if pieces else (char, char)
            gap = (char.start - last.end) / char.obj.size
            near = abs(gap) < 0.75 if char.obj is last.obj else -0.15 < gap < 0.05
            if pieces and near and abs(char.level - last.level) < 0.1:
                pieces[-1] = first, char
                texts[-1] += char.text or ""
            else:
                pieces.append((char, char))
                texts.append(char.text or "")
        self._pieces = np.array(
            [(first.start, last.end, first.level, first.obj.dx, first.obj.dy) for first, last in pieces]
        ).reshape(-1, 5)
        self._texts = [text.rstrip() for text in texts]

    def separate(self, chain: list[Char], before: int, after: int) -> bool:
        """Whether at least two lines above and below keep the gap free and share one of its edges."""
        first, second = chain[before], chain[after]
        size, end, start = first.obj.size, first.end, second.start
        left = "".join(char.text or "" for char in _piece(chain, before, -1))
        right = _piece(chain, after, 1)
        if _LIST_MARK.fullmatch(left):
            return False  # A bullet belongs to its text.
        usual = [
            b.start - a.end
            for a, b in itertools.pairwise(char for char in chain if not char.blank)
            if a.obj is not b.obj and b.start - a.end > 0.1 * size and b is not second
        ]
        if len(usual) >= 3 and start - end < 1.4 * median(usual):
            return False  # A sentence that is written word by word.
        # The right edge of the second text only counts for amounts: justified lines share it as well.
        edge = right[-1].end if _AMOUNT.fullmatch("".join(char.text or "" for char in right)) else math.inf
        starts, ends, levels, dx, dy = self._pieces.T
        same_way = (np.abs(dx - first.obj.dx) < 0.01) & (np.abs(dy - first.obj.dy) < 0.01)
        shares = (np.abs(starts - start) < 0.3) | (np.abs(ends - end) < 0.3) | (np.abs(ends - edge) < 0.3)
        away = levels - first.level
        near = same_way & (np.abs(away) < 30 * size)
        if np.count_nonzero(shares & near) < 3:
            return False
        middle = (start + end) / 2
        crosses = near & (starts < middle) & (ends > middle)
        aside = np.abs(away) > 0.5 * size
        top = away[crosses & aside & (away < 0)].max(initial=-math.inf)
        bottom = away[crosses & aside & (away > 0)].min(initial=math.inf)
        free = near & aside & (away > top + 0.1) & (away < bottom - 0.1)
        rows = set()
        for number in np.flatnonzero(free & shares).tolist():
            # The same first word in several lines gives equal edges too, and so do numbers in a sentence.
            row = np.abs(levels - levels[number]) < 0.1
            repeated = np.any(row & (np.abs(starts - start) < 0.3)) and {
                self._texts[i] for i in np.flatnonzero(row & (np.abs(ends - end) < 0.3))
            }
            if not repeated or (start - end > 0.45 * size and left not in repeated):
                rows.add(round(away[number]))
        return len(rows) >= 2


def _piece(chain: list[Char], place: int, step: int, *, kerned: bool = True) -> list[Char]:
    """The characters from one place of a chain up to the end of their text object, in reading order.

    Some programs end the object at every kerned pair, so touching objects can count as one.
    """
    side = chain[place::step] if step > 0 else chain[: place + 1][::-1]
    piece = side[:1]
    for last, char in itertools.pairwise(side):
        gap = max(char.start - last.end, last.start - char.end) / char.obj.size
        touching = kerned and not last.blank and not char.blank and -0.15 < gap < 0.05
        if char.obj is not last.obj and not touching:
            break
        piece.append(char)
    while piece[-1].blank:
        piece.pop()
    return piece[::step]


def _both_amounts(chain: list[Char], before: int, after: int) -> bool:
    """Whether complete amounts stand on both sides of a gap."""

    def amount(place: int, step: int) -> str | None:
        for kerned in (False, True):
            piece = _piece(chain, place, step, kerned=kerned)
            words = "".join(char.text or "" for char in piece).split()
            if words and _AMOUNT.fullmatch(word := words[0 if step > 0 else -1]):
                return word
        return None

    left, right = amount(before, -1), amount(after, 1)
    # The file can also draw one amount in two parts: 5,00 and 0.00.
    return bool(left and right) and not _AMOUNT.fullmatch(f"{left}{right}")


def _is_money(chain: list[Char], before: int, after: int) -> bool:
    """Whether a gap stands between a currency and its amount."""
    left = "".join(char.text or "" for char in _piece(chain, before, -1)).split()[-1:]
    right = "".join(char.text or "" for char in _piece(chain, after, 1)).split()[:1]
    return any(
        _CURRENCY.fullmatch(one) and _ANY_NUMBER.fullmatch(other)
        for one, other in (*zip(left, right, strict=False), *zip(right, left, strict=False))
    )


def _lines(chars: list[Char]) -> list[list[Char]]:
    lines: list[list[Char]] = []
    for char in chars:
        last = lines[-1][-1] if lines else None
        if (
            last is not None
            and _parallel(char.obj, last.obj)
            and abs(char.level - last.level) < 0.06 * min(char.obj.size, last.obj.size) + 0.05
        ):
            lines[-1].append(char)
        else:
            lines.append([char])
    return lines


def _chains(line: list[Char]) -> list[list[Char]]:
    """Characters that follow each other from left to right in one style."""
    if any(_is_right_to_left(char.text) for char in line):
        # PDFium's order is not reliable here, so go by the place on the paper.
        line = sorted(line, key=lambda char: char.start)
    chains: list[list[Char]] = []
    printed: Char | None = None
    end = 0.0
    for char in line:
        gap = char.start - end
        near = printed is not None and -0.6 * char.obj.size < gap < 5 * char.obj.size
        if near and (char.blank or _same_word_or_style(chains[-1][-1], char, printed)):
            chains[-1].append(char)  # A space takes the style of the text around it.
        else:
            chains.append([char])
        end = max(end, char.end) if near and char.blank else char.end
        if not char.blank or not near:
            printed = char
    return chains


def _same_word_or_style(before: Char, char: Char, printed: Char) -> bool:
    if printed.obj is char.obj:
        return True
    first, second = _style(printed.obj), _style(char.obj)
    if first == second:
        return True
    # A character that the font lacks is taken from another font, in the middle of a word.
    touching = before is printed and abs(char.start - printed.end) < 0.1 * char.obj.size
    return touching and first[1:] == second[1:]


def _is_right_to_left(text: str | None) -> bool:
    if not text or text.isascii():
        return False
    return any(unicodedata.bidirectional(char) in ("R", "AL") for char in text)


def _split(chain: list[Char], obstacles: _Obstacles, spacing: float) -> list[list[Char]]:
    """Cut a chain at column gaps, at rulings, and between cells that are clipped on their own."""
    size = chain[0].obj.size
    printed = [i for i, char in enumerate(chain) if not char.blank]
    if not printed:
        return []
    crossings = obstacles.crossings(chain)
    gaps = []
    for before, after in itertools.pairwise(printed):
        gap = (chain[after].start - chain[before].end) / size
        if gap > 0.1 or after - before > 1 or crossings or chain[before].obj is not chain[after].obj:
            gaps.append((before, after, gap))
    word_gaps = sorted(gap for before, after, gap in gaps if after - before > 1 or gap > spacing + 0.17)
    typed = [gap for before, after, gap in gaps if after - before > 1]
    others = obstacles.other_text(chain) if gaps else []
    slack = 0.08 * size
    cuts = []
    for before, after, gap in gaps:
        first, second, spaces = chain[before], chain[after], after - before - 1
        typical = _median_without(word_gaps, gap)
        if typical:
            # Justified lines have wide but even gaps; one gap that stands out is a tab or a column.
            limit = max(2.2 * typical, 0.7)
            even = gap < 1.4 * typical and len(typed) >= 3
            if not spaces and first.obj is not second.obj and not even:
                limit = min(limit, 0.75 + 1.6 * spacing)
                wide = sum(room > 0.1 or end - start > 1 for start, end, room in gaps)
                if len(typed) > 0.5 * (len(gaps) if crossings else wide) and not _is_right_to_left(
                    (first.text or "") + (second.text or "")
                ):
                    limit = min(limit, 1.5 * median(typed))  # The file types its spaces, so this is a tab.
        elif spaces and spaces < 3:
            limit = 1.0 + 2 * spacing
        else:
            limit = 0.75 + 1.6 * spacing
        limit = min(limit, 5.0)
        crossed = False
        # Text may run over the border of its cell, so a ruling only cuts where there is a gap as well.
        # A typed space of its normal width is no gap: many programs write every word as an object.
        typed_space = sum(char.width for char in chain[before + 1 : after])
        normal = typed_space > 0 and abs(gap * size - typed_space) < 0.15 * typed_space
        if crossings and (gap - spacing > 0.6 or (gap > 0.1 and first.obj is not second.obj and not normal)):
            low, high = _extent(first.box, first.obj)[1] - slack, _extent(second.box, second.obj)[0] + slack
            crossed = any(low <= at <= high for at in crossings)
        apart = (spaces or gap > 0.1) and not (
            inside(second.box, first.obj.source.clip) and inside(first.box, second.obj.source.clip)
        )
        if (
            gap > limit
            or crossed
            or apart
            or (gap > 0.15 and _any_between(first, second, others))
            or (gap > 0.4 and obstacles.drawing_between(first, second))
            or obstacles.columns_between(chain, before, after, spacing, crossings)
        ):
            cuts.append((before + 1, after))
    pieces, start = [], printed[0]
    for end, following in cuts:
        pieces.append(chain[start:end])
        start = following
    pieces.append(chain[start : printed[-1] + 1])
    return pieces


def _any_between(first: Char, second: Char, others: list[Char]) -> bool:
    """Whether one of the other characters stands between two characters of a line."""
    gap = first.box.join(second.box)
    return any(
        first.end - 0.1 <= (char.start + char.end) / 2 <= second.start + 0.1
        and abs(char.level - first.level) < 0.5 * first.obj.size
        and not char.box.meet(gap).empty
        for char in others
    )


def _median_without(values: list[float], one: float) -> float:
    """Median of the other values in a sorted list, or 0 when there are none."""
    place = bisect_left(values, one)
    if place < len(values) and values[place] == one:
        values = values[:place] + values[place + 1 :]
    if not values:
        return 0.0
    middle = len(values) // 2
    return values[middle] if len(values) % 2 else (values[middle - 1] + values[middle]) / 2


def _parts_by_spacing(chains: list[list[Char]]) -> list[tuple[list[Char], float]]:
    """Cut chains where the letter spacing changes, such as at a spaced-out word in a normal line.

    Returns every part with the extra space between its letters in shares of the font size.
    """
    types_spaces = any(char.blank for chain in chains for char in chain)
    known: dict[tuple[object, ...], list[float]] = defaultdict(list)
    words = []
    for number, chain in enumerate(chains):
        for word in _words(chain):
            spacing = _spacing_of_word(word, types_spaces)
            words.append((number, word, spacing))
            if spacing:
                known[_style(word[0].obj)].append(spacing)
    parts: list[tuple[int, list[Char], float | None]] = []
    for number, word, spacing in words:
        if spacing is None:  # It is too short to tell, but longer words in the same style can.
            options = itertools.product(known[_style(word[0].obj)], _gaps_in_words(word))
            spacing = next((usual for usual, gap in options if -0.15 < gap - usual < 0.05), None)
        if parts and parts[-1][0] == number:
            _, part, before = parts[-1]
            if before is None or spacing is None or abs(before - spacing) < 0.1:
                parts[-1] = number, part + word, spacing if before is None else before
                continue
        parts.append((number, word, spacing))
    return [(part, _rough_spacing(part) or spacing or 0.0) for _, part, spacing in parts]


def _words(chain: list[Char]) -> list[list[Char]]:
    """The words of a chain with the typed spaces after them; all in one when nothing in them is spaced out."""
    if max(_gaps_in_words(chain), default=0) < 0.1:
        return [chain]
    column = max(0.75, 2 * _rough_spacing(chain)) * chain[0].obj.size
    starts = [
        index
        for index, (before, char) in enumerate(itertools.pairwise(chain), 1)
        if not char.blank and (before.blank or char.start - before.end > column)
    ]
    return [chain[start:end] for start, end in itertools.pairwise([0, *starts, len(chain)])]


def _gaps_in_words(chain: list[Char], letters: bool = False) -> list[float]:
    """Gaps between characters without a typed space between them, in shares of the font size."""
    return [
        (after.start - before.end) / before.obj.size
        for before, after in itertools.pairwise(chain)
        if not (before.blank or after.blank)
        and (not letters or ((before.text or "").isalpha() and (after.text or "").isalpha()))
    ]


def _rough_spacing(chain: list[Char]) -> float:
    """Extra space between the letters of a spaced-out heading, in shares of the font size."""
    gaps = _gaps_in_words(chain, letters=True)
    if len(gaps) < 3:
        return 0.0
    typical = median(gaps)
    even = sum(abs(gap - typical) < 0.1 + 0.1 * typical for gap in gaps)
    return typical if typical > 0.06 and even >= 0.6 * len(gaps) else 0.0


def _spacing_of_word(word: list[Char], types_spaces: bool) -> float | None:
    """Letter spacing in shares of the font size, or None when the word is too short to tell."""
    spacing, gaps = _rough_spacing(word), _gaps_in_words(word)
    if spacing or (gaps and median(gaps) < 0.1):
        return spacing
    # Even gaps can also be the spaces between single letters, unless the file types its spaces.
    even = len(gaps) > 1 and max(gaps) - min(gaps) < 0.15  # Kerning makes some of them smaller.
    return max(gaps) if even and types_spaces else None


def _make_run(chars: list[Char], spacing: float) -> Run:
    """Chars that start and end with a printed one, as one text."""
    printed = [char for char in chars if not char.blank]
    space = _width_of_space(chars)
    spaces = _count_spaces(chars, spacing, space)
    parts: list[str] = []
    for char, count in zip(printed, spaces, strict=True):
        if count:
            parts.append(" " * count)
        parts.append(char.text or "")
    if any(map(_is_right_to_left, parts)):
        parts = _typed_order(parts)
    order = max(char.obj.order for char in printed)
    return Run(printed, "".join(parts), order, spaces, space, spacing, _run_box(printed))


def _width_of_space(chars: list[Char]) -> float:
    widths = [char.width for char in chars if char.blank and char.width > 0]
    return median(widths) if widths else chars[0].obj.width_of_space


def _count_spaces(chars: list[Char], spacing: float, space: float) -> list[int]:
    """Number of spaces before each printed character; a gap that the file leaves empty is one space."""
    size = chars[0].obj.size
    counts: list[int] = []
    typed = 0
    last: Char | None = None
    several = iter(_typed_spaces(chars, space + spacing * size))
    for char in chars:
        if char.blank:
            typed += next(several)
            continue
        if last is not None and not typed:
            gap = (char.start - last.end) / size - spacing
            wide = gap > max(0.17, 0.5 * spacing) or (char.space_before and gap > max(0.1, 0.4 * spacing))
            typed = int(wide)
        counts.append(typed)
        typed, last = 0, char
    return counts


def _typed_spaces(chars: list[Char], space: float) -> list[int]:
    """The number of spaces that each blank stands for.

    PDFium reports several typed spaces as one. The next character then stands at an exact multiple of
    the width of a space, or of the single spaces of a justified line.
    """
    steps = [after.start - blank.start for blank, after in itertools.pairwise(chars) if blank.blank]
    if not steps or max(steps) < 1.5 * space:
        return [1] * len(steps)
    slack, shortest = 0.004 * chars[0].obj.size, min(steps)
    single = sum(step - shortest < slack for step in steps) > 1
    # When all of many gaps are wide, the line is justified.
    units = [space] if shortest < 1.5 * space or len(steps) < 3 else []
    units += [shortest] if single and shortest > space else []

    def count(step: float) -> int:
        # More than three only fill a line up to the next column, as Excel does behind a currency sign.
        fits = (
            n for unit in units if (n := round(step / unit)) in (2, 3) and abs(step - n * unit) < n * slack
        )
        return next(fits, 1)

    return [count(step) for step in steps]


_BRACKETS = str.maketrans("()[]{}<>«»", ")(][}{><»«")


def _typed_order(parts: list[str]) -> list[str]:
    """Turn characters listed from left to right on the paper into the order in which they are typed.

    Hebrew and Arabic run from right to left; numbers and Latin words inside them do not.
    """
    kinds = [_direction(part) for part in parts]
    strong = [kind for kind in kinds if kind in ("L", "R")]
    base = strong[0] if strong[0] == strong[-1] else "R" if strong.count("R") >= strong.count("L") else "L"
    for index, kind in enumerate(kinds):
        if kind != "N":
            continue
        before = next((k for k in reversed(kinds[:index]) if k != "N"), base)
        after = next((k for k in kinds[index + 1 :] if k != "N"), base)
        touching = kinds[index - 1 : index + 2 : 2] == ["D", "D"]
        joins = "/.,:" if _after_arabic(parts[index:]) else "/.,:-+%"
        if touching and parts[index] in joins:
            kinds[index] = "D"
        elif "R" not in (before, after) and "L" in (before, after):
            kinds[index] = "L"
        elif "L" not in (before, after):
            kinds[index] = "R"
        else:
            kinds[index] = base
    if base == "R":
        ordered = _reverse(parts, kinds)
    else:
        ordered = []
        for is_latin, group in itertools.groupby(
            zip(parts, kinds, strict=True), key=lambda pair: pair[1] == "L"
        ):
            some_parts, some_kinds = zip(*group, strict=True)
            keep = is_latin or "R" not in some_kinds
            ordered += some_parts if keep else _reverse(list(some_parts), list(some_kinds))
    brackets = [char for char in "".join(ordered) if char in "()[]{}"]
    if brackets and brackets[0] in ")]}":
        ordered = [part.translate(_BRACKETS) for part in ordered]
    return ordered


def _after_arabic(parts: list[str]) -> bool:
    """Whether the letter typed before the first part is Arabic: a date such as 12-12-2026 then runs leftwards."""
    kinds = (unicodedata.bidirectional(char) for part in parts for char in part)
    return next((kind for kind in kinds if kind in ("AL", "R", "L")), "") == "AL"


def _reverse(parts: list[str], kinds: list[str]) -> list[str]:
    """Read from right to left, except inside numbers and Latin words."""
    result: list[str] = []
    for is_right, group in itertools.groupby(
        reversed(list(zip(parts, kinds, strict=True))), key=lambda pair: pair[1] == "R"
    ):
        words = [part for part, _ in group]
        result += words if is_right else words[::-1]
    return result


def _direction(part: str) -> str:
    """R for right-to-left letters, L for left-to-right letters, D for digits, N for the rest."""
    for char in part:
        kind = unicodedata.bidirectional(char)
        if kind in ("R", "AL", "NSM"):
            return "R"
        if kind == "L":
            return "L"
        if kind in ("EN", "AN"):
            return "D"
    return "N"


def _run_box(chars: list[Char]) -> Box:
    obj = _main_object(chars)
    start, end = min(c.start for c in chars), max(c.end for c in chars)
    level = chars[0].level
    corners = []
    for along in (start, end):
        for across in (level - obj.font.ascent * obj.size, level + obj.font.descent * obj.size):
            corners.append((along * obj.dx - across * obj.dy, along * obj.dy + across * obj.dx))
    xs, ys = zip(*corners, strict=True)
    return Box(min(xs), min(ys), max(xs), max(ys))


def _join_neighbours(runs: list[Run], obstacles: _Obstacles) -> list[Run]:
    """Join parts of one line that the file paints at different moments."""
    groups: dict[tuple[object, ...], list[Run]] = defaultdict(list)
    for run in runs:
        groups[(*_style(run.obj), round(run.obj.angle, 1))].append(run)
    result: list[Run] = []
    for group in groups.values():
        group.sort(key=lambda r: (round(r.chars[0].level, 1), r.start))
        current = group[0]
        for run in group[1:]:
            size = run.obj.size
            gap = (run.start - current.end) / size
            level = abs(run.chars[0].level - current.chars[0].level)
            plain = not _is_right_to_left(current.text + run.text)
            alike = abs(current.spacing - run.spacing) < 0.1
            if level < 0.05 * size and -0.12 < gap < 0.4 and plain and alike:
                chars = current.chars + run.chars
                spacing = _rough_spacing(chars)
                ends = [current.chars[-1], run.chars[0]]
                if (
                    not _any_between(*ends, obstacles.other_text(ends))
                    and len(_split(chars, obstacles, spacing)) == 1
                ):
                    # Runs no longer hold their spaces, so keep both texts and only decide on the seam.
                    seam = int(gap - spacing > max(0.17, 0.5 * spacing))
                    current = Run(
                        chars,
                        current.text + " " * seam + run.text,
                        max(current.order, run.order),
                        [*current.spaces, seam, *run.spaces[1:]],
                        current.space,
                        spacing,
                        current.box.join(run.box),
                    )
                    continue
            result.append(current)
            current = run
        result.append(current)
    return result


def _join_combs(runs: list[Run], obstacles: _Obstacles) -> list[Run]:
    """Join the characters of form fields that have a box for each of them."""
    groups: dict[tuple[object, ...], list[Run]] = defaultdict(list)
    for run in runs:
        if len(run.chars) == 1 and run.text.isalnum() and not _is_right_to_left(run.text):
            groups[(*_style(run.obj), round(run.obj.angle, 1), round(run.chars[0].level, 1))].append(run)
    joined: dict[int, Run | None] = {}
    for group in groups.values():
        group.sort(key=lambda run: run.start)
        for members, pitch in _evenly_placed(group):
            chars = [run.chars[0] for run in members]
            places = obstacles.separators(chars[0], chars[-1])
            if places is None or not (
                all(
                    any(a.end - 0.5 < at < b.start + 0.5 for at in places)
                    for a, b in itertools.pairwise(chars)
                )
                or obstacles.framed(chars[0], chars[-1], pitch)
                or (_is_long_number(chars, pitch) and not obstacles.aligned_rows(chars))
            ):
                continue
            # An empty box is a space.
            spaces = [0, *(round((b.start - a.start) / pitch) - 1 for a, b in itertools.pairwise(chars))]
            joined.update((id(run), None) for run in members)
            joined[id(members[0])] = Run(
                chars,
                "".join(" " * count + run.text for count, run in zip(spaces, members, strict=True)),
                max(run.order for run in members),
                spaces,
                members[0].space,
                (pitch - median(char.width for char in chars)) / chars[0].obj.size,
                join_all(run.box for run in members),
            )
    return [new for run in runs if (new := joined.get(id(run), run))]


def _is_long_number(chars: list[Char], pitch: float) -> bool:
    """Whether single digits are one number even without boxes, unlike the scale of a chart: 0 2 4 6 8."""
    if (
        len(chars) < 6
        or pitch > 2.2 * chars[0].obj.size
        or not all((c.text or "").isdecimal() for c in chars)
    ):
        return False
    steps = {int(b.text or 0) - int(a.text or 0) for a, b in itertools.pairwise(chars)}
    return len(steps) > 1


def _evenly_placed(runs: list[Run]) -> Iterable[tuple[list[Run], float]]:
    """At least four single characters in a row whose middles have one distance, and that distance."""
    members, pitch = runs[:1], 0.0
    for run in [*runs[1:], None]:
        if run is not None:
            step = (run.start + run.end - members[-1].start - members[-1].end) / 2
            if len(members) == 1 and step < 5 * run.obj.size:
                members, pitch = [*members, run], step
                continue
            if len(members) == 2 and abs(pitch - 2 * step) < 0.1 * step:
                pitch = step  # The first two have an empty box between them.
            if len(members) > 1 and min(abs(step - pitch), abs(step - 2 * pitch)) < 0.05 * pitch:
                members.append(run)
                continue
        if len(members) >= 4 and pitch < 3 * members[0].obj.size:
            yield members, pitch
        members, pitch = [run] if run is not None else [], 0.0


def lift_above_veils(runs: list[Run], veils: list[tuple[int, Box]]) -> None:
    """Move text that shines through a later area to the front, where the replica shows it."""
    for order, box in sorted(veils):
        for run in runs:
            if run.order < order and not run.box.meet(box).empty:
                run.order = order + 0.5


def to_element(run: Run) -> TextElement:
    obj = run.obj
    ascent, descent = obj.font.ascent * obj.size, obj.font.descent * obj.size
    start, end = run.start, run.end
    middle, across = (start + end) / 2, run.chars[0].level + (descent - ascent) / 2
    cx, cy = middle * obj.dx - across * obj.dy, middle * obj.dy + across * obj.dx
    width, height = end - start, ascent + descent
    angle = obj.angle
    box = Box(cx - width / 2, cy - height / 2, cx + width / 2, cy + height / 2)
    letter_spacing, word_spacing = _letter_and_word_spacing(run)
    return TextElement(
        id="",
        bbox=box.to_bbox(),
        rotation=0 if abs(angle) < 0.05 else angle % 360,
        text=run.text,
        baseline=ascent,
        block=run.block or None,
        style=TextStyle(
            font_family=obj.font.family,
            font_category=obj.font.category,
            font_size=obj.size,
            bold=obj.bold,
            italic=obj.font.italic,
            letter_spacing=letter_spacing,
            word_spacing=word_spacing,
            color=obj.color,
            opacity=round(obj.alpha, 2),
        ),
    )


# Letter and word spacing

_KERNED = frozenset("AFKLPRTVWXYZfkrtvwxyz17.,;:-–—/()'‘’\"“”«»")
"""Many fonts move these closer to some of their neighbours."""
_UNSEEN = 0.12
"""Points by which a glyph can be out of place without anybody seeing it."""


class _Gap(NamedTuple):
    """The room between two characters that follow each other on a line."""

    width: float
    """Of the first character, and of the spaces between the two."""
    spaces: int
    rest: float
    """What the widths in the font do not explain: spacing, kerning and rounding."""
    kerned: bool
    """Fonts often kern this pair. The replica then does the same on its own."""


def _letter_and_word_spacing(run: Run) -> tuple[float, float]:
    """The letter and word spacing that put every glyph of the replica where the source has it.

    The replica draws the text with the widths of its font, adds the spacing and stretches the result
    to the width of the line. The stretch alone is right for condensed text, but it widens the letters
    of a justified line or a spaced-out heading. Both values are 0 unless they make a visible difference.
    """
    gaps = _measure_gaps(run)
    if sum(abs(gap.rest) for gap in gaps) < _UNSEEN or any(char.width <= 0 for char in run.chars):
        return 0.0, 0.0
    size, last = run.obj.size, run.chars[-1].width
    plain = _worst_shift(gaps, last, size, 0, 0)
    if plain < _UNSEEN:
        return 0.0, 0.0
    word = _word_spacing(gaps, 0, size)
    best, shift = (0.0, word), _worst_shift(gaps, last, size, 0, word)
    if shift > _UNSEEN and not _has_joined_letters(run.text) and (letter := _even_spacing(gaps, size)):
        word = _word_spacing(gaps, letter, size)
        spaced = _worst_shift(gaps, last, size, letter, word)
        if spaced < 0.8 * shift:
            best, shift = (letter, word), spaced
    return _before_stretch(run, gaps, *best) if shift < 0.7 * plain else (0.0, 0.0)


def _has_joined_letters(text: str) -> bool:
    """Whether letter spacing would tear letters apart. Currency signs and digits stand alone in all scripts."""
    return any(unicodedata.category(char)[0] in "LM" for char in _JOINED.findall(text))


def _measure_gaps(run: Run) -> list[_Gap]:
    gaps = []
    for (before, after), spaces in zip(itertools.pairwise(run.chars), run.spaces[1:], strict=True):
        width = before.width + spaces * run.space
        kerned = before.text[-1:] in _KERNED or after.text[:1] in _KERNED
        gaps.append(_Gap(width, spaces, after.start - before.start - width, kerned))
    return gaps


def _worst_shift(gaps: list[_Gap], last: float, size: float, letter: float, word: float) -> float:
    """How far from its place the replica would draw a glyph with this spacing. ``last`` is the last width."""
    drawn = real = 0.0
    places = []
    for gap in gaps:
        spacing = letter * (gap.spaces + 1) + word * gap.spaces
        kerning = gap.rest - spacing
        if gap.kerned and -0.2 * size < kerning < 0:
            spacing += kerning
        drawn += gap.width + spacing
        real += gap.width + gap.rest
        places.append((drawn, real))
    stretch = (real + last + letter) / (drawn + last + letter)
    return max(abs(drawn * stretch - real) for drawn, real in places)


def _even_spacing(gaps: list[_Gap], size: float) -> float:
    """The spacing that nearly all pairs of letters inside words have in common, or 0."""
    inside = [gap for gap in gaps if not gap.spaces]
    sure = [gap.rest for gap in inside if not gap.kerned]
    values = sure or [gap.rest for gap in inside]
    if not values:
        return 0.0
    middle, reach = median(values), 0.02 * size + 0.02
    alike = [value for value in values if abs(value - middle) <= reach]
    if sure:
        return sum(alike) / len(alike) if len(alike) >= 0.6 * len(values) else 0.0
    # Kerning alone never moves letters apart, so the widest gap has the least of it.
    even = middle > 0 and max(values) - middle < 0.05 * size and middle - min(values) < 0.15 * size
    return max(values) if even else 0.0


def _word_spacing(gaps: list[_Gap], letter: float, size: float) -> float:
    """The spacing for which the spaces of the line fill it."""
    values = [((gap.rest - letter * (gap.spaces + 1)) / gap.spaces, gap.kerned) for gap in gaps if gap.spaces]
    sure = [value for value, kerned in values if not kerned]
    if not values:
        return 0.0
    middle = median(sure) if sure else max(median(value for value, _ in values), 0.0)
    kept = [value for value, kerned in values if not kerned or value > middle - 0.01 * size]
    return sum(kept) / len(kept) if kept else 0.0


def _before_stretch(run: Run, gaps: list[_Gap], letter: float, word: float) -> tuple[float, float]:
    """Condensed letters are drawn at full width and then squeezed, and the spacing with them."""
    condensed = run.obj.glyph_scale * run.obj.tf / run.obj.size
    if abs(condensed - 1) < 0.005:
        return letter, word
    width = (sum(gap.width for gap in gaps) + run.chars[-1].width) / condensed
    # The replica stretches everything but the spacing after the last letter.
    half = (condensed * width - letter) / 2
    stretch = (half + math.sqrt(max(half * half + width * letter, 0.0))) / width
    return letter / stretch, word / stretch


# Paragraphs


def split_overlays(runs: list[Run]) -> tuple[list[Run], list[Run]]:
    """Part the text of a page from the watermarks and stamps that run across it.

    Nobody reads a watermark in the middle of a sentence, and its box, often as large as the page, would
    hide the columns and gaps between the other texts.
    """
    if not runs:
        return [], []
    cores = BoxIndex(run.core for run in runs)
    direction, smallest = main_turn(runs) * 90, min(run.obj.size for run in runs)

    def is_overlay(run: Run) -> bool:
        obj = run.obj
        slanted = abs((obj.angle - direction + 180) % 360 - 180) > 1
        if not slanted and obj.alpha > 0.75 and obj.size <= 2 * smallest:
            return False
        crossed = {i for char in run.chars for i in cores.touching(char.box).tolist()}
        return any(
            obj.alpha < 0.75 * other.alpha
            or obj.size > 2 * other.size
            or (slanted and not _parallel(obj, other))
            for other in (runs[i].obj for i in crossed)
        )

    overlays = {id(run) for run in runs if is_overlay(run)}
    return [run for run in runs if id(run) not in overlays], [run for run in runs if id(run) in overlays]


def assign_blocks(
    runs: list[Run], cells: list[Box], rulings: list[LineElement], first: int = 1
) -> list[list[Run]]:
    """Group runs into paragraphs, numbered from ``first``, and return these in reading order."""
    turn = main_turn(runs)
    dividers = _Dividers(rulings)
    found = _text_lines(runs, cells)
    tables = _open_tables([line for line, cell in found if cell is None], turn)
    in_table = {id(run) for table in tables for block in table for run in block}
    lines = [(turned(_box_of(line), turn), line, cell) for line, cell in found if id(line[0]) not in in_table]
    blocks: list[tuple[list[list[Run]], int | None]] = []
    for _, line, cell in sorted(lines, key=lambda item: (item[0].y0, item[0].x0)):
        for block, block_cell in reversed(blocks[-40:]):
            if block_cell == cell and _same_paragraph(block, line, dividers):
                block.append(line)
                break
        else:
            blocks.append(([line], cell))
    units = tables + _join_lists(blocks)
    ordered = _reading_order([(unit, turned(_box_of([r for b in unit for r in b]), turn)) for unit in units])
    for number, block in enumerate(ordered, first):
        for run in block:
            run.block = f"b{number}"
    return ordered


def main_turn(runs: list[Run]) -> int:
    """Quarter turns of most of the text: a wide table is often printed sideways on an upright page."""
    counts = Counter[int]()
    for run in runs:
        counts[round(run.obj.angle / 90) % 4] += len(run.chars)
    return max(counts, key=lambda turn: (counts[turn], -turn), default=0)


def turned(box: Box, turn: int) -> Box:
    """The box as a reader sees it who turned the page so that the text is upright."""
    x0, y0, x1, y1 = box
    return (box, Box(y0, -x1, y1, -x0), Box(-x1, -y1, -x0, -y0), Box(-y1, x0, -y0, x1))[turn]


def _box_of(runs: list[Run]) -> Box:
    return join_all(run.box for run in runs)


def _text_lines(runs: list[Run], cells: list[Box]) -> list[tuple[list[Run], int | None]]:
    """Runs that stand next to each other on one line, with the table cell they are in."""
    lines: list[tuple[list[Run], int | None]] = []
    index = BoxIndex(cells)
    starts = sorted(run.start for run in runs)
    for run in sorted(runs, key=lambda r: (round(r.obj.angle), r.chars[0].level, r.start)):
        around = index.holding_middle(run.box)
        cell = min(around, key=lambda i: cells[i].area, default=None)
        near, others = [], []
        for item in lines[-12:]:
            beside = item[1] == cell and any(_beside(run, other, starts) for other in item[0])
            (near if beside else others).append(item)
        # A raised "2" is met before the text around it, so a run can also connect two lines.
        lines[-12:] = others
        joined = [run, *(other for line, _ in near for other in line)]
        lines.append((sorted(joined, key=lambda r: r.start), cell))
    return lines


_LIST_MARK = re.compile(r"[•●○■□▪–➢✓-]|\(?(?:\d{1,2}|[a-zA-Z]|[ivxIVX]{1,4})[.)]")


def _beside(run: Run, other: Run, starts: list[float]) -> bool:
    """Whether both are parts of one line of text. ``starts`` are the starts of all runs in order."""
    size = max(run.obj.size, other.obj.size)
    first, second = (run, other) if run.start < other.start else (other, run)
    gap, reach = second.start - first.end, 1.0
    if _LIST_MARK.fullmatch(first.text):
        reach = 4.0
    elif gap > 0.5 * size and any(map(str.isalpha, first.text)):
        # The longest label of a list can come close to the column of the values.
        aligned = bisect(starts, second.start + 0.1 * size) - bisect_left(starts, second.start - 0.1 * size)
        reach = 1.0 if aligned < 3 else 0.5
    return (
        abs(run.obj.angle - other.obj.angle) < 1
        and abs(run.chars[0].level - other.chars[0].level) < 0.45 * size
        and -0.3 * size < gap < reach * size
    )


class _Dividers:
    """Level rulings from top to bottom, to see whether one of them parts two lines of text."""

    def __init__(self, rulings: list[LineElement]) -> None:
        self._rulings = sorted(
            ((r.y1 + r.y2) / 2, min(r.x1, r.x2), max(r.x1, r.x2)) for r in rulings if abs(r.y1 - r.y2) < 0.5
        )

    def between(self, above: Box, below: Box) -> bool:
        top, bottom = (above.y0 + above.y1) / 2, (below.y0 + below.y1) / 2
        left, right = above.x0 + above.width * 0.2, above.x1 - above.width * 0.2
        for y, x0, x1 in self._rulings[bisect(self._rulings, (top, math.inf)) :]:
            if y >= bottom:
                return False
            if x0 < left and x1 > right:
                return True
        return False


def _same_paragraph(block: list[list[Run]], line: list[Run], dividers: _Dividers) -> bool:
    last = block[-1]
    first, second = last[0], line[0]
    size = min(first.obj.size, second.obj.size)
    if abs(first.obj.angle - second.obj.angle) > 1 or max(first.obj.size, second.obj.size) > 1.15 * size:
        return False
    step = second.chars[0].level - first.chars[0].level
    if not 0.8 * size < step < 1.75 * size or _is_typed_ruling(last) or _is_typed_ruling(line):
        return False
    if len(last) == len(line) == 1 and first.obj.bold != second.obj.bold:
        return False
    if len(block) > 1:
        before = first.chars[0].level - block[-2][0].chars[0].level
        if abs(step - before) > 0.25 * size:
            return False
    left, right = first.start, last[-1].end
    other_left, other_right = second.start, line[-1].end
    aligned = (
        abs(left - other_left) < 1.5 * size
        or abs(right - other_right) < 0.3 * size
        or abs((left + right) - (other_left + other_right)) < 0.6 * size
    )
    if not aligned or min(right, other_right) <= max(left, other_left):
        return False
    upright = abs(first.obj.dx) > 0.9
    return not (upright and dividers.between(_box_of(last), _box_of(line)))


_TYPED_RULING = re.compile(r"[-=_*\s]*(?:[-=_*]\s*){5}[-=_*\s]*")


def _is_typed_ruling(line: list[Run]) -> bool:
    """Whether the line only draws a rule, as in reports that are typed with one font."""
    return all(_TYPED_RULING.fullmatch(run.text) for run in line)


# Tables without lines

_ANY_NUMBER = re.compile(r"[-+(]?\d[\d.,']*\)?[-%]?")


class _Row(NamedTuple):
    """All texts on one baseline."""

    lines: list[list[Run]]
    level: float
    size: float
    amounts: list[tuple[float, float]]
    """Start and end of each number that stands next to another number."""
    words: int


def _open_tables(lines: list[list[Run]], turn: int) -> list[list[list[Run]]]:
    """Tables that only the columns of their numbers show, each as blocks in the order of its rows.

    Rows of figures stand so close together that the gaps between the columns look like the gutters of
    a newspaper. But no text in columns has two numbers next to each other that line up row after row.
    """
    level = [line for line in lines if abs((line[0].obj.angle - turn * 90 + 180) % 360 - 180) < 1]
    grouped: list[list[list[Run]]] = []
    for line in sorted(level, key=lambda line: line[0].chars[0].level):
        first = grouped[-1][0][0] if grouped else None
        if first and line[0].chars[0].level - first.chars[0].level < 0.3 * first.obj.size:
            grouped[-1].append(line)
        else:
            grouped.append([line])
    rows = [_row_of(group) for group in grouped]
    tables, used = [], 0
    for first, last in _figures(rows):
        if first < used:
            continue
        start, end = _table_head(rows, first, used), _table_foot(rows, last)
        runs = [run for row in rows[first : last + 1] for line in row.lines for run in line]
        if not _stands_beside_text(runs, rows[first].size):
            tables.append(_blocks_of_table(rows[start:end], first - start))
            used = end
    return tables


def _row_of(lines: list[list[Run]]) -> _Row:
    lines = sorted(lines, key=lambda line: line[0].start)
    words: list[tuple[str, float, float]] = []
    for run in (run for line in lines for run in line):
        starts = [0, *(i for i, count in enumerate(run.spaces) if i and count), len(run.chars)]
        for low, high in itertools.pairwise(starts):
            chars = run.chars[low:high]
            words.append(("".join(char.text or "" for char in chars), chars[0].start, chars[-1].end))
    numeric = [bool(_ANY_NUMBER.fullmatch(text)) for text, _, _ in words]
    amounts = [
        (start, end)
        for i, (_, start, end) in enumerate(words)
        if numeric[i] and ((i and numeric[i - 1]) or any(numeric[i + 1 : i + 2]))
    ]
    first = lines[0][0]
    return _Row(lines, first.chars[0].level, first.obj.size, amounts, len(words))


def _figures(rows: list[_Row]) -> list[tuple[int, int]]:
    """First and last row of each group of at least three rows with two or more columns of numbers."""
    groups: list[list[int]] = []
    for number, row in enumerate(rows):
        if len(row.amounts) < 2 or row.words < 3:
            continue
        for group in groups[-3:]:
            near = row.level - rows[group[-1]].level < 5 * row.size
            if near and any(_shared_columns(row, rows[other]) >= 2 for other in group[-4:]):
                group.append(number)
                break
        else:
            groups.append([number])
    return [(group[0], group[-1]) for group in groups if len(group) >= 3]


def _shared_columns(row: _Row, other: _Row) -> int:
    slack = 0.3 * row.size
    return sum(
        any(abs(start - s) < slack or abs(end - e) < slack for s, e in other.amounts)
        for start, end in row.amounts
    )


def _table_head(rows: list[_Row], first: int, limit: int) -> int:
    """The first row of the headings: at most four rows close above the figures, the top one with columns."""
    start, seen = first, 0
    for number in range(first - 1, limit - 1, -1):
        row, below = rows[number], rows[number + 1]
        if below.level - row.level > 2.2 * max(row.size, below.size) or seen == 4:
            break
        if all(map(_is_typed_ruling, row.lines)):
            continue
        seen += 1
        if sum(len(line) for line in row.lines) >= 3:
            start = number
    return start


def _table_foot(rows: list[_Row], last: int) -> int:
    """The end of the totals and of the second lines of the last row."""
    end = last + 1
    for number in range(last + 1, len(rows)):
        row, above = rows[number], rows[number - 1]
        if row.level - above.level > 2.2 * max(row.size, above.size):
            break
        if all(map(_is_typed_ruling, row.lines)):
            continue
        if not any(_ANY_NUMBER.fullmatch(line[-1].text.split()[-1]) for line in row.lines[1:]):
            break
        end = number + 1
    return end


def _stands_beside_text(runs: list[Run], size: float) -> bool:
    """Whether a column of running text or a second table shares the baselines of the figures."""
    spans = sorted((run.start, run.end) for run in runs)
    cuts, end = [], spans[0][1]
    for low, high in spans[1:]:
        if low - end > 1.5 * size:
            cuts.append(low)
        end = max(end, high)
    columns: list[list[Run]] = [[] for _ in range(len(cuts) + 1)]
    for run in runs:
        columns[bisect(cuts, run.start)].append(run)
    return any(_are_wrapped(column) for column in columns)


def _ends_a_row(text: str) -> bool:
    """Whether a text next to others is a value, so that they are a row and not second lines of cells."""
    return bool(_LABELLED.search(text) or _ANY_NUMBER.fullmatch(text.split()[-1]))


def _blocks_of_table(rows: list[_Row], heading_rows: int) -> list[list[Run]]:
    """One block for each cell. A cell that goes on in a second line stays whole."""
    blocks: list[list[list[Run]]] = []
    edge = min(row.lines[0][0].start for row in rows[heading_rows:])
    open_blocks: list[list[list[Run]]] = []
    dividers = _Dividers([])
    for number, row in enumerate(rows):
        texts = [run.text for line in row.lines for run in line]
        goes_on = (
            not row.amounts
            and not any(map(_ANY_NUMBER.fullmatch, texts))
            and (len(texts) == 1 or not any(map(_ends_a_row, texts)))
            and (number < heading_rows or row.lines[0][0].start > edge + row.size)
        )
        current = []
        for line in row.lines:
            above = next((b for b in open_blocks if goes_on and _same_paragraph(b, line, dividers)), None)
            if above is None:
                above = []
                blocks.append(above)
            above.append(line)
            current.append(above)
        open_blocks = current + (
            [b for b in open_blocks if not any(b is c for c in current)] if goes_on else []
        )
    return [[run for line in block for run in line] for block in blocks]


# Lists of labels and values


class _Line(NamedTuple):
    """A line of text as the rules for lists see it."""

    runs: list[Run]
    block: int
    text: str
    start: float
    end: float
    level: float
    size: float


class _Columns(NamedTuple):
    """Two columns side by side with lines on the same baselines."""

    rows: list[tuple[_Line, _Line]]
    left: list[_Line]
    right: list[_Line]
    """All lines of a column from the first row to just below the last one."""


def _join_lists(blocks: list[tuple[list[list[Run]], int | None]]) -> list[list[list[Run]]]:
    """Blocks for the reading order, where a whole list of labels and values counts as one of them.

    Labels look like a paragraph next to another one, but a list is read row by row.
    """
    groups: dict[tuple[int | None, int], list[_Line]] = defaultdict(list)
    for number, (block, cell) in enumerate(blocks):
        for runs in block:
            first, text = runs[0], " ".join(run.text for run in runs)
            line = _Line(runs, number, text, first.start, runs[-1].end, first.chars[0].level, first.obj.size)
            groups[cell, round(first.obj.angle)].append(line)
    units = []
    for lines in groups.values():
        lines.sort(key=lambda line: line.level)
        for members, has_labels in _listed_together(lines):
            chosen = [line for line in lines if line.block in members]
            if len(members) > 1:
                units.append(_row_by_row(chosen, has_labels))
            else:
                units.append([[run for line in chosen for run in line.runs]])
    return units


def _rows(lines: list[_Line]) -> list[list[_Line]]:
    """Lines on one baseline, from left to right."""
    rows: list[list[_Line]] = []
    for line in lines:
        if rows and line.level - rows[-1][0].level < 0.2 * line.size:
            rows[-1].append(line)
        else:
            rows.append([line])
    return [sorted(row, key=lambda line: line.start) for row in rows]


def _side_by_side(lines: list[_Line]) -> list[_Columns]:
    found: list[list[tuple[_Line, _Line]]] = []
    ends: list[float] = []  # How far down the lines of each of these reach, also those without a partner.
    for row in _rows(lines):
        for pair in itertools.pairwise(row):
            if pair[0].end > pair[1].start:
                continue  # One is printed on the other.
            for i in reversed(range(max(len(found) - 40, 0), len(found))):
                if pair[0].level - ends[i] < 4 * pair[0].size and all(map(_aligned, found[i][-1], pair)):
                    found[i].append(pair)
                    ends[i] = pair[0].level
                    break
            else:
                found.append([pair])
                ends.append(pair[0].level)
        for line, i in itertools.product(row, range(max(len(found) - 40, 0), len(found))):
            if line.level - ends[i] < 2 * line.size and any(_aligned(line, one) for one in found[i][-1]):
                ends[i] = line.level
    levels = [line.level for line in lines]
    result = []
    for rows in found:
        size = rows[0][0].size
        low, high = rows[0][0].level - 0.2 * size, rows[-1][0].level + 1.75 * size
        around = lines[bisect_left(levels, low) : bisect(levels, high)]
        left, right = min(a.start for a, _ in rows), min(b.start for _, b in rows)
        end = max(b.end for _, b in rows)
        result.append(
            _Columns(
                rows,
                [line for line in around if line.start < right and left < line.end < right],
                [line for line in around if right - size < line.start < end],
            )
        )
    return result


def _aligned(first: _Line, second: _Line) -> bool:
    size = min(first.size, second.size)
    return (
        abs(first.start - second.start) < 0.5 * size
        or abs(first.end - second.end) < 0.3 * size
        or abs(first.start + first.end - second.start - second.end) < 0.6 * size
    )


def _listed_together(lines: list[_Line]) -> list[tuple[set[int], bool]]:
    """Sets of blocks that make up a list or a table without lines, and whether it has labels."""
    names: dict[int, int] = {}  # Blocks with labels and the number of rows which show it.
    sets: list[tuple[set[int], bool]] = []
    heights = Counter(line.block for line in lines)

    def add(members: set[int], has_labels: bool) -> None:
        for known in [item for item in sets if item[0] & members]:
            sets.remove(known)
            members, has_labels = members | known[0], has_labels or known[1]
        sets.append((members, has_labels))

    pairs = [(pair, _relation(pair)) for pair in _side_by_side(lines)]
    values = {line.block for pair, kind in pairs if kind == "labels" for line in pair.right}
    for pair, kind in sorted(pairs, key=lambda item: -item[0].rows[0][1].start):
        steps = [below.level - above.level for (above, _), (below, _) in itertools.pairwise(pair.rows)]
        loose = min(steps, default=math.inf) > 1.7 * pair.rows[0][0].size and all(
            heights[a.block] == heights[b.block] == 1 for a, b in pair.rows
        )
        if not kind or (loose and kind not in ("labels", "contrast")):
            continue  # Lines so far apart are read row by row anyway.
        members = {line.block for line in [*pair.left, *pair.right]}
        # What names the next column is not a value of the column before it.
        rows_named = max(names.get(line.block, 0) for line in pair.right)
        if rows_named > {"labels": len(pair.rows), "contrast": 0, "numbers": 0}.get(kind, math.inf):
            continue
        if (
            kind != "labels"
            and members <= values | names.keys()
            and any(line.block in values for line in pair.left)
        ):
            continue  # Two lists side by side.
        if kind in ("labels", "contrast"):
            names |= {line.block: len(pair.rows) for line in pair.left if line.text.strip(" :")}
        add(members, kind in ("labels", "contrast", "short"))
    for number in {line.block for line in lines}:
        add({number}, False)
    return sets


_LABELLED = re.compile(r"\w ?:(?: |$)")


def _relation(columns: _Columns) -> str | None:
    """What makes two columns a list or a table, or None when each is read on its own."""
    rows, left, right = columns
    size, count = rows[0][0].size, len(rows)

    def share(lines: list[_Line], test: Callable[[_Line], object]) -> float:
        return sum(bool(test(line)) for line in lines) / len(lines)

    if share(right, lambda line: _LABELLED.search(line.text)) >= 0.5:
        return None
    if sum(a.text.endswith(":") or b.text.startswith(":") for a, b in rows) > 0.5 * len(left):
        return "labels"
    words = median(len(line.text.split()) for line in left)
    levels = [line.level for line in right]
    unnamed = sum(
        bisect(levels, a.level + 0.3 * size) < bisect(levels, b.level - 0.3 * size)
        for (a, _), (b, _) in itertools.pairwise(rows)
    )
    if count >= 2 and count >= 0.9 * len(left) and words <= 4 and unnamed >= 0.5 * (count - 1):
        return "labels"
    styles = [{_style(line.runs[0].obj) for line in side} for side in (left, right)]
    if count >= 2 and count >= 0.5 * len(left) and words <= 4 and not styles[0] & styles[1]:
        return "contrast"
    if count >= 2 and share(left, _is_number) >= 0.6:
        return "table"
    if count >= 2 and share(right, _is_number) >= 0.6:
        return "numbers"
    wraps = share(left, lambda line: line.text[0].islower()) >= 0.25 or all(map(_are_wrapped, (left, right)))
    pitch = min(b.start for _, b in rows) - min(a.start for a, _ in rows)
    gutter = min(b.start for _, b in rows) - max(line.end for line in left)
    if (
        count >= 3
        and count >= 0.7 * len(left)
        and (unnamed or count >= 0.8 * len(right))
        and words <= 3
        and not wraps
        and share(left, lambda line: re.search(r"\d|^[•●○■□▪–➢✓-]", line.text)) <= 0.1
        and (gutter < 4 * size or pitch < 16.5 * size)
    ):
        return "short"
    return None


def _are_wrapped(lines: Sequence[_Line | Run]) -> bool:
    """Whether nearly every line ends where the first word of the next one had no more room."""
    width = max(line.end - line.start for line in lines)
    full = [
        line.end - line.start + (below.end - below.start) * len(below.text.split()[0]) / len(below.text)
        > width
        for line, below in itertools.pairwise(lines)
    ]
    return sum(full) >= max(6, 0.8 * len(full))


def _is_number(line: _Line) -> bool:
    text = line.text.replace(" ", "")
    return 2 * sum(char.isdigit() for char in text) >= len(text)


def _row_by_row(lines: list[_Line], has_labels: bool) -> list[list[Run]]:
    """Cut the blocks of a list where a new row starts and put them in the order of the rows."""
    rows = _rows(lines)
    width = max(len(row) for row in rows)
    values = min((line.start for row in rows for line in row[1:]), default=0)
    entries: list[tuple[int, float, list[Run]]] = []
    current: dict[int, list[Run]] = {}
    label = ""
    for number, row in enumerate(rows):
        starts = len(row) >= max(2, (width + 1) // 2)
        if row[0].start < values - row[0].size:
            # A label can have no value, or go on in a second line.
            starts = starts or (has_labels and (label.endswith(":") or not row[0].text[0].islower()))
            label = row[0].text
        for line in row:
            if starts or line.block not in current:
                current[line.block] = []
                entries.append((number, line.start, current[line.block]))
            current[line.block] += line.runs
    return [runs for _, _, runs in sorted(entries, key=lambda entry: entry[:2])]


# Reading order

_Unit = tuple[list[list[Run]], Box]
"""Blocks that are read together, and the area they cover."""


def _reading_order(units: list[_Unit]) -> list[list[Run]]:
    """Top to bottom, but finish a column before starting the next one."""
    if len(units) < 2:
        return [block for unit, _ in units for block in unit]
    counts = [len({round(run.chars[0].level) for block in unit for run in block}) for unit, _ in units]
    height = median(box.height / count for (_, box), count in zip(units, counts, strict=True))
    rows, columns = _gaps(units, 1), [gap for gap in _gaps(units, 0) if gap[0] > 0.7 * height]
    if columns and all(map(_is_prose, _divide(units, [at for _, at in columns], 0))):
        room = 1.6  # Between the paragraphs of a column.
    else:
        columns = [gap for gap in columns if gap[0] > 1.2 * height]
        room = 0.7 if max(counts) > 1 else 0.5
    for cuts, axis in (([gap for gap in rows if gap[0] > room * height], 1), (columns, 0), (rows, 1)):
        if cuts:
            groups = _divide(units, [at for _, at in cuts], axis)
            return [block for group in groups for block in _reading_order(group)]
    # Bold, larger or raised text starts a little higher but still belongs to the same row.
    lanes: list[list[_Unit]] = []
    for unit in sorted(units, key=lambda item: item[1].y0):
        size = max(run.obj.size for run in (unit[0][0][0], lanes[-1][0][0][0][0])) if lanes else 0
        if lanes and unit[1].y0 - lanes[-1][0][1].y0 < 0.5 * size:
            lanes[-1].append(unit)
        else:
            lanes.append([unit])
    ordered = [unit for lane in lanes for unit, _ in sorted(lane, key=lambda item: item[1].x0)]
    return [block for unit in ordered for block in unit]


def _is_prose(units: list[_Unit]) -> bool:
    """Whether most lines are parts of longer sentences."""
    runs = [run for unit, _ in units for block in unit for run in block]
    return len(runs) > 2 and (
        median(len(run.text.split()) for run in runs) >= 5
        or sum(run.text[0].islower() for run in runs) >= 0.4 * len(runs)
        or _are_wrapped(runs)
    )


def _gaps(units: list[_Unit], axis: int) -> list[tuple[float, float]]:
    """Empty bands across all units: (size, position)."""
    spans = sorted((box[axis], box[axis + 2]) for _, box in units)
    gaps, end = [], spans[0][1]
    for low, high in spans[1:]:
        if low > end:
            gaps.append((low - end, (low + end) / 2))
        end = max(end, high)
    return gaps


def _divide(units: list[_Unit], cuts: list[float], axis: int) -> list[list[_Unit]]:
    groups: list[list[_Unit]] = [[] for _ in range(len(cuts) + 1)]
    for unit in units:
        groups[sum(unit[1][axis] >= cut for cut in cuts)].append(unit)
    return [group for group in groups if group]


# Header and footer


def mark_regions(boxes: list[Box], area: Box) -> list[str]:
    """Header, body or footer for each box.

    The header is the first band of text, if a clear gap follows it inside the top margin; the
    footer is the same from below. Text that runs on into the body belongs to the body.
    """
    result = ["body"] * len(boxes)
    for name, near, far, sign in (("header", 1, 3, 1), ("footer", 3, 1, -1)):
        band: list[int] = []
        edge = 0.0
        for index in sorted(range(len(boxes)), key=lambda i: boxes[i][near] * sign):
            box = boxes[index]
            if band and (box[near] - edge) * sign > 0.8 * box.height:
                break
            edge = box[far] if not band else max(edge * sign, box[far] * sign) * sign
            band.append(index)
        depth = edge if sign > 0 else area.height - edge
        if depth <= 0.15 * area.height:
            for index in band:
                result[index] = name
    return result
