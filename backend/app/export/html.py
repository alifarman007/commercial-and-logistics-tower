"""Turn page layouts into one self-contained HTML document that looks like the source.

The output has no scripts and no external requests, so it can be opened, printed, or embedded in
any frontend. All text is real text: it can be selected and copied.
"""

from collections.abc import Callable, Iterable
from html import escape

from app.export.fonts import css_font_stack, text_width
from app.schemas.layout import (
    BBox,
    Element,
    ImageElement,
    LineElement,
    PageLayout,
    PathElement,
    RectElement,
    TextElement,
)

ImageLoader = Callable[[ImageElement], str | None]
"""Returns the ``src`` for a picture, normally a data URI, or None when it is unavailable."""

_DASHES = {"dashed": (3, 2), "dotted": (1, 1.5)}

# .t is one line of text. The SVG inside stretches it to its exact width. The two blocks around it make
# browsers put a line break between copied lines; SVG text alone would be copied as one long word.
# Office programs ignore the SVG and take font and colour from the outer block. Stylesheet rules are
# not copied along with SVG, so .light is only light here and stays readable when pasted on white.
# unicode-bidi:plaintext lets every text run in its own direction, for Arabic, Hebrew and Urdu.
_CSS = """
*{box-sizing:border-box}
body{margin:0;background:#e9ebee;font-family:Arial,sans-serif}
.page{position:relative;overflow:hidden;margin:16px auto;box-shadow:0 1px 6px rgba(0,0,0,.25)}
.page>svg{position:absolute;left:0;top:0;pointer-events:none;overflow:visible}
.t{position:absolute;white-space:pre;color:#000}
.t svg{display:block;overflow:visible}
.t text{white-space:pre;unicode-bidi:plaintext;cursor:text;user-select:text;-webkit-user-select:text}
.light text{fill:var(--ink)}
.box{position:absolute;display:flex;white-space:pre;line-height:1.2;padding:0 1.5pt}
.box>span{flex:0 1 auto;max-width:100%;unicode-bidi:plaintext}
.box.nowrap>span{flex-shrink:0;max-width:none}
.box.wrap{white-space:pre-wrap;overflow-wrap:anywhere}
.box.wrap>span,.box.justify>span{width:100%}
.box.clip{overflow:hidden}
@media screen{.thin{stroke-width:.75px}}
.note{padding:36pt;font-size:12pt;color:#8a1c1c}
@media print{body{background:none}
.page{margin:0;box-shadow:none;break-after:page;-webkit-print-color-adjust:exact;print-color-adjust:exact}}
""".strip()


def render_html(pages: Iterable[PageLayout], *, title: str, load_image: ImageLoader) -> str:
    """Render pages one below the other."""
    return page_start(title) + "\n".join(render_page(page, load_image) for page in pages) + PAGE_END


def page_start(title: str) -> str:
    """Everything before the first page. End the document with PAGE_END."""
    return (
        '<!DOCTYPE html>\n<html><head><meta charset="utf-8">'
        '<meta name="viewport" content="width=device-width,initial-scale=1">'
        f"<title>{escape(title)}</title><style>{_CSS}</style></head>\n<body>\n"
    )


PAGE_END = "\n</body></html>\n"


def render_page(page: PageLayout, load_image: ImageLoader) -> str:
    """Render one page as a positioned ``<section>`` that keeps the paint order of its elements."""
    layers = _Layers(page)
    for element in page.elements:
        if isinstance(element, TextElement):
            layers.add_text(
                _box_text(element) if element.fit == "box" else _line_text(element), element.bounds
            )
        elif isinstance(element, LineElement):
            layers.add_shape(_line(element), _extent(element))
        elif isinstance(element, RectElement):
            layers.add_shape(_rect(element), _extent(element))
        elif isinstance(element, PathElement):
            layers.add_shape(_path(element), _extent(element))
        elif src := load_image(element):
            layers.add_shape(_image(element, src), _extent(element))
            layers.add_text(_picture_text(element), _extent(element))
    return _section(page.page_number, page.width, page.height, page.background, layers.render())


