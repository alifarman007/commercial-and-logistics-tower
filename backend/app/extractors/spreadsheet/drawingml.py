"""Pictures, text boxes, lines and charts that float above the cells of an .xlsx sheet."""

from collections import Counter
from dataclasses import dataclass, replace
from typing import NamedTuple
from xml.etree import ElementTree as ET

from app.extractors.spreadsheet.colors import blend_light, channels, from_channels, from_hex, tinted
from app.extractors.spreadsheet.model import Anchor, Drawing, Style
from app.extractors.spreadsheet.package import READ_ERRORS, Package, Relationship, is_on, to_float, to_int
from app.extractors.spreadsheet.xlsx_styles import Palette, StyleSheet

_EMU = 12700
"""English Metric Units in a point."""
_MAX_DEPTH = 10
_DASHES = {"dot": "dotted", "sysDot": "dotted", "solid": "solid"}
_PRESET_COLORS = {"black": "#000000", "white": "#ffffff", "red": "#ff0000", "blue": "#0000ff",
                  "green": "#008000", "yellow": "#ffff00", "gray": "#808080", "orange": "#ffa500"}  # fmt: skip
_BOXES = {"rect", "textBox", "roundRect", "ellipse", "flowChartProcess", "flowChartAlternateProcess"}


class Area(NamedTuple):
    """Part of the anchored area, as fractions from its top left corner."""

    left: float = 0.0
    top: float = 0.0
    right: float = 1.0
    bottom: float = 1.0


@dataclass(slots=True)
class _Place:
    start: Anchor
    end: Anchor | None
    width: float
    height: float


