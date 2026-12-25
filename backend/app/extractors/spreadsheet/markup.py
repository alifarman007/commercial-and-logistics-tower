"""Reader for web pages saved as .xls: plain HTML tables and MHTML ("single file web page").

Many ERP systems export these. Values are shown exactly as the page writes them, so article numbers
keep their leading zeros.
"""

import base64
import binascii
import re
from collections import Counter
from collections.abc import Iterator
from dataclasses import dataclass, field, replace
from email import message_from_bytes
from email.message import Message
from html import unescape
from html.parser import HTMLParser
from pathlib import Path
from urllib.parse import unquote

from PIL import ImageColor

from app.extractors.spreadsheet.delimited import text_as_cell
from app.extractors.spreadsheet.drawingml import missing_warnings
from app.extractors.spreadsheet.encoding import decode
from app.extractors.spreadsheet.errors import damaged, empty_document, too_many_pages
from app.extractors.spreadsheet.model import (
    MAX_COLUMN,
    MAX_ROW,
    Anchor,
    Axis,
    Cell,
    Drawing,
    Edge,
    Range,
    Sheet,
    Style,
    Workbook,
)
from app.extractors.spreadsheet.spill import text_width

_VOID = {"br", "img", "col", "meta", "link", "hr", "input", "base", "area", "wbr"}
_SKIPPED = {"head", "script", "style", "title", "noscript", "template", "xml"}
_BLOCKS = {"p", "div", "h1", "h2", "h3", "h4", "h5", "h6", "li", "ul", "ol", "pre", "center", "section", "header",
           "footer", "address", "blockquote", "form", "fieldset", "dl", "dt", "dd"}  # fmt: skip
_CLOSES = {
    "tr": {"tr", "td", "th"}, "td": {"td", "th"}, "th": {"td", "th"}, "li": {"li"}, "p": {"p"},
    "thead": {"tr", "td", "th", "thead", "tbody"}, "tbody": {"tr", "td", "th", "thead", "tbody"},
    "tfoot": {"tr", "td", "th", "thead", "tbody"}, "option": {"option"},
}  # fmt: skip
"""Open elements that a new element ends although nobody wrote their end tag."""
_HEADING_SIZES = {"h1": 24.0, "h2": 18.0, "h3": 14.0, "h4": 12.0, "h5": 10.0, "h6": 8.0}
_FONT_SIZES = {"1": 7.5, "2": 10.0, "3": 12.0, "4": 13.5, "5": 18.0, "6": 24.0, "7": 36.0}
_NAMED_SIZES = {
    "xx-small": 7.0,
    "x-small": 7.5,
    "small": 10.0,
    "medium": 12.0,
    "large": 13.5,
    "x-large": 18.0,
}
_BORDER_STYLES = {"dotted": "dotted", "dashed": "dashed", "double": "double", "solid": ""}
_INHERITED = (
    "font_name",
    "font_size",
    "bold",
    "italic",
    "underline",
    "strike",
    "color",
    "horizontal",
    "vertical",
)
_SHEET_NAME = re.compile(r"<x:Name>(.*?)</x:Name>", re.IGNORECASE | re.DOTALL)
_RULE = re.compile(r"([^{}]+)\{([^{}]*)\}")
_MIN_WIDTH, _MAX_WIDTH = 48.0, 330.0
_MAX_SPAN = 1000
_CONDITIONAL = re.compile(r"<!\[(?:(?!-->)[^>])*>?")
"""Marks such as ``<![if !vml]>``. Browsers skip them; Python's parser fails on unknown ones."""
_CHARSET = re.compile(rb"charset\s*=\s*[\"']?([\w-]+)", re.IGNORECASE)
_FRAMESET = "Excel Workbook Frameset"


@dataclass(slots=True)
class Node:
    tag: str
    attributes: dict[str, str] = field(default_factory=dict)
    children: "list[Node | str]" = field(default_factory=list)

    def find_all(self, *tags: str) -> "Iterator[Node]":
        """Descendants with one of these tags, not looking inside a match."""
        stack = list(reversed(self.children))
        while stack:
            child = stack.pop()
            if isinstance(child, str):
                continue
            if child.tag in tags:
                yield child
            else:
                stack.extend(reversed(child.children))


