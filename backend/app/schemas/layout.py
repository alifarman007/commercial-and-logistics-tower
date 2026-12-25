"""The page layout contract: everything a client needs to redraw a page and copy from it.

A page has two layers.

* ``elements`` is the visual layer. It holds five primitives (text, line, rect, path, image)
  in paint order: draw them first to last and the page looks like the source.
* ``tables`` and ``fields`` are the meaning layer. They never carry geometry of their own that
  a client must draw; they point at text elements by id, so "copy this table" and "copy this
  field" work on the same text the user sees.

Units: 1 unit = 1/72 inch (a PDF point). Origin is the top-left corner, y grows downwards. Draw lines thinner
than one pixel of the screen one pixel wide, as PDF viewers do; otherwise they fade.
"""

import re
from math import cos, radians, sin
from typing import Annotated, Literal

from pydantic import AfterValidator, BaseModel, ConfigDict, Field

# NUL and lone surrogates cannot be stored by PostgreSQL; the rest never print.
_UNPRINTABLE = re.compile("[\x00-\x08\x0b-\x1f\x7f-\x9f\ud800-\udfff\ufffe\uffff]")


def clean_text(value: str) -> str:
    """Normalise newlines and drop characters that cannot be stored or displayed."""
    return _UNPRINTABLE.sub("", value.replace("\r\n", "\n").replace("\r", "\n"))


Number = Annotated[float, Field(allow_inf_nan=False), AfterValidator(lambda v: round(v, 2) + 0.0)]
Positive = Annotated[Number, Field(ge=0)]
Text = Annotated[str, AfterValidator(clean_text)]
Color = Annotated[str, Field(pattern=r"^#[0-9a-f]{6}$", description="Lower-case #rrggbb")]
Confidence = Annotated[float, Field(ge=0, le=1), AfterValidator(lambda v: round(v, 3))]
StrokeStyle = Literal["solid", "dashed", "dotted", "double"]
Dash = Annotated[
    list[Positive] | None,
    Field(
        description="Exact lengths of dashes and gaps, like SVG stroke-dasharray; null: any pattern will do"
    ),
]


class LayoutModel(BaseModel):
    model_config = ConfigDict(extra="forbid")


class BBox(LayoutModel):
    """Axis-aligned box in page units."""

    x: Number
    y: Number
    width: Positive
    height: Positive


def _turned(box: BBox, degrees: float) -> BBox:
    """The upright box around a box that is rotated about its centre."""
    if not degrees:
        return box
    turn = radians(degrees)
    width = abs(box.width * cos(turn)) + abs(box.height * sin(turn))
    height = abs(box.width * sin(turn)) + abs(box.height * cos(turn))
    return BBox(
        x=box.x + (box.width - width) / 2, y=box.y + (box.height - height) / 2, width=width, height=height
    )


class TextStyle(LayoutModel):
    font_family: Text | None = Field(None, description="Font name in the source, e.g. 'Arial'")
    font_category: Literal["sans-serif", "serif", "monospace", "cursive"] = "sans-serif"
    font_size: Positive
    bold: bool = False
    italic: bool = False
    underline: bool = False
    strikethrough: bool = False
    letter_spacing: Number = Field(0, description="Extra space after every letter, like CSS letter-spacing")
    word_spacing: Number = Field(0, description="Extra space at every word gap, like CSS word-spacing")
    color: Color = "#000000"
    opacity: Annotated[float, Field(ge=0, le=1)] = 1
    background: Color | None = Field(None, description="Highlight painted behind the text box")
    align: Literal["left", "center", "right", "justify"] = "left"
    vertical_align: Literal["top", "middle", "bottom"] = "middle"


TextRole = Literal[
    "text",
    "title",
    "heading",
    "label",
    "value",
    "list_item",
    "table_cell",
    "caption",
    "page_number",
    "checkbox",
    "handwriting",
    "stamp",
]


class TextElement(LayoutModel):
    """One run of text exactly where the source shows it.

    ``bbox`` is the box *before* rotation; rotate it by ``rotation`` degrees clockwise around its
    centre. ``fit`` says how the text fills the box:

    * ``stretch``: one line whose advance width is exactly ``bbox.width``. Apply the letter and word
      spacing, then scale the glyphs horizontally to fill what is left (SVG ``textLength``). This
      keeps alignment even when the source font is missing.
    * ``box``: the box is a container such as a spreadsheet cell. Place the text by ``align`` and
      ``vertical_align``; ``wrap`` breaks long lines inside it and ``clip`` hides overflow.

    Text runs in the direction of its first strong character (CSS ``unicode-bidi: plaintext``).

    For copying, give every element a block of its own (``<div><div><svg><text>``). Browsers copy
    several SVG texts without anything between them, so all fields would run together.
    """

    type: Literal["text"] = "text"
    id: str
    bbox: BBox
    rotation: Number = 0
    text: Text
    fit: Literal["stretch", "box"] = "stretch"
    baseline: Number | None = Field(None, description="Distance from the top of bbox to the text baseline")
    wrap: bool = False
    clip: bool = False
    role: TextRole = "text"
    region: Literal["header", "body", "footer"] = "body"
    block: str | None = Field(None, description="Lines of one paragraph share a block id")
    style: TextStyle
    confidence: Confidence | None = Field(None, description="Null when read directly from the file")

    @property
    def bounds(self) -> BBox:
        """The area the text covers on the page, after rotation."""
        return _turned(self.bbox, self.rotation)