class _Reader:
    def __init__(self, package: Package, links: dict[str, Relationship], styles: StyleSheet) -> None:
        self._package = package
        self._links = links
        self._palette: Palette = styles.palette
        self._base = Style(font_name=styles.default.font_name, vertical="top", wrap=True)
        self.drawings: list[Drawing] = []
        self.missing: Counter[str] = Counter()

    def read(self, item: ET.Element, place: _Place, area: Area, depth: int = 0) -> None:
        """Read one drawing object and, for groups, everything inside it."""
        properties = item.find(".//cNvPr")
        if depth > _MAX_DEPTH or (properties is not None and is_on(properties.get("hidden"))):
            return
        match item.tag:
            case "AlternateContent":
                branch = item.find("Fallback")
                if branch is None or not len(branch) or item.find("Choice//graphicFrame") is not None:
                    branch = item.find("Choice")
                for child in branch if branch is not None else ():
                    self.read(child, place, area, depth + 1)
            case "grpSp":
                for child in item:
                    if child.tag in ("sp", "pic", "cxnSp", "grpSp", "graphicFrame", "AlternateContent"):
                        self.read(child, place, _member_area(item, child, area), depth + 1)
            case "pic":
                self._picture(item, place, area)
            case "sp" | "cxnSp":
                self._shape(item, place, area)
            case "graphicFrame":
                uri = (data.get("uri") or "") if (data := item.find(".//graphicData")) is not None else ""
                self.missing["chart" if "chart" in uri else "object"] += 1
            case "contentPart":
                self.missing["object"] += 1

    def _picture(self, item: ET.Element, place: _Place, area: Area) -> None:
        blip = item.find("blipFill/blip")
        link = self._links.get(blip.get("embed", "")) if blip is not None else None
        if link is None or link.external or link.target not in self._package:
            self.missing["picture"] += 1
            return
        try:
            image = self._package.read(link.target)
        except READ_ERRORS:
            self.missing["picture"] += 1
            return
        crop = item.find("blipFill/srcRect")
        sides = ("l", "t", "r", "b")
        properties = item.find(".//cNvPr")
        drawing = self._drawing("picture", item, place, area)
        drawing.image = image
        if crop is not None:
            left, top, right, bottom = (max(0.0, to_int(crop.get(side)) / 100_000) for side in sides)
            if left + right < 1 and top + bottom < 1:
                drawing.crop = (left, top, right, bottom)
        if properties is not None:
            drawing.description = properties.get("descr") or None
        self.drawings.append(drawing)

    def _shape(self, item: ET.Element, place: _Place, area: Area) -> None:
        geometry = item.find("spPr/prstGeom")
        preset = geometry.get("prst", "rect") if geometry is not None else "custom"
        is_line = item.tag == "cxnSp" or preset in ("line", "straightConnector1")
        drawing = self._drawing("line" if is_line else "shape", item, place, area)
        self._outline(item, drawing)
        if is_line:
            frame = item.find("spPr/xfrm")
            if frame is not None:
                drawing.flipped = is_on(frame.get("flipV")) != is_on(frame.get("flipH"))
            if drawing.stroke:
                self.drawings.append(drawing)
            return
        self._text(item, drawing)
        if preset not in _BOXES:
            # The outline of an arrow or a star is not a box; its text and fill colour still matter.
            drawing.stroke = None
            if not drawing.text:
                self.missing["shape"] += 1
                return
        drawing.radius = 0.17 if preset in ("roundRect", "flowChartAlternateProcess") else 0.0
        drawing.ellipse = preset == "ellipse"
        if drawing.text or drawing.fill or drawing.stroke:
            self.drawings.append(drawing)

    def _drawing(self, kind, item: ET.Element, place: _Place, area: Area) -> Drawing:
        drawing = Drawing(kind, place.start, place.end, place.width, place.height, box=tuple(area))
        frame = item.find("spPr/xfrm")
        if frame is not None:
            drawing.rotation = to_int(frame.get("rot")) / 60_000 % 360
            extent = frame.find("ext")
            if drawing.rotation and extent is not None:  # anchors of turned objects hold no size
                drawing.width = to_int(extent.get("cx")) / _EMU
                drawing.height = to_int(extent.get("cy")) / _EMU
        return drawing

    def _outline(self, item: ET.Element, drawing: Drawing) -> None:
        """Fill and border: stated on the shape, or taken from the shape style it refers to."""
        shape, style = item.find("spPr"), item.find("style")
        drawing.fill = self._paint(shape, style, "fillRef")
        line = shape.find("ln") if shape is not None else None
        drawing.stroke = self._paint(line, style, "lnRef")
        width = line.get("w") if line is not None else None
        reference = style.find("lnRef") if style is not None else None
        level = to_int(reference.get("idx")) if reference is not None else 0
        usual = self._palette.line_widths[level - 1] if 0 < level <= len(self._palette.line_widths) else 9525
        drawing.stroke_width = min(50.0, max(0.25, to_int(width, usual) / _EMU))
        dash = line.find("prstDash") if line is not None else None
        drawing.stroke_style = "solid" if dash is None else _DASHES.get(dash.get("val", ""), "dashed")

    def _paint(self, element: ET.Element | None, style: ET.Element | None, reference: str) -> str | None:
        if element is not None:
            if element.find("noFill") is not None:
                return None
            if (solid := element.find("solidFill")) is not None:
                return self._color(solid)
            stops = [color for stop in element.findall("gradFill/gsLst/gs") if (color := self._color(stop))]
            if stops:
                totals = zip(*map(channels, stops), strict=True)
                return from_channels(*(sum(total) / len(stops) for total in totals))
        fallback = style.find(reference) if style is not None else None
        if fallback is None or fallback.get("idx") == "0":
            return None
        return self._color(fallback)

    def _color(self, parent: ET.Element | None) -> str | None:
        element = next(iter(parent), None) if parent is not None else None
        if element is None:
            return None
        value = element.get("val", "")
        match element.tag:
            case "srgbClr":
                color = from_hex(value)
            case "schemeClr":
                color = self._palette.named(value)
            case "sysClr":
                color = from_hex(element.get("lastClr")) or ("#ffffff" if value == "window" else "#000000")
            case "prstClr":
                color = _PRESET_COLORS.get(value)
            case _:
                color = None
        if color is None:
            return None
        amounts = {item.tag: to_int(item.get("val")) / 100_000 for item in element}
        if "lumMod" in amounts:
            color = tinted(color, amounts["lumMod"] - 1)
        if "lumOff" in amounts and amounts["lumOff"] < 1:
            # Lightness L * mod + off; as a tint t of the darkened colour: L' (1 - t) + t.
            light = (max(channels(color)) + min(channels(color))) / 510
            if light < 1:
                color = tinted(color, min(1.0, amounts["lumOff"] / (1 - light)))
        if "shade" in amounts:
            color = blend_light(color, "#000000", amounts["shade"])
        if "tint" in amounts:
            color = blend_light(color, "#ffffff", amounts["tint"])
        return color

    def _text(self, item: ET.Element, drawing: Drawing) -> None:
        body = item.find("txBody")
        if body is None:
            return
        weights: Counter[int] = Counter()
        properties: list[ET.Element | None] = []
        lines = []
        align = None
        for paragraph in body.findall("p"):
            line = ""
            settings = paragraph.find("pPr")
            align = align or (settings.get("algn") if settings is not None else None)
            for run in paragraph:
                if run.tag in ("r", "fld"):
                    text = run.findtext("t") or ""
                    line += text
                    properties.append(run.find("rPr"))
                    weights[len(properties) - 1] = len(text.strip())
                elif run.tag == "br":
                    line += "\n"
            lines.append(line)
        drawing.text = "\n".join(lines).strip("\n")
        if not drawing.text.strip():
            drawing.text = ""
            return
        settings = body.find("bodyPr")
        anchor = settings.get("anchor", "t") if settings is not None else "t"
        vertical = settings.get("vert", "horz") if settings is not None else "horz"
        drawing.style = replace(
            self._run_style(properties[weights.most_common(1)[0][0]], item.find("style/fontRef")),
            horizontal={"ctr": "center", "r": "right", "just": "justify"}.get(align or "", "left"),
            vertical={"ctr": "center", "b": "bottom"}.get(anchor, "top"),
            wrap=settings is None or settings.get("wrap") != "none",
            rotation={"vert270": 90, "vert": 180}.get(vertical, 0),
        )

    def _run_style(self, properties: ET.Element | None, reference: ET.Element | None) -> Style:
        style = replace(self._base, color=self._color(reference))
        if properties is None:
            return style
        latin = properties.find("latin")
        family = latin.get("typeface", "") if latin is not None else ""
        return replace(
            style,
            font_name=family if family and not family.startswith("+") else style.font_name,
            font_size=max(1.0, min(400.0, to_float(properties.get("sz"), 1100) / 100)),
            bold=is_on(properties.get("b")),
            italic=is_on(properties.get("i")),
            underline=properties.get("u", "none") != "none",
            strike=properties.get("strike", "noStrike") != "noStrike",
            color=self._color(properties.find("solidFill")) or style.color,
        )