def render_missing_page(page_number: int, note: str, width: float = 595, height: float = 842) -> str:
    """An empty sheet in the place of a page that has no content to show."""
    return _section(page_number, width, height, "#ffffff", f'<div class="note">{escape(note)}</div>')


def _section(number: int, width: float, height: float, background: str, content: str) -> str:
    # Each page is printed on a sheet of its own size, so nothing is cut off or split.
    return (
        f"<style>@page p{number}{{size:{_n(width)}pt {_n(height)}pt;margin:0}}"
        f'.page[data-page="{number}"]{{page:p{number}}}</style>'
        f'<section class="page" data-page="{number}" '
        f'style="width:{_n(width)}pt;height:{_n(height)}pt;background:{background}">{content}</section>'
    )


class _Layers:
    """Stacks SVG drawings and HTML text in paint order.

    A shape joins the last drawing when it touches no text that came after it. Otherwise a table
    drawn cell by cell would need thousands of drawings.
    """

    _BAND = 12.0

    def __init__(self, page: PageLayout) -> None:
        size = f"{_n(page.width)} {_n(page.height)}"
        self._open = f'<svg width="{_n(page.width)}pt" height="{_n(page.height)}pt" viewBox="0 0 {size}">'
        self._height = page.height
        self._parts: list[str | list[str]] = []
        self._drawing: list[str] | None = None
        self._texts: dict[int, list[BBox]] = {}  # since the last drawing began, by height on the page

    def add_text(self, html: str, box: BBox) -> None:
        if not html:
            return
        self._parts.append(html)
        for band in self._bands(box):
            self._texts.setdefault(band, []).append(box)

    def add_shape(self, svg: str, box: BBox) -> None:
        if self._drawing is None or self._covers_text(box):
            self._drawing = []
            self._parts.append(self._drawing)
            self._texts = {}
        self._drawing.append(svg)

    def render(self) -> str:
        return "".join(
            part if isinstance(part, str) else f"{self._open}{''.join(part)}</svg>" for part in self._parts
        )

    def _bands(self, box: BBox) -> range:
        top, bottom = max(box.y, 0), min(box.y + box.height, self._height)
        return range(int(top // self._BAND), int(max(top, bottom) // self._BAND) + 1)

    def _covers_text(self, box: BBox) -> bool:
        margin = 2  # letters reach a little beyond their box
        return any(
            box.x < text.x + text.width + margin
            and text.x < box.x + box.width + margin
            and box.y < text.y + text.height + margin
            and text.y < box.y + box.height + margin
            for band in self._bands(box)
            for text in self._texts.get(band, ())
        )


def _extent(element: Element) -> BBox:
    """The area that a shape can cover, including the width of its lines."""
    if isinstance(element, LineElement):
        left, right = sorted((element.x1, element.x2))
        top, bottom = sorted((element.y1, element.y2))
        reach = max(element.width, 1.5)
    elif isinstance(element, ImageElement):
        box = element.bounds
        left, top, right, bottom, reach = box.x, box.y, box.x + box.width, box.y + box.height, 0
    else:
        box = element.bbox
        left, top, right, bottom = box.x, box.y, box.x + box.width, box.y + box.height
        reach = element.stroke_width
    return BBox(
        x=left - reach, y=top - reach, width=right - left + 2 * reach, height=bottom - top + 2 * reach
    )


def _n(value: float) -> str:
    return f"{value:.2f}".rstrip("0").rstrip(".")


def _place(box: BBox, degrees: float) -> str:
    turn = f";transform:rotate({_n(degrees)}deg)" if degrees else ""
    return f"left:{_n(box.x)}pt;top:{_n(box.y)}pt;width:{_n(box.width)}pt;height:{_n(box.height)}pt{turn}"


# --- text ---------------------------------------------------------------------------------------


def _line_text(element: TextElement) -> str:
    box, style = element.bbox, element.style
    if not element.text.strip():
        return ""
    baseline = element.baseline if element.baseline is not None else box.height * 0.79
    light = _is_light(style.color)
    ink = "#000000" if light else style.color
    attributes = [f'y="{_n(baseline)}" font-size="{_n(style.font_size)}" fill="{ink}"']
    if style.letter_spacing:
        attributes.append(f'letter-spacing="{_n(style.letter_spacing)}"')
    if style.word_spacing:
        attributes.append(f'word-spacing="{_n(style.word_spacing)}"')
    # Browsers add the letter spacing after the last letter too.
    if (length := box.width + style.letter_spacing) > 0 and box.width > 0:
        attributes.append(f'textLength="{_n(length)}" lengthAdjust="spacingAndGlyphs"')
    if style.opacity < 1:
        attributes.append(f'fill-opacity="{_n(style.opacity)}"')
    if decoration := _decoration(style.underline, style.strikethrough):
        attributes.append(f'text-decoration="{decoration}"')
    css = [_place(box, element.rotation), _font(element)]
    if light:
        css.append(f"--ink:{style.color}")
    elif ink != "#000000":
        css.append(f"color:{ink}")
    if style.background:
        css.append(f"background:{style.background}")
    return _block(element.id, css, box, _svg_text(attributes, element.text), light=light)


def _picture_text(element: ImageElement) -> str:
    """The words inside a logo or stamp, invisible on top of it, so they can be selected and copied."""
    box = element.bbox
    lines = [line for line in (element.text or "").splitlines() if line.strip()]
    if not lines or box.width < 1 or box.height < 1:
        return ""
    step = box.height / len(lines)
    size = max(min(step * 0.8, box.width / max(text_width(line, 1) for line in lines)), 0.5)
    blocks = []
    for number, line in enumerate(lines):
        place = BBox(x=0, y=number * step, width=box.width, height=step)
        attributes = [f'y="{_n(step / 2 + size * 0.35)}" font-size="{_n(size)}" fill-opacity="0"']
        css = [_place(place, 0), f"font-size:{_n(size)}pt"]
        blocks.append(_block("", css, place, _svg_text(attributes, line)))
    return f'<div class="t" style="{_place(box, element.rotation)}">{"".join(blocks)}</div>'


def _block(element_id: str, css: list[str], box: BBox, text: str, *, light: bool = False) -> str:
    width, height = max(box.width, 0.01), max(box.height, 0.01)
    name = f' data-id="{escape(element_id)}"' if element_id else ""
    return (
        f'<div class="t{" light" if light else ""}"{name} style="{escape(";".join(css))}"><div>'
        f'<svg width="{_n(width)}pt" height="{_n(height)}pt" viewBox="0 0 {_n(width)} {_n(height)}">'
        f"{text}</svg></div></div>"
    )


def _svg_text(attributes: list[str], text: str) -> str:
    text = text.replace("\n", " ").replace("\t", " ")
    if "  " in text or text != text.strip():
        attributes = [*attributes, 'xml:space="preserve"']
    return f"<text {' '.join(attributes)}>{escape(text, quote=False)}</text>"


def _is_light(color: str) -> bool:
    """Too light to be read on white paper."""
    red, green, blue = (int(color[i : i + 2], 16) for i in (1, 3, 5))
    return 0.299 * red + 0.587 * green + 0.114 * blue > 190


def _font(element: TextElement) -> str:
    style = element.style
    return (
        f"font:{'italic ' if style.italic else ''}{'bold ' if style.bold else ''}{_n(style.font_size)}pt/1.2 "
        + css_font_stack(style.font_family, style.font_category)
    )


def _box_text(element: TextElement) -> str:
    style = element.style
    horizontal = {"left": "flex-start", "center": "center", "right": "flex-end", "justify": "flex-start"}
    vertical = {"top": "flex-start", "middle": "center", "bottom": "flex-end"}
    css = [
        _place(element.bbox, element.rotation),
        _font(element),
        f"color:{style.color}",
        f"justify-content:{horizontal[style.align]};align-items:{vertical[style.vertical_align]}",
        f"text-align:{style.align}",
    ]
    if style.background:
        css.append(f"background:{style.background}")
    if decoration := _decoration(style.underline, style.strikethrough):
        css.append(f"text-decoration:{decoration}")
    classes = ["box", "wrap" if element.wrap else "nowrap"]
    if element.clip:
        classes.append("clip")
    if style.align == "justify":
        classes.append("justify")
    return (
        f'<div class="{" ".join(classes)}" data-id="{escape(element.id)}" style="{escape(";".join(css))}">'
        f"<span>{escape(element.text, quote=False).replace(chr(10), '<br>')}</span></div>"
    )


def _decoration(underline: bool, strikethrough: bool) -> str:
    return " ".join(name for name, on in (("underline", underline), ("line-through", strikethrough)) if on)


# --- shapes -------------------------------------------------------------------------------------


def _stroke(color: str | None, width: float, style: str, dash: list[float] | None) -> str:
    if color is None:
        return ' stroke="none"'
    width = max(width, 0.25)
    out = f' stroke="{color}" stroke-width="{_n(width)}"'
    if width < 0.75:
        out += ' class="thin"'  # on screens one pixel wide, as in PDF viewers, instead of pale
    if dash and any(dash):
        out += f' stroke-dasharray="{" ".join(map(_n, dash))}"'
    elif style in _DASHES:
        on, off = _DASHES[style]
        out += f' stroke-dasharray="{_n(on * max(width, 0.75))} {_n(off * max(width, 0.75))}"'
    return out


def _line(element: LineElement) -> str:
    dx, dy = element.x2 - element.x1, element.y2 - element.y1

    def one(offset: float, width: float) -> str:
        length = (dx * dx + dy * dy) ** 0.5 or 1
        ox, oy = -dy / length * offset, dx / length * offset
        return (
            f'<line x1="{_n(element.x1 + ox)}" y1="{_n(element.y1 + oy)}" '
            f'x2="{_n(element.x2 + ox)}" y2="{_n(element.y2 + oy)}"'
            f"{_stroke(element.color, width, element.style, element.dash)}{_opacity(element)}/>"
        )

    if element.style == "double":
        third = max(element.width, 1.5) / 3
        return one(-third, third) + one(third, third)
    return one(0, element.width)


def _rect(element: RectElement) -> str:
    box = element.bbox
    radius = f' rx="{_n(element.radius)}"' if element.radius else ""
    stroke = _stroke(element.stroke, element.stroke_width, element.stroke_style, element.dash)
    return (
        f'<rect x="{_n(box.x)}" y="{_n(box.y)}" width="{_n(box.width)}" height="{_n(box.height)}"{radius} '
        f'fill="{element.fill or "none"}"{stroke}{_opacity(element)}/>'
    )


def _path(element: PathElement) -> str:
    stroke = _stroke(element.stroke, element.stroke_width, element.stroke_style, element.dash)
    return (
        f'<path d="{element.d}" fill="{element.fill or "none"}" fill-rule="{element.fill_rule}"'
        f"{stroke}{_opacity(element)}/>"
    )


def _image(element: ImageElement, src: str) -> str:
    box = element.bbox
    title = f"<title>{escape(element.description)}</title>" if element.description else ""
    picture = (
        f'<image data-id="{escape(element.id)}" x="{_n(box.x)}" y="{_n(box.y)}" width="{_n(box.width)}" '
        f'height="{_n(box.height)}" preserveAspectRatio="none" href="{escape(src)}"{_opacity(element)}>'
        f"{title}</image>"
    )
    if not element.rotation:
        return picture
    centre = f"{_n(box.x + box.width / 2)} {_n(box.y + box.height / 2)}"
    return f'<g transform="rotate({_n(element.rotation)} {centre})">{picture}</g>'


def _opacity(element: LineElement | RectElement | PathElement | ImageElement) -> str:
    return f' opacity="{_n(element.opacity)}"' if element.opacity < 1 else ""