def read_html(path: Path, max_cells: int, max_pages: int) -> Workbook:
    data = path.read_bytes()
    declared = _CHARSET.search(data[:4096])
    text = decode(data, declared[1].decode() if declared else None)
    if _FRAMESET in text:
        raise damaged(
            "This web page only points to its sheets, which are in a separate folder. "
            "Save the workbook as .xlsx and retry."
        )
    return _workbook([(None, text)], [], {}, max_cells, max_pages)


def read_mhtml(path: Path, max_cells: int, max_pages: int) -> Workbook:
    message = message_from_bytes(path.read_bytes())
    pages: list[str] = []
    resources: dict[str, bytes] = {}
    names: list[str] = []
    styles: list[str] = []
    for part in message.walk():
        payload = part.get_payload(decode=True)
        if not isinstance(payload, bytes):
            continue
        if part.get_content_type() == "text/html":
            text = _part_text(part, payload)
            names = names or [_plain_text(name) for name in _SHEET_NAME.findall(text)]
            # Excel adds a page that holds the frames, and one with the sheet tabs.
            is_sheet = _FRAMESET not in text and not _location(part).endswith("/tabstrip.htm")
            if is_sheet and re.search(r"<table\b", text, re.IGNORECASE):
                pages.append(text)
        elif part.get_content_type() == "text/css":
            styles.append(_part_text(part, payload))
        elif part.get_content_maintype() == "image":
            resources[_location(part).rpartition("/")[2]] = payload
            resources["cid:" + str(part.get("Content-ID", "")).strip("<>")] = payload
    if not pages:
        raise damaged("This web archive contains no table.")
    titles = names if len(names) == len(pages) else [None] * len(pages)
    return _workbook(list(zip(titles, pages, strict=True)), styles, resources, max_cells, max_pages)


def _location(part: Message) -> str:
    return str(part.get("Content-Location", ""))


def _part_text(part: Message, payload: bytes) -> str:
    return decode(payload, part.get_content_charset())


def _workbook(
    pages: list[tuple[str | None, str]],
    styles: list[str],
    resources: dict[str, bytes],
    max_cells: int,
    max_pages: int,
) -> Workbook:
    workbook = Workbook(sheets=[])
    for number, (name, text) in enumerate(pages, 1):
        named = _SHEET_NAME.search(text)
        title = name or (_plain_text(named[1]) if named else f"Sheet{number}")
        sheet = _PageReader(text, title, styles, resources).read()
        max_cells -= len(sheet.cells)
        if max_cells < 0:
            raise too_many_pages(max_pages)
        workbook.sheets.append(sheet)
    if not any(sheet.cells for sheet in workbook.sheets):
        raise empty_document()
    return workbook


def _plain_text(text: str) -> str:
    return " ".join(unescape(re.sub(r"<[^>]*>", "", text)).split()) or "Sheet"


class _TreeParser(HTMLParser):
    """Builds a tree and closes the elements that sloppy exports leave open."""

    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.root = Node("root")
        self._open = [self.root]
        self.styles: list[str] = []

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        if tag in _CLOSES:
            scope = ("table", "ul", "ol") if tag == "li" else ("table",)
            outermost = None
            for index in range(len(self._open) - 1, 0, -1):
                if self._open[index].tag in scope:
                    break
                if self._open[index].tag in _CLOSES[tag]:
                    outermost = index
            if outermost is not None:
                del self._open[outermost:]
        node = Node(tag, {name: value or "" for name, value in attrs})
        # Columns and cells stay: Excel hides whole columns this way, and the others must not move up.
        if tag in ("col", "td", "th") or not _is_hidden(node):
            self._open[-1].children.append(node)
        if tag not in _VOID and len(self._open) < 200:
            self._open.append(node)

    def handle_endtag(self, tag: str) -> None:
        for index in range(len(self._open) - 1, 0, -1):
            if self._open[index].tag == tag:
                del self._open[index:]
                return
            if self._open[index].tag == "table" and tag in ("td", "tr", "th", "tbody"):
                return

    def handle_data(self, data: str) -> None:
        if self._open[-1].tag == "style":
            self.styles.append(data)
        self._open[-1].children.append(data)


