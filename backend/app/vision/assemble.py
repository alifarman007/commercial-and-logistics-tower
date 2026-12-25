"""Turn what was read and measured on a picture into the page layout contract."""

import math
import re
import uuid
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import cv2

from app.export.fonts import side_room
from app.extractors.base import AssetFile, VisionRegion
from app.schemas.layout import (
    BBox,
    DocumentField,
    Element,
    ImageElement,
    LineElement,
    PageLayout,
    RectElement,
    Table,
    TableCell,
    TextElement,
    TextStyle,
)
from app.vision.boxes import covered
from app.vision.image_analysis import Box
from app.vision.prompts import ReadField, ReadTable, table_cells
from app.vision.scan import OVER_TEXT, Scan, ScanLine, ScanPicture

_LABEL_AND_VALUE = re.compile(r"([^\W\d_][^:：\n]{0,38}(?::(?=\s)|：))\s*(\S.*)", re.DOTALL)

Readable = TextElement | ImageElement
"""Elements with words: text, and pictures whose words are known."""


@dataclass(frozen=True)
class _Frame:
    """Maps pixels of a picture to page units."""

    scale_x: float
    scale_y: float
    left: float = 0
    top: float = 0

    def x(self, value: float) -> float:
        return self.left + value * self.scale_x

    def y(self, value: float) -> float:
        return self.top + value * self.scale_y

    def box(self, box: Box) -> BBox:
        x0, y0, x1, y1 = box
        return BBox(
            x=self.x(x0),
            y=self.y(y0),
            width=max(0, x1 - x0) * self.scale_x,
            height=max(0, y1 - y0) * self.scale_y,
        )


@dataclass
class _Built:
    elements: list[Element]
    texts: dict[int, TextElement]
    """The text element of every line, by the id of the line."""
    assets: list[AssetFile]


def build_page(
    scan: Scan, base: PageLayout, unit: float, work_dir: Path
) -> tuple[PageLayout, list[AssetFile]]:
    """The layout of a whole scanned page. ``unit`` is the size of one pixel in page units."""
    height, width = scan.rgb.shape[:2]
    built = _build(scan, _Frame(unit, unit), height * unit, "", work_dir)
    warnings = [*base.warnings, *scan.warnings]
    if lost := sum(not line.found for line in scan.lines):
        warnings.append(f"The exact place of {lost} pieces of text is uncertain. They are marked.")
    layout = PageLayout(
        page_number=base.page_number,
        name=base.name,
        width=width * unit,
        height=height * unit,
        background=scan.analysis.paper,
        source="vision",
        language=scan.language,
        document_type=scan.document_type,
        elements=built.elements,
        tables=_scanned_tables(scan, built.texts, ""),
        fields=build_fields(scan.fields, built.texts),
        warnings=warnings,
    )
    return layout, built.assets


def build_region(
    scan: Scan, region: VisionRegion, page_height: float, work_dir: Path
) -> tuple[list[Element], list[Table], list[AssetFile]]:
    """Elements that replace a scanned picture inside a digital page."""
    height, width = scan.rgb.shape[:2]
    box = region.bbox
    frame = _Frame(box.width / width, box.height / height, box.x, box.y)
    prefix = f"{region.element_id}-"
    built = _build(scan, frame, page_height, prefix, work_dir)
    paper = RectElement(id=f"{prefix}paper", bbox=box, fill=scan.analysis.paper)
    return [paper, *built.elements], _scanned_tables(scan, built.texts, prefix), built.assets


# --- meaning ------------------------------------------------------------------------------------


def build_fields(fields: Sequence[ReadField], texts: Mapping[int, Readable]) -> list[DocumentField]:
    """Resolve the ids of the model's fields to the elements they point at."""
    result = []
    for read in fields:
        values = [texts[i] for i in dict.fromkeys(read.value_ids) if i in texts]
        labels = [texts[i] for i in dict.fromkeys(read.label_ids) if i in texts and i not in read.value_ids]
        if not values:
            continue
        label, value = join_texts(labels) or None, join_texts(values)
        if label is None:
            label, value = _split_label(value)
        known = [v.confidence for v in values if isinstance(v, TextElement) and v.confidence is not None]
        result.append(
            DocumentField(
                id=f"f{len(result) + 1}",
                key=re.sub(r"[^a-z0-9]+", "_", read.key.lower()).strip("_") or "field",
                label=label,
                value=value,
                bbox=_union([v.bounds for v in values]),
                label_element_ids=[e.id for e in labels],
                value_element_ids=[e.id for e in values],
                confidence=min(known) if known else None,
            )
        )
    return result


