"""The style part and the theme of an .xlsx workbook, resolved to plain styles."""

from dataclasses import dataclass, field, fields, replace
from xml.etree import ElementTree as ET

from app.extractors.spreadsheet.colors import (
    INDEXED_COLORS,
    OFFICE_THEME,
    blend,
    channels,
    from_channels,
    from_hex,
    tinted,
)
from app.extractors.spreadsheet.model import Edge, Style
from app.extractors.spreadsheet.numfmt import BUILTIN_FORMATS
from app.extractors.spreadsheet.package import is_on, to_float, to_int

Overlay = dict[str, object]
"""Style attributes that replace those of a cell; empty means nothing changes."""

_PATTERN_SHARE = {
    "darkGray": 0.75, "mediumGray": 0.5, "lightGray": 0.25, "gray125": 0.125, "gray0625": 0.0625,
    "darkHorizontal": 0.5, "darkVertical": 0.5, "darkDown": 0.5, "darkUp": 0.5, "darkGrid": 0.5,
    "darkTrellis": 0.75, "lightHorizontal": 0.25, "lightVertical": 0.25, "lightDown": 0.25,
    "lightUp": 0.25, "lightGrid": 0.4, "lightTrellis": 0.3,
}  # fmt: skip
"""Part of the area that a pattern covers with its foreground colour."""

_MAX_FORMAT_LENGTH = 1000
_THEME_ORDER = ("lt1", "dk1", "lt2", "dk2", "accent1", "accent2", "accent3", "accent4", "accent5", "accent6",
                "hlink", "folHlink")  # fmt: skip


@dataclass
class Palette:
    """Turns colour elements into ``#rrggbb``; None is the automatic colour."""

    theme: tuple[str, ...] = OFFICE_THEME
    indexed: tuple[str, ...] = INDEXED_COLORS
    line_widths: tuple[int, ...] = ()
    """Outline widths that shapes refer to by number."""

    @classmethod
    def from_theme(cls, root: ET.Element | None) -> "Palette":
        scheme = root.find(".//clrScheme") if root is not None else None
        if scheme is None:
            return cls()
        colors = list(OFFICE_THEME)
        for index, name in enumerate(_THEME_ORDER):
            entry = scheme.find(name)
            for value in entry if entry is not None else ():
                colors[index] = from_hex(value.get("lastClr") or value.get("val")) or colors[index]
        widths = tuple(to_int(line.get("w"), 9525) for line in root.findall(".//lnStyleLst/ln"))
        return cls(tuple(colors), line_widths=widths)

    def named(self, name: str) -> str | None:
        """A theme colour by its scheme name."""
        alias = {"tx1": "dk1", "bg1": "lt1", "tx2": "dk2", "bg2": "lt2"}.get(name, name)
        return self.theme[_THEME_ORDER.index(alias)] if alias in _THEME_ORDER else None

    def resolve(self, element: ET.Element | None) -> str | None:
        if element is None or is_on(element.get("auto")):
            return None
        color = None
        if (rgb := element.get("rgb")) is not None:
            color = from_hex(rgb)
        elif (theme := element.get("theme")) is not None:
            index = to_int(theme, -1)
            color = self.theme[index] if 0 <= index < len(self.theme) else None
        elif (indexed := element.get("indexed")) is not None:
            index = to_int(indexed, -1)
            color = self.indexed[index] if 0 <= index < len(self.indexed) else None
        return tinted(color, max(-1.0, min(1.0, to_float(element.get("tint"))))) if color else None


@dataclass
class StyleSheet:
    palette: Palette
    cells: list[Style] = field(default_factory=lambda: [Style()])
    overlays: list[Overlay] = field(default_factory=list)
    """Differential formats, used by conditional formatting and custom table styles."""
    table_styles: dict[str, dict[str, tuple[Overlay, int]]] = field(default_factory=dict)
    """Custom table styles: region name to its overlay and stripe size."""
    default: Style = field(default_factory=Style)
    """Style of cells that name none; unlike the others it follows the workbook's default font."""

    def cell(self, index: int) -> Style:
        return self.cells[index] if 0 <= index < len(self.cells) else self.default