class _StyleRules:
    """The small part of CSS that spreadsheets saved as web pages use."""

    def __init__(self, sources: list[str]) -> None:
        self._rules: list[tuple[list[str], dict[str, str]]] = []
        text = re.sub(r"/\*.*?\*/|<!--|-->", "", "\n".join(sources), flags=re.DOTALL)
        for selectors, body in _RULE.findall(text):
            declarations = parse_declarations(body)
            for selector in selectors.split(","):
                if parts := selector.replace(">", " ").split():
                    self._rules.append((parts, declarations))
        self._cache: dict[tuple[str, ...], dict[str, str]] = {}

    def lookup(self, path: tuple[str, ...]) -> dict[str, str]:
        """Declarations for an element given as ``tag.class.class``, with its ancestors before it."""
        if path not in self._cache:
            found: dict[str, str] = {}
            for parts, declarations in self._rules:
                if _matches(parts[-1], path[-1]) and all(
                    any(_matches(part, ancestor) for ancestor in path[:-1]) for part in parts[:-1]
                ):
                    found |= declarations
            self._cache[path] = found
        return self._cache[path]


def _matches(selector: str, element: str) -> bool:
    tag, *classes = selector.lower().split(".")
    own_tag, *own_classes = element.split(".")
    return tag in ("", "*", own_tag) and set(classes) <= set(own_classes)


def parse_declarations(text: str) -> dict[str, str]:
    """``color:red; width:3pt`` as a dictionary."""
    pairs = (item.partition(":") for item in text.split(";"))
    return {name.strip().lower(): value.strip() for name, _, value in pairs if value.strip()}