def _split_label(value: str) -> tuple[str | None, str]:
    """Digital files often keep label and value in one piece of text: "Tel: +880 31-670145"."""
    first, *others = value.strip().split("\n")
    found = _LABEL_AND_VALUE.fullmatch(value.strip())
    # Several labels below each other, such as phone and fax, are a block that belongs together.
    if not found or not _LABEL_AND_VALUE.fullmatch(first) or any(map(_LABEL_AND_VALUE.fullmatch, others)):
        return None, value
    return found[1], found[2]


def build_tables(tables: Sequence[ReadTable], texts: Mapping[int, Readable]) -> list[Table]:
    """Tables of a digital page, given by the model as rows of line numbers."""
    return _tables({number: (texts[number], cell) for number, cell in table_cells(tables, texts).items()}, "")


def _scanned_tables(scan: Scan, texts: Mapping[int, TextElement], prefix: str) -> list[Table]:
    return _tables({line.id: (texts[line.id], line.cell) for line in scan.lines if line.cell}, prefix)


def _tables(placed: Mapping[int, tuple[Readable, tuple[int, int, int]]], prefix: str) -> list[Table]:
    tables: dict[int, dict[tuple[int, int], list[Readable]]] = {}
    for element, (table, row, column) in placed.values():
        tables.setdefault(table, {}).setdefault((row, column), []).append(element)
    return [_table(f"{prefix}table{number}", cells) for number, cells in sorted(tables.items())]


def _table(table_id: str, cells: Mapping[tuple[int, int], list[Readable]]) -> Table:
    first_row, first_column = min(row for row, _ in cells), min(column for _, column in cells)
    built = [
        TableCell(
            row=row - first_row,
            column=column - first_column,
            text=join_texts(parts),
            header=row == first_row and all(isinstance(p, TextElement) and p.style.bold for p in parts),
            bbox=_union([part.bounds for part in parts]),
            element_ids=[part.id for part in parts],
        )
        for (row, column), parts in sorted(cells.items())
    ]
    return Table(
        id=table_id,
        bbox=_union([cell.bbox for cell in built]),
        row_count=max(cell.row for cell in built) + 1,
        column_count=max(cell.column for cell in built) + 1,
        cells=built,
    )


def join_texts(elements: Sequence[Readable]) -> str:
    """Join text in reading order: a space inside a line, a newline between lines."""
    placed = [(element.bounds, element.text or "") for element in elements]
    rows: list[list[tuple[BBox, str]]] = []
    for box, text in sorted(placed, key=lambda p: p[0].y + p[0].height / 2):
        if rows and box.y + box.height / 2 < rows[-1][0][0].y + rows[-1][0][0].height:
            rows[-1].append((box, text))
        else:
            rows.append([(box, text)])
    return "\n".join(" ".join(text for _, text in sorted(row, key=lambda p: p[0].x)) for row in rows)


# --- appearance ---------------------------------------------------------------------------------


def _build(scan: Scan, frame: _Frame, page_height: float, prefix: str, work_dir: Path) -> _Built:
    """All visible things in paint order: areas, watermarks, pictures, ruling lines, text."""
    opaque = [p.box for p in scan.pictures if p.read.kind not in OVER_TEXT]
    fills = [f for f in scan.analysis.fills if not _inside_any(f.box, opaque)]
    # The cut-out of a stamp already shows its frame, and what looks like a line on its curves.
    pictures = [p.box for p in scan.pictures]
    rules = [
        r
        for r in scan.analysis.rules
        if not _inside_any((min(r.x1, r.x2), min(r.y1, r.y2), max(r.x1, r.x2), max(r.y1, r.y2)), pictures)
    ]
    fill_boxes = [f.box for f in fills]
    texts = {line.id: _text_element(line, frame, page_height, prefix, fill_boxes) for line in scan.lines}
    below = {line.id for line in scan.watermarks()}

    elements: list[Element] = [
        RectElement(id=f"{prefix}r{number}", bbox=frame.box(fill.box), fill=fill.color)
        for number, fill in enumerate(fills, start=1)
    ]
    elements += [text for number, text in texts.items() if number in below]
    assets = []
    for number, picture in enumerate(scan.pictures, start=1):
        asset = _save_cut_out(scan, picture, work_dir)
        if asset is None:
            continue
        assets.append(asset)
        elements.append(
            ImageElement(
                id=f"{prefix}i{number}",
                bbox=frame.box(picture.box),
                asset_id=asset.id,
                kind=picture.read.kind,
                text=picture.read.text or None,
                description=picture.read.description or None,
            )
        )
    scale = (frame.scale_x + frame.scale_y) / 2
    elements += [
        LineElement(
            id=f"{prefix}l{number}",
            x1=frame.x(rule.x1),
            y1=frame.y(rule.y1),
            x2=frame.x(rule.x2),
            y2=frame.y(rule.y2),
            color=rule.color,
            width=rule.width * scale,
            style=rule.style,
        )
        for number, rule in enumerate(rules, start=1)
    ]
    elements += [text for number, text in texts.items() if number not in below]
    return _Built(elements, texts, assets)