def read_drawings(package: Package, path: str, styles: StyleSheet) -> tuple[list[Drawing], list[str]]:
    """Everything one drawing part holds that can be drawn, and warnings about the rest."""
    reader = _Reader(package, package.relationships(path), styles)
    for anchor in package.xml(path):
        place = _place(anchor)
        if place is None:
            continue
        for item in anchor:
            if item.tag not in ("from", "to", "pos", "ext", "clientData"):
                reader.read(item, place, Area())
    return reader.drawings, missing_warnings(reader.missing)


def missing_warnings(missing: Counter[str]) -> list[str]:
    """One plain sentence for each kind of drawing that is left out."""
    return [
        f"This sheet has {count} {kind}{'s' if count > 1 else ''} that cannot be shown."
        for kind, count in sorted(missing.items())
    ]


def _place(anchor: ET.Element) -> _Place | None:
    if anchor.tag == "absoluteAnchor":
        position = anchor.find("pos")
        x, y = (to_int(position.get(k)) / _EMU for k in ("x", "y")) if position is not None else (0.0, 0.0)
        start, end = Anchor(0, 0, x, y), None
    else:
        corners = [_corner(anchor.find(name)) for name in ("from", "to")]
        if corners[0] is None:
            return None
        start, end = corners[0], corners[1]
    extent = anchor.find("ext")
    width, height = (to_int(extent.get(k)) / _EMU for k in ("cx", "cy")) if extent is not None else (0.0, 0.0)
    return _Place(start, end, max(0.0, width), max(0.0, height))


def _corner(element: ET.Element | None) -> Anchor | None:
    if element is None:
        return None
    row, column, dy, dx = (to_int(element.findtext(name)) for name in ("row", "col", "rowOff", "colOff"))
    return Anchor(max(0, row) + 1, max(0, column) + 1, dx / _EMU, dy / _EMU)


def _member_area(group: ET.Element, child: ET.Element, area: Area) -> Area:
    """Where a member of a group lies, from the group's own coordinate system."""
    frame = group.find("grpSpPr/xfrm")
    place = child.find("grpSpPr/xfrm" if child.tag == "grpSp" else "spPr/xfrm")
    if place is None:
        place = child.find("xfrm")
    if frame is None or place is None:
        return area
    origin, size = frame.find("chOff"), frame.find("chExt")
    offset, extent = place.find("off"), place.find("ext")
    if origin is None or size is None or offset is None or extent is None:
        return area
    width, height = to_int(size.get("cx")) or 1, to_int(size.get("cy")) or 1
    left = (to_int(offset.get("x")) - to_int(origin.get("x"))) / width
    top = (to_int(offset.get("y")) - to_int(origin.get("y"))) / height
    right, bottom = left + to_int(extent.get("cx")) / width, top + to_int(extent.get("cy")) / height
    across, down = area.right - area.left, area.bottom - area.top
    return Area(
        area.left + left * across,
        area.top + top * down,
        area.left + right * across,
        area.top + bottom * down,
    )