class _PageReader:
    def __init__(self, text: str, name: str, styles: list[str], resources: dict[str, bytes]) -> None:
        parser = _TreeParser()
        parser.feed(_CONDITIONAL.sub("", text))
        parser.close()
        self._root = parser.root
        self._rules = _StyleRules(styles + parser.styles)
        self._resources = resources
        self._missing_pictures = 0
        self._unwrapped: set[tuple[int, int]] = set()
        """Cells whose text stays on one line and runs over empty neighbours when it is long."""
        self._row = 1
        self._widths: dict[int, float] = {}
        self._stated_widths: dict[int, float] = {}
        self.sheet = Sheet(
            name,
            Axis(15.0),
            Axis(_MIN_WIDTH),
            gridlines="DoNotDisplayGridlines" not in text,
            fit_rows=True,
        )

    def read(self) -> Sheet:
        base = Style(vertical="center")
        self._flow(self._root, base, ())
        for column in {*self._widths, *self._stated_widths}:
            needed = min(_MAX_WIDTH, max(_MIN_WIDTH, self._widths.get(column, 0.0)))
            self.sheet.columns.sizes[column] = self._stated_widths.get(column) or needed
        self._wrap_long_texts()
        if self._missing_pictures:
            self.sheet.warnings += missing_warnings(Counter(picture=self._missing_pictures))
        return self.sheet

    def _wrap_long_texts(self) -> None:
        merged = {(area.top, area.left): area for area in self.sheet.merges}
        for key, cell in self.sheet.cells.items():
            if cell.kind != "text" or cell.style.wrap or key in self._unwrapped:
                continue
            area = merged.get(key, Range(*key, *key))
            room = sum(self.sheet.columns.size(c) for c in range(area.left, area.right + 1)) - 3
            if text_width(cell.shown.text, cell.style) > room:
                cell.style = replace(cell.style, wrap=True)

    def _flow(self, node: Node, style: Style, path: tuple[str, ...]) -> None:
        """Lay out content from top to bottom: text lines take a row, tables take their rows."""
        line: list[str] = []
        line_style = style

        def flush() -> None:
            text = _tidy("".join(line))
            line.clear()
            for part in text.split("\n") if text else ():
                if part:
                    self.sheet.cells[self._row, 1] = _as_text(text_as_cell(part, line_style))
                    self._unwrapped.add((self._row, 1))
                    self._row += 1

        for child in node.children:
            if isinstance(child, str):
                line.append(child)
                continue
            if child.tag in _SKIPPED:
                continue
            child_style, child_path = self._styled(child, style, path)
            if child.tag == "table":
                flush()
                self._table(child, child_style, child_path)
            elif child.tag == "br":
                line.append("\n")
            elif child.tag == "img":
                flush()
                self._picture(child, self._row, 1)
            elif child.tag in _BLOCKS or any(True for _ in child.find_all("table", "img", *_BLOCKS)):
                flush()
                self._flow(child, child_style, child_path)
            else:
                if not _tidy("".join(line)):
                    line_style = child_style
                line.append(self._text(child))
        flush()

    # --- tables ----------------------------------------------------------------------------------

    def _table(self, table: Node, style: Style, path: tuple[str, ...]) -> None:
        if any(_is_grid(inner) for cell in table.find_all("td", "th") for inner in cell.find_all("table")):
            for cell in table.find_all("td", "th"):  # a table that only arranges other tables
                self._flow(cell, *self._styled(cell, style, path))
            return
        bordered = table.attributes.get("border", "0").strip() not in ("0", "")
        for caption in table.find_all("caption"):
            self._flow(caption, *self._styled(caption, style, path))
        self._read_column_widths(table)
        busy: dict[int, int] = {}
        """Columns that a cell from a row above still covers, and up to which row."""
        last_rows = {id(row) for foot in table.find_all("tfoot") for row in foot.find_all("tr")}
        for row in sorted(table.find_all("tr"), key=lambda row: id(row) in last_rows):
            if self._row > MAX_ROW:
                return
            row_style, row_path = self._styled(row, style, path)
            if _property(row, self._rules.lookup(row_path), "display") == "none":
                self.sheet.rows.hidden.add(self._row)
            if height := _length(_property(row, self._rules.lookup(row_path), "height")):
                self.sheet.rows.sizes[self._row] = min(409.5, height)
            column = 1
            for cell in row.find_all("td", "th"):
                while busy.get(column, 0) >= self._row:
                    column += 1
                if _is_hidden(cell) and column not in self.sheet.columns.hidden:
                    continue
                across = _span(cell.attributes.get("colspan"))
                down = _span(cell.attributes.get("rowspan"))
                if column + across - 1 > MAX_COLUMN:
                    break
                area = Range(self._row, column, min(MAX_ROW, self._row + down - 1), column + across - 1)
                for covered in range(area.left, area.right + 1):
                    busy[covered] = area.bottom
                self._cell(cell, area, row_style, row_path, bordered)
                column += across
            self._row += 1
        self._row = max([self._row, *(last + 1 for last in busy.values())])

    def _cell(self, node: Node, area: Range, row_style: Style, path: tuple[str, ...], bordered: bool) -> None:
        sheet, key = self.sheet, (area.top, area.left)
        style, own_path = self._styled(node, row_style, path)
        style = replace(style, fill=style.fill or row_style.fill)
        if bordered and not style.has_border:
            line = Edge("thin")
            style = replace(style, left=line, right=line, top=line, bottom=line)
        text = _tidy(self._text(node))
        # Formatting often sits on a single element inside the cell, such as <td><b>...</b></td>.
        inner, inner_path = node, own_path
        while len(only := [c for c in inner.children if not isinstance(c, str) or c.strip()]) == 1:
            if isinstance(only[0], str) or only[0].tag in ("img", "br"):
                break
            inner = only[0]
            fill, borders = style.fill, style
            style, inner_path = self._styled(inner, style, inner_path)
            style = replace(
                style,
                fill=style.fill or fill,
                left=borders.left,
                right=borders.right,
                top=borders.top,
                bottom=borders.bottom,
            )
        for picture, left, top in _pictures(node):
            self._picture(picture, *key, left, top)
        declared = self._rules.lookup(own_path) | parse_declarations(node.attributes.get("style", ""))
        if "colspan" in declared.get("mso-ignore", ""):  # Excel's way to write a run of single cells
            if style.matters_when_empty:
                sheet.blanks.update(dict.fromkeys(area.cells(), style))
            area = Range(*key, area.bottom, area.left)
        if area.top != area.bottom or area.left != area.right:
            sheet.merges.append(area)
            if style.matters_when_empty:
                sheet.blanks.update(dict.fromkeys(area.cells(), style))
        if node.tag == "th":
            sheet.headers.add(key)
        if area.left == area.right and "colspan" not in declared.get("mso-ignore", ""):
            width = _length(declared.get("width") or node.attributes.get("width", ""))
            if width:
                self._stated_widths[area.left] = max(
                    self._stated_widths.get(area.left, 0.0), min(width, 1000.0)
                )
        if "nowrap" in node.attributes or declared.get("white-space") == "nowrap":
            self._unwrapped.add(key)
        if text:
            cell = text_as_cell(text, style)
            if "@" in declared.get("mso-number-format", ""):
                cell = _as_text(cell)
            sheet.cells[key] = cell
            if area.left == area.right:
                needed = max(text_width(line, cell.style) for line in text.split("\n")) + 9
                self._widths[area.left] = max(self._widths.get(area.left, 0.0), needed)
        elif style.matters_when_empty:
            sheet.blanks[key] = style

    def _read_column_widths(self, table: Node) -> None:
        column = 1
        for item in table.find_all("col"):
            declared = parse_declarations(item.attributes.get("style", ""))
            width = _length(declared.get("width") or item.attributes.get("width", ""))
            for _ in range(_span(item.attributes.get("span"))):
                if declared.get("display") == "none":
                    self.sheet.columns.hidden.add(column)
                if width and column <= MAX_COLUMN:
                    self._stated_widths[column] = min(width, 1000.0)
                column += 1

    def _picture(self, node: Node, row: int, column: int, left: float = 1.5, top: float = 1.5) -> None:
        source = node.attributes.get("src", "")
        data = (
            _embedded(source)
            or self._resources.get(source)
            or self._resources.get(unquote(source).rpartition("/")[2])
        )
        if not data:
            self._missing_pictures += 1
            return
        width = _length(node.attributes.get("width", "")) or 96.0
        height = _length(node.attributes.get("height", "")) or 48.0
        self.sheet.drawings.append(
            Drawing(
                "picture",
                Anchor(row, column, left, top),
                width=width,
                height=height,
                image=data,
                description=node.attributes.get("alt") or None,
            )
        )

    # --- styles and text -------------------------------------------------------------------------

    def _styled(self, node: Node, parent: Style, path: tuple[str, ...]) -> tuple[Style, tuple[str, ...]]:
        classes = node.attributes.get("class", "").lower().split()
        path = (*path, ".".join([node.tag, *classes]))
        changes: dict[str, object] = {name: getattr(parent, name) for name in _INHERITED}
        changes |= _tag_style(node)
        declared = self._rules.lookup(path) | parse_declarations(node.attributes.get("style", ""))
        if declared:
            changes |= _declared_style(declared, float(changes["font_size"]))
        return Style(**changes), path

    def _text(self, node: Node) -> str:
        if node.tag in _SKIPPED:
            return ""
        parts = []
        for child in node.children:
            if isinstance(child, str):
                parts.append(re.sub(r"[ \t\r\n\f]+", " ", child) if node.tag != "pre" else child)
            elif child.tag == "br":
                parts.append("\n")
            elif child.tag == "input":
                parts.append(child.attributes.get("value", ""))
            else:
                text = self._text(child)
                parts.append(f"\n{text}\n" if child.tag in _BLOCKS else text)
        return "".join(parts)