def _text_element(
    line: ScanLine, frame: _Frame, page_height: float, prefix: str, fills: Sequence[Box]
) -> TextElement:
    place = line.placement
    middle = frame.y((place.box[1] + place.box[3]) / 2) / page_height
    on_fill = any(covered(line.box, fill) > 0.5 for fill in fills)
    return TextElement(
        id=f"{prefix}t{line.id}",
        bbox=frame.box(_whole_width(line) if place.found else place.box),
        rotation=line.angle,
        text=line.text,
        baseline=place.baseline * frame.scale_y,
        role="table_cell" if line.cell and line.role == "text" else line.role,
        region="header" if middle < 0.12 else "footer" if middle > 0.92 else "body",
        block=f"{prefix}b{line.block}" if line.block > 0 else None,
        style=TextStyle(
            font_category=line.font_category,
            font_size=place.font_size * frame.scale_y,
            bold=line.bold,
            italic=line.italic,
            color=place.color,
            background=None if on_fill else place.background,
        ),
        confidence=line.confidence,
    )


def _whole_width(line: ScanLine) -> Box:
    """The box of the ink, widened by the room that the first and last letter keep free beside them."""
    x0, y0, x1, y1 = line.placement.box
    left, right = (room * line.placement.font_size for room in side_room(line.text, line.font_category))
    # The box turns around its centre, and that moves along the line of text.
    shift, angle = (right - left) / 2, math.radians(line.angle)
    x, y = (x0 + x1) / 2 + shift * math.cos(angle), shift * math.sin(angle)
    half = (x1 - x0 + left + right) / 2
    return x - half, y0 + y, x + half, y1 + y


def _save_cut_out(scan: Scan, picture: ScanPicture, work_dir: Path) -> AssetFile | None:
    text_boxes = [box for line in scan.lines if covered(line.box, picture.box) > 0.3 for box in line.areas]
    rgba = scan.analysis.cut_out(picture.box, erase=text_boxes, transparent=picture.read.kind in OVER_TEXT)
    if rgba.shape[0] < 2 or rgba.shape[1] < 2:
        return None
    asset_id = uuid.uuid4().hex
    relative = f"assets/{asset_id}.png"
    (work_dir / "assets").mkdir(exist_ok=True)
    _, data = cv2.imencode(".png", cv2.cvtColor(rgba, cv2.COLOR_RGBA2BGRA))
    (work_dir / relative).write_bytes(data.tobytes())
    return AssetFile(
        id=asset_id, path=relative, mime_type="image/png", width=rgba.shape[1], height=rgba.shape[0]
    )


def _inside_any(box: Box, containers: Sequence[Box]) -> bool:
    x, y = (box[0] + box[2]) / 2, (box[1] + box[3]) / 2
    return any(
        c[0] <= x <= c[2]
        and c[1] <= y <= c[3]
        and box[2] - box[0] <= (c[2] - c[0]) * 1.1
        and box[3] - box[1] <= (c[3] - c[1]) * 1.1
        for c in containers
    )


def _union(boxes: Sequence[Any]) -> BBox:
    left, top = min(b.x for b in boxes), min(b.y for b in boxes)
    return BBox(
        x=left,
        y=top,
        width=max(b.x + b.width for b in boxes) - left,
        height=max(b.y + b.height for b in boxes) - top,
    )