class LineElement(LayoutModel):
    type: Literal["line"] = "line"
    id: str
    x1: Number
    y1: Number
    x2: Number
    y2: Number
    color: Color = "#000000"
    width: Positive = 1
    style: StrokeStyle = "solid"
    dash: Dash = None
    opacity: Annotated[float, Field(ge=0, le=1)] = 1


class RectElement(LayoutModel):
    """A filled and/or outlined rectangle."""

    type: Literal["rect"] = "rect"
    id: str
    bbox: BBox
    fill: Color | None = None
    stroke: Color | None = None
    stroke_width: Positive = 0
    stroke_style: StrokeStyle = "solid"
    dash: Dash = None
    radius: Positive = 0
    opacity: Annotated[float, Field(ge=0, le=1)] = 1


class PathElement(LayoutModel):
    """Any other vector shape, as SVG path data in page units."""

    type: Literal["path"] = "path"
    id: str
    bbox: BBox
    d: Annotated[str, Field(pattern=r"^[MLHVCSQTAZmlhvcsqtaz0-9eE+\-.,\s]*$")]
    fill: Color | None = None
    fill_rule: Literal["nonzero", "evenodd"] = "nonzero"
    stroke: Color | None = None
    stroke_width: Positive = 0
    stroke_style: StrokeStyle = "solid"
    dash: Dash = None
    opacity: Annotated[float, Field(ge=0, le=1)] = 1


ImageKind = Literal[
    "picture", "logo", "photo", "signature", "stamp", "barcode", "qr_code", "chart", "diagram", "other"
]


class ImageElement(LayoutModel):
    """A picture cut from the source. ``url`` is filled in by the API."""

    type: Literal["image"] = "image"
    id: str
    bbox: BBox
    rotation: Number = 0
    asset_id: str
    url: str | None = None
    kind: ImageKind = "picture"
    text: Text | None = Field(None, description="Text visible inside the picture, so it can be copied")
    description: Text | None = None
    opacity: Annotated[float, Field(ge=0, le=1)] = 1

    @property
    def bounds(self) -> BBox:
        """The area the picture covers on the page, after rotation."""
        return _turned(self.bbox, self.rotation)


Element = Annotated[
    TextElement | LineElement | RectElement | PathElement | ImageElement, Field(discriminator="type")
]


class TableCell(LayoutModel):
    row: Annotated[int, Field(ge=0)]
    column: Annotated[int, Field(ge=0)]
    row_span: Annotated[int, Field(ge=1)] = 1
    column_span: Annotated[int, Field(ge=1)] = 1
    text: Text = ""
    header: bool = False
    bbox: BBox | None = None
    element_ids: list[str] = []


class Table(LayoutModel):
    id: str
    bbox: BBox
    title: Text | None = None
    row_count: Annotated[int, Field(ge=0)]
    column_count: Annotated[int, Field(ge=0)]
    cells: list[TableCell] = []


class DocumentField(LayoutModel):
    """A label and its value, e.g. ``Invoice No`` / ``INV-1042``."""

    id: str
    key: Text = Field(description="Normalised snake_case name, e.g. 'invoice_number'")
    label: Text | None = None
    value: Text
    bbox: BBox | None = Field(None, description="Where the value is on the page")
    label_element_ids: list[str] = []
    value_element_ids: list[str] = []
    confidence: Confidence | None = None


class PageLayout(LayoutModel):
    page_number: Annotated[int, Field(ge=1)]
    name: Text | None = Field(None, description="Sheet name for spreadsheets")
    width: Annotated[Number, Field(gt=0)]
    height: Annotated[Number, Field(gt=0)]
    background: Color = "#ffffff"
    source: Literal["native", "vision"] = Field(
        "native",
        description="'native': read from the file itself. 'vision': read from pixels by the AI model",
    )
    language: str | None = None
    document_type: str | None = None
    elements: list[Element] = []
    tables: list[Table] = []
    fields: list[DocumentField] = []
    text: Text = Field("", description="Plain text in reading order, spaced to follow the layout")
    warnings: list[Text] = []