def read_styles(root: ET.Element | None, palette: Palette) -> StyleSheet:
    if root is None:
        return StyleSheet(palette)
    custom = [from_hex(item.get("rgb")) for item in root.findall("colors/indexedColors/rgbColor")]
    if custom:
        merged = [color or fallback for color, fallback in zip(custom, INDEXED_COLORS, strict=False)]
        palette = replace(palette, indexed=tuple(merged) + INDEXED_COLORS[len(merged) :])

    formats = dict(BUILTIN_FORMATS)
    for item in root.findall("numFmts/numFmt"):
        formats[to_int(item.get("numFmtId"), -1)] = _format_code(item)
    fonts = [read_font(item, palette) for item in root.findall("fonts/font")]
    fills = [read_fill(item, palette) for item in root.findall("fills/fill")]
    borders = [_read_border(item, palette) for item in root.findall("borders/border")]

    def pick(items: list[Overlay], index: str | None) -> Overlay:
        position = to_int(index)
        return items[position] if 0 <= position < len(items) else {}

    sheet = StyleSheet(palette, cells=[])
    for item in root.findall("cellXfs/xf"):
        attributes: Overlay = {
            **pick(fonts, item.get("fontId")),
            "fill": pick([{"fill": fill} for fill in fills], item.get("fillId")).get("fill"),
            **pick(borders, item.get("borderId")),
            **_read_alignment(item.find("alignment")),
            "number_format": formats.get(to_int(item.get("numFmtId")), "General"),
        }
        sheet.cells.append(Style(**attributes))
    sheet.default = sheet.cells[0] if sheet.cells else Style(**(fonts[0] if fonts else {}))
    sheet.cells = sheet.cells or [sheet.default]
    sheet.overlays = [_read_overlay(item, palette) for item in root.findall("dxfs/dxf")]
    for item in root.findall("tableStyles/tableStyle"):
        sheet.table_styles[item.get("name", "")] = {
            part.get("type", ""): (
                pick(sheet.overlays, part.get("dxfId", "-1")),
                max(1, to_int(part.get("size"), 1)),
            )
            for part in item.findall("tableStyleElement")
        }
    return sheet


def _format_code(item: ET.Element) -> str:
    code = item.get("formatCode") or "General"
    return code if len(code) <= _MAX_FORMAT_LENGTH else "General"


def read_font(element: ET.Element, palette: Palette) -> Overlay:
    """Font attributes that the element states. Shared by fonts and rich text runs."""
    out: Overlay = {}
    for item in element:
        value = item.get("val")
        match item.tag:
            case "name" | "rFont":
                out["font_name"] = value or "Calibri"
            case "sz":
                out["font_size"] = max(1.0, min(409.0, to_float(value, 11)))
            case "b":
                out["bold"] = is_on(value, True)
            case "i":
                out["italic"] = is_on(value, True)
            case "strike":
                out["strike"] = is_on(value, True)
            case "u":
                out["underline"] = value != "none"
            case "color":
                out["color"] = palette.resolve(item)
    return out


def read_fill(element: ET.Element, palette: Palette, *, differential: bool = False) -> str | None:
    """One colour for a fill; patterns and gradients become the colour they average to."""
    if (gradient := element.find("gradientFill")) is not None:
        stops = [palette.resolve(item) for item in gradient.findall("stop/color")]
        parts = [channels(color) for color in stops if color]
        return from_channels(*(sum(c) / len(parts) for c in zip(*parts, strict=True))) if parts else None
    pattern = element.find("patternFill")
    if pattern is None:
        return None
    kind = pattern.get("patternType")
    foreground = palette.resolve(pattern.find("fgColor"))
    background = palette.resolve(pattern.find("bgColor"))
    if differential and kind in (None, "solid"):  # these keep a solid colour in bgColor
        return background or foreground
    if kind in (None, "none"):
        return None
    if kind == "solid":
        return foreground or background
    return blend(foreground or "#000000", background or "#ffffff", _PATTERN_SHARE.get(kind, 0.5))


def _read_border(element: ET.Element, palette: Palette) -> Overlay:
    out: Overlay = {}
    for side, aliases in (("left", ("left", "start")), ("right", ("right", "end")), ("top", ("top",)), ("bottom", ("bottom",))):  # fmt: skip
        item = next((found for name in aliases if (found := element.find(name)) is not None), None)
        out[side] = _read_edge(item, palette)
    diagonal = _read_edge(element.find("diagonal"), palette)
    if diagonal and is_on(element.get("diagonalUp")):
        out["diagonal_up"] = diagonal
    if diagonal and is_on(element.get("diagonalDown")):
        out["diagonal_down"] = diagonal
    return out


def _read_edge(element: ET.Element | None, palette: Palette) -> Edge | None:
    style = element.get("style", "none") if element is not None else "none"
    return None if style == "none" else Edge(style, palette.resolve(element.find("color")) or "#000000")


def _read_alignment(element: ET.Element | None) -> Overlay:
    if element is None:
        return {}
    return {
        "horizontal": element.get("horizontal", "general"),
        "vertical": element.get("vertical", "bottom"),
        "indent": max(0, min(250, to_int(element.get("indent")))),
        "wrap": is_on(element.get("wrapText")),
        "shrink": is_on(element.get("shrinkToFit")),
        "rotation": to_int(element.get("textRotation")) % 256,
    }


def _read_overlay(element: ET.Element, palette: Palette) -> Overlay:
    out: Overlay = {}
    if (font := element.find("font")) is not None:
        out |= {key: value for key, value in read_font(font, palette).items() if value is not None}
    if (fill := element.find("fill")) is not None and (color := read_fill(fill, palette, differential=True)):
        out["fill"] = color
    if (border := element.find("border")) is not None:
        out |= {key: value for key, value in _read_border(border, palette).items() if value}
        for inner in ("vertical", "horizontal"):  # table styles only
            if edge := _read_edge(border.find(inner), palette):
                out[f"inner_{inner}"] = edge
    if (number_format := element.find("numFmt")) is not None:
        out["number_format"] = _format_code(number_format)
    return out


STYLE_FIELDS = frozenset(item.name for item in fields(Style))