def _is_hidden(node: Node) -> bool:
    """Whether a browser leaves the element out, or shows no text for it."""
    if node.tag == "input" and node.attributes.get("type", "").lower() in ("hidden", "checkbox", "radio"):
        return True
    style = parse_declarations(node.attributes.get("style", ""))
    return "hidden" in node.attributes or style.get("display", "").lower() == "none"


def _is_grid(table: Node) -> bool:
    """Whether a table holds more than one filled cell, so that its places mean something."""
    return sum(_has_text(cell) for cell in table.find_all("td", "th")) > 1


def _has_text(node: Node) -> bool:
    return any(
        bool(child.strip()) if isinstance(child, str) else child.tag not in _SKIPPED and _has_text(child)
        for child in node.children
    )


def _pictures(node: Node, left: float = 0.0, top: float = 0.0) -> Iterator[tuple[Node, float, float]]:
    """Pictures inside a cell, with the margins that Excel uses to say where they float."""
    for child in node.children:
        if isinstance(child, str):
            continue
        if child.tag == "img":
            yield child, left or 1.5, top or 1.5
            continue
        declared = parse_declarations(child.attributes.get("style", ""))
        yield from _pictures(
            child,
            left + _length(declared.get("margin-left", "")),
            top + _length(declared.get("margin-top", "")),
        )


def _as_text(cell: Cell) -> Cell:
    """The same cell as plain text, which is never aligned like a number."""
    cell.kind = "text"
    return cell


def _property(node: Node, declared: dict[str, str], name: str) -> str:
    own = parse_declarations(node.attributes.get("style", ""))
    return own.get(name) or declared.get(name) or node.attributes.get(name, "")


def _tag_style(node: Node) -> dict[str, object]:
    """Formatting that comes from the tag and from HTML attributes older than CSS."""
    changes: dict[str, object] = {}
    attributes = node.attributes
    match node.tag:
        case "th":
            changes |= {"bold": True, "horizontal": "center"}
        case "b" | "strong":
            changes["bold"] = True
        case "i" | "em":
            changes["italic"] = True
        case "u":
            changes["underline"] = True
        case "s" | "strike" | "del":
            changes["strike"] = True
        case "center":
            changes["horizontal"] = "center"
        case "font":
            if size := _FONT_SIZES.get(attributes.get("size", "").strip()):
                changes["font_size"] = size
            if face := attributes.get("face"):
                changes["font_name"] = _family(face)
            if color := css_color(attributes.get("color", "")):
                changes["color"] = color
        case tag if tag in _HEADING_SIZES:
            changes |= {"bold": True, "font_size": _HEADING_SIZES[tag]}
    if fill := css_color(attributes.get("bgcolor", "")):
        changes["fill"] = fill
    if node.tag != "table" and (align := attributes.get("align", "").lower()) in _ALIGNMENTS:
        changes["horizontal"] = _ALIGNMENTS[align]
    if (vertical := attributes.get("valign", "").lower()) in _VERTICALS:
        changes["vertical"] = _VERTICALS[vertical]
    return changes


_ALIGNMENTS = {"left": "left", "center": "center", "right": "right", "justify": "justify", "middle": "center"}
_VERTICALS = {"top": "top", "middle": "center", "center": "center", "bottom": "bottom", "baseline": "bottom"}


def _declared_style(declared: dict[str, str], parent_size: float) -> dict[str, object]:
    changes: dict[str, object] = {}
    for name, value in declared.items():
        lowered = value.lower()
        if name in ("background", "background-color"):
            if color := next((c for part in _color_parts(value) if (c := css_color(part))), None):
                changes["fill"] = color
        elif name == "color":
            changes["color"] = css_color(value)
        elif name == "font-weight":
            changes["bold"] = lowered.startswith("bold") or (lowered.isdigit() and int(lowered) >= 600)
        elif name == "font-style":
            changes["italic"] = lowered in ("italic", "oblique")
        elif name == "font-family":
            changes["font_name"] = _family(value)
        elif name == "font-size":
            changes["font_size"] = _NAMED_SIZES.get(lowered) or _font_size(lowered, parent_size)
        elif name in ("text-decoration", "text-decoration-line"):
            changes |= {"underline": "underline" in lowered, "strike": "line-through" in lowered}
        elif name == "text-align" and lowered in _ALIGNMENTS:
            changes["horizontal"] = _ALIGNMENTS[lowered]
        elif name == "vertical-align" and lowered in _VERTICALS:
            changes["vertical"] = _VERTICALS[lowered]
        elif name == "white-space" and lowered == "normal":
            changes["wrap"] = True
        elif name == "mso-rotate" and lowered.lstrip("-").isdigit():
            degrees = int(lowered)
            changes["rotation"] = degrees if 0 <= degrees <= 90 else 90 - degrees if -90 <= degrees < 0 else 0
        elif name in ("border", "border-left", "border-right", "border-top", "border-bottom"):
            sides = ("left", "right", "top", "bottom") if name == "border" else (name[7:],)
            changes |= dict.fromkeys(sides, _css_edge(value))
    return changes


def _color_parts(value: str) -> list[str]:
    return re.findall(r"rgba?\([^)]*\)|[^\s]+", value)


def css_color(value: str) -> str | None:
    """A CSS colour as ``#rrggbb``; None for transparent, automatic or unknown ones."""
    value = value.strip().lower().removesuffix("!important").strip()
    if not value or value in ("transparent", "none", "auto", "inherit", "windowtext", "window", "initial"):
        return None
    if re.fullmatch(r"[0-9a-f]{6}", value):
        value = "#" + value
    try:
        rgb = ImageColor.getrgb(value)
    except ValueError:
        return None
    return None if len(rgb) == 4 and rgb[3] == 0 else "#{:02x}{:02x}{:02x}".format(*rgb[:3])


def _css_edge(value: str) -> Edge | None:
    """``.5pt solid windowtext`` as a border line."""
    parts = _color_parts(value)
    kind = next((_BORDER_STYLES[p.lower()] for p in parts if p.lower() in _BORDER_STYLES), None)
    if kind is None or any(p.lower() == "none" for p in parts):
        return None
    width = next((size for p in parts if (size := _length(p))), 0.75)
    color = next((c for p in parts if (c := css_color(p))), "#000000")
    return Edge(kind or ("thin" if width < 1.2 else "medium" if width < 2 else "thick"), color)


def _length(value: str) -> float:
    """A CSS or HTML length in points; 0 when there is none or it is relative."""
    match = re.fullmatch(r"\s*(\d*\.?\d+)\s*(pt|px|in|cm|mm|)\s*(?:!important)?", value.lower())
    if not match:
        return 0.0
    factor = {"pt": 1.0, "in": 72.0, "cm": 28.35, "mm": 2.835}.get(match[2], 0.75)
    return min(5000.0, float(match[1]) * factor)


def _font_size(value: str, parent: float) -> float:
    if match := re.fullmatch(r"(\d*\.?\d+)(%|em|rem)", value):
        size = float(match[1]) * (parent / 100 if match[2] == "%" else parent if match[2] == "em" else 12.0)
    else:
        size = _length(value) or parent
    return max(1.0, min(400.0, size))


def _family(value: str) -> str:
    return value.split(",")[0].strip().strip("'\"") or "Calibri"


def _span(value: str | None) -> int:
    try:
        return max(1, min(_MAX_SPAN, int(value or 1)))
    except ValueError:
        return 1


def _tidy(text: str) -> str:
    """Collapse spaces the way a browser does, keeping line breaks."""
    lines = [" ".join(line.replace("\u00a0", " ").split(" ")).strip() for line in text.split("\n")]
    return re.sub(r"\n{3,}", "\n\n", "\n".join(re.sub(r"[ \t\r\f]+", " ", line) for line in lines)).strip()


def _embedded(source: str) -> bytes | None:
    """Bytes of a ``data:`` address."""
    header, _, payload = source.partition(",")
    if not header.lower().startswith("data:image/") or not header.lower().endswith(";base64"):
        return None
    try:
        return base64.b64decode(payload)
    except (binascii.Error, ValueError):
        return None
