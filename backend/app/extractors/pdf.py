"""PDF extractor.

Text, lines, colours and pictures are read straight from the file, so nothing is retyped. Pages that
hold no trustworthy text (scans, broken or legacy fonts, scripts that PDF stores out of order) are
only rendered, and the AI model reads them.
"""

import itertools
import logging
import math
from collections.abc import Iterator
from typing import NamedTuple

import cv2
import numpy as np
import pypdfium2 as pdfium
import pypdfium2.raw as pdfium_c
from PIL import Image

from app.core.errors import ExtractionError
from app.extractors import pdf_text
from app.extractors.base import ExtractContext, ImageFile, PageProblem, PageResult, VisionRegion
from app.extractors.pdf_graphics import (
    Box,
    BoxIndex,
    Canvas,
    Drawing,
    GraphicsReader,
    element_box,
    inside,
    join_all,
    picture_coverage,
    save_picture,
)
from app.extractors.pdf_tables import (
    Grid,
    GridCell,
    add_open_cells,
    add_uncoloured_last_row,
    find_grids,
)
from app.extractors.pdf_text import Char, Run
from app.schemas.layout import (
    Element,
    LineElement,
    PageLayout,
    PathElement,
    RectElement,
    Table,
    TableCell,
    TextElement,
)

logger = logging.getLogger(__name__)

MAX_SIDE = 8_000
MAX_PATCHES = 10_000
PATCH = 32
A4 = (595.28, 841.89)
_XFA_FORM = 2
_XFA_WARNING = "This PDF is an Adobe XFA form. Only the part that other programs can show was read."
_DAMAGED_PAGE = PageProblem(code="damaged_page", message="This page is damaged and could not be read.")


def extract(ctx: ExtractContext) -> Iterator[PageResult]:
    """Read a PDF page by page."""
    pdf = _open(ctx)
    try:
        total = len(pdf)
        if total == 0:
            raise _no_pages()
        if total > ctx.max_pages:
            raise ExtractionError(
                "too_many_pages",
                f"This PDF has {total} pages. The limit is {ctx.max_pages} pages per document.",
            )
        warnings = [_XFA_WARNING] if pdf.get_formtype() == _XFA_FORM else []
        for index in range(total):
            result = _read_page(pdf, index, ctx)
            result.total_pages = total
            result.layout.warnings.extend(warnings)
            yield result
    finally:
        pdf.close()


def _no_pages() -> ExtractionError:
    return ExtractionError("empty_document", "This PDF has no pages.")


def _open(ctx: ExtractContext) -> pdfium.PdfDocument:
    try:
        pdf = pdfium.PdfDocument(ctx.source)
    except pdfium.PdfiumError as error:
        if getattr(error, "err_code", None) in (pdfium_c.FPDF_ERR_PASSWORD, pdfium_c.FPDF_ERR_SECURITY):
            raise ExtractionError(
                "password_protected",
                "This PDF is protected with a password. Remove the password and upload it again.",
            ) from error
        if getattr(error, "err_code", None) == pdfium_c.FPDF_ERR_SUCCESS:
            raise _no_pages() from error  # Readable, but the page count is zero.
        raise ExtractionError(
            "damaged_file", "This PDF is damaged or incomplete and cannot be opened."
        ) from error
    try:
        pdf.init_forms()
    except pdfium.PdfiumError:
        logger.warning("form fields could not be initialised")
    return pdf


def _read_page(pdf: pdfium.PdfDocument, index: int, ctx: ExtractContext) -> PageResult:
    """Read one page; a page that cannot be read is rendered, and one that cannot be rendered is damaged."""
    page: pdfium.PdfPage | None = None
    try:
        page, flattened = _load(pdf, index)
        canvas = Canvas(pdf, page, draw_forms=not flattened)
        try:
            return _PageReader(canvas, index, ctx).read()
        except Exception as error:
            _raise_unless_page_is_to_blame(error)
            logger.exception("page %d: falling back to its picture", index + 1)
        canvas.activate(lambda obj: True)
        return _vision_page(canvas, index, ctx, "unreadable_text_layer")
    except Exception as error:
        _raise_unless_page_is_to_blame(error)
        logger.exception("page %d: could not be rendered", index + 1)
        return _damaged_page(index)
    finally:
        if page is not None:
            page.close()


def _raise_unless_page_is_to_blame(error: Exception) -> None:
    """Too little memory or a full disk says nothing about the page; the caller can try the job again."""
    if isinstance(error, MemoryError) or (isinstance(error, OSError) and error.errno is not None):
        raise error
    if isinstance(error, cv2.error) and error.code == cv2.Error.StsNoMem:
        raise MemoryError(str(error)) from error


def _load(pdf: pdfium.PdfDocument, index: int) -> tuple[pdfium.PdfPage, bool]:
    """Open a page with its form values and stamps turned into ordinary page content."""
    page = pdf[index]
    if pdfium_c.FPDFPage_GetAnnotCount(page) <= 0:
        return page, True
    # Flattening replaces an inherited page size with US Letter unless the page states its own.
    left, bottom, right, top = page.get_bbox()
    page.set_mediabox(left, bottom, right, top)
    page.set_cropbox(left, bottom, right, top)
    flattened = pdfium_c.FPDFPage_Flatten(page, pdfium_c.FLAT_NORMALDISPLAY) != pdfium_c.FLATTEN_FAIL
    page.close()
    return pdf[index], flattened


def _damaged_page(index: int) -> PageResult:
    layout = PageLayout(page_number=index + 1, width=A4[0], height=A4[1])
    return PageResult(layout=layout, total_pages=1, error=_DAMAGED_PAGE)


def _scale(canvas: Canvas, dpi: int) -> float:
    """Pixels per point for ``dpi``, reduced to what the AI model accepts."""
    scale = min(dpi / 72, MAX_SIDE / max(canvas.width, canvas.height))
    while True:
        width, height = max(1, round(canvas.width * scale)), max(1, round(canvas.height * scale))
        patches = math.ceil(width / PATCH) * math.ceil(height / PATCH)
        if patches <= MAX_PATCHES and max(width, height) <= MAX_SIDE:
            return scale
        scale *= min(0.995, math.sqrt(MAX_PATCHES / patches))


def _save_page(pixels: np.ndarray, index: int, ctx: ExtractContext, *, photo: bool) -> ImageFile:
    path = f"pages/page-{index + 1:04d}.{'jpg' if photo else 'png'}"
    (ctx.work_dir / "pages").mkdir(parents=True, exist_ok=True)
    save_picture(Image.fromarray(_one_channel_if_gray(pixels)), ctx.work_dir / path)
    height, width = pixels.shape[:2]
    return ImageFile(path=path, mime_type="image/jpeg" if photo else "image/png", width=width, height=height)


def _one_channel_if_gray(pixels: np.ndarray) -> np.ndarray:
    """Most business pages have no colour; one channel takes a quarter of the time and space to save."""
    red = pixels[..., 0]
    gray = np.array_equal(red, pixels[..., 1]) and np.array_equal(red, pixels[..., 2])
    return red if gray else pixels


def _vision_page(canvas: Canvas, index: int, ctx: ExtractContext, reason: str) -> PageResult:
    pixels = canvas.render(_scale(canvas, ctx.vision_dpi))
    photo = picture_coverage(canvas.objects, canvas.area) > 0.3
    return PageResult(
        layout=PageLayout(page_number=index + 1, width=canvas.width, height=canvas.height, source="vision"),
        total_pages=1,
        needs_vision=True,
        vision_reason=reason,
        image=_save_page(pixels, index, ctx, photo=photo),
    )


class _PageReader:
    def __init__(self, canvas: Canvas, index: int, ctx: ExtractContext) -> None:
        self.canvas = canvas
        self.index = index
        self.ctx = ctx

    def read(self) -> PageResult:
        if self.ctx.mode == "vision":
            return self._vision("forced")
        canvas = self.canvas
        chars = pdf_text.in_sight(pdf_text.TextReader(canvas).read())
        scale = _scale(canvas, self.ctx.preview_dpi)
        full = canvas.render(scale)
        base = full
        if chars:
            canvas.activate(lambda obj: obj.kind != pdfium_c.FPDF_PAGEOBJ_TEXT)
            base = canvas.render(scale)
            canvas.activate(lambda obj: True)
            if scale >= 1:
                chars = pdf_text.drop_unpainted(chars, full, base, scale)
        quality = pdf_text.judge(chars)
        if self._is_scan(quality.printed) and not (quality.printed >= 40 and _is_background(base, scale)):
            return self._vision("scanned")
        if not quality.printed and self._shows_unread_text(full, scale):
            return self._vision("unreadable_text_layer")
        if reason := quality.reason():
            return self._vision(reason)

        reader = GraphicsReader(canvas, base, scale, self.ctx.work_dir)
        drawing = reader.read()
        if drawing.glyph_shapes >= 40 and drawing.glyph_shapes > quality.printed:
            return self._vision("outlined_text")
        chars = pdf_text.drop_covered(chars, drawing.covers, drawing.veils + drawing.shapes)
        pdf_text.fix_colors(chars, full, base, scale)
        chars = self._picture_unwritable(chars, reader, drawing)
        rulings = drawing.visible_rulings()
        small = [
            box
            for _, element in drawing.items
            if not isinstance(element, LineElement)
            and max((box := element_box(element)).width, box.height) < 30
        ]
        runs = pdf_text.build_runs(chars, rulings, small)
        pdf_text.lift_above_veils(runs, drawing.veils)
        layout, regions = self._layout(runs, drawing)
        return PageResult(
            layout=layout,
            total_pages=1,
            image=_save_page(full, self.index, self.ctx, photo=False),
            assets=drawing.assets,
            regions=regions,
        )

    def _vision(self, reason: str) -> PageResult:
        self.canvas.activate(lambda obj: True)
        return _vision_page(self.canvas, self.index, self.ctx, reason)

    def _is_scan(self, printed: int) -> bool:
        """Pictures fill the page and the few real characters are at most a stamp or a page number."""
        coverage = picture_coverage(self.canvas.objects, self.canvas.area)
        return (coverage >= 0.5 and printed < 40) or (coverage >= 0.8 and printed < 200)

    def _shows_unread_text(self, full: np.ndarray, scale: float) -> bool:
        """Whether text can be seen on a page of which no character was read."""
        canvas = self.canvas
        if all(obj.kind != pdfium_c.FPDF_PAGEOBJ_TEXT for obj in canvas.objects):
            return False
        canvas.activate(lambda obj: obj.kind != pdfium_c.FPDF_PAGEOBJ_TEXT)
        without = canvas.render(scale)
        canvas.activate(lambda obj: True)
        return int((cv2.absdiff(full, without).max(axis=2) > 48).sum()) >= 10

    def _picture_unwritable(self, chars: list[Char], reader: GraphicsReader, drawing: Drawing) -> list[Char]:
        """Show the few glyphs that have no reliable character as small pictures.

        Whole words among them are also offered to the AI model; a single glyph is mostly a bullet.
        The characters of a barcode are known, but only a picture can show its bars.
        """
        kept: list[Char] = []
        groups: list[list[Char]] = []
        following = False
        for char in chars:
            barcode = char.obj.font.barcode
            odd = char.text is None or barcode or pdf_text.is_complex(char)
            following = following and _next_to(groups[-1][-1], char)
            following = following and barcode == groups[-1][-1].obj.font.barcode
            if odd and not following:
                groups.append([char])
            elif odd or (char.blank and following):
                groups[-1].append(char)
            else:
                kept.append(char)
            following = odd or (char.blank and following)
        for group in groups:
            printed = [char for char in group if not char.blank]
            box = join_all(char.box for char in printed).grow(0.5).meet(self.canvas.area)
            if box.empty:
                continue
            sources = list({char.obj.order: char.obj.source for char in printed}.values())
            element = reader.picture_of(sources, box, min(300 / 72, 2000 / max(box.width, box.height)))
            if printed[0].obj.font.barcode:
                element.kind, element.text = "barcode", pdf_text.barcode_text(group)
            elif len(printed) > 1 or pdf_text.is_complex(printed[0]):
                drawing.regions.append(
                    VisionRegion(element_id=element.id, asset_id=element.asset_id, bbox=element.bbox)
                )
        return kept

    def _layout(self, runs: list[Run], drawing: Drawing) -> tuple[PageLayout, list[VisionRegion]]:
        area = self.canvas.area
        runs, overlays = pdf_text.split_overlays(runs)
        boxes = [run.box for run in runs]
        upright = [run.box for run in runs if abs(run.obj.dx) > 0.9]
        grids = [
            _as_read(add_open_cells(grid, upright), runs)
            for found in find_grids(drawing.rulings, drawing.fills + drawing.white_fills, area)
            if (grid := add_uncoloured_last_row(found, boxes, drawing.rulings))
        ]
        cells = [cell.box for grid in grids for cell in grid.cells]
        blocks = pdf_text.assign_blocks(runs, cells, drawing.rulings)
        ordered = [run for block in _tables_together(blocks, grids) for run in block]
        texts = [(run, pdf_text.to_element(run)) for run in ordered]
        index = BoxIndex(cells)
        outside = [(run, element) for run, element in texts if not index.holding_middle(run.box).size]
        regions = pdf_text.mark_regions([run.box for run, _ in outside], area)
        for (_, element), region in zip(outside, regions, strict=True):
            element.region = region
        layers = [
            _Layer(order, element, [element_box(element).grow(0.01)]) for order, element in drawing.items
        ]
        for run in itertools.chain(*pdf_text.assign_blocks(overlays, [], [], first=len(blocks) + 1)):
            layers.append(_Layer(run.order, pdf_text.to_element(run), [char.box for char in run.chars]))
        elements = _paint_order(texts, sorted(layers, key=lambda layer: layer.order))
        ids: dict[str, str] = {}
        for number, element in enumerate(elements, 1):
            ids[element.id] = f"e{number}"
            element.id = f"e{number}"
        for region in drawing.regions:
            region.element_id = ids[region.element_id]
        layout = PageLayout(
            page_number=self.index + 1,
            width=self.canvas.width,
            height=self.canvas.height,
            elements=elements,
            tables=_tables(grids, texts, drawing.fills),
        )
        return layout, drawing.regions


def _is_background(pixels: np.ndarray, scale: float) -> bool:
    """Whether a page without its text shows only paper, a pale pattern or a frame, and nothing written.

    Any few marks of the size of letters are enough to take it for a scan.
    """
    gray = cv2.cvtColor(pixels, cv2.COLOR_RGB2GRAY)
    kernel = np.ones((max(3, round(12 * scale)),) * 2, np.uint8)
    dark = cv2.morphologyEx(gray, cv2.MORPH_BLACKHAT, kernel) > 30
    light = cv2.morphologyEx(gray, cv2.MORPH_TOPHAT, kernel) > 30
    for marks in (dark, light):
        if marks.mean() > 0.06:
            return False
        _, _, stats, _ = cv2.connectedComponentsWithStats(marks.astype(np.uint8))
        width, height = stats[1:, cv2.CC_STAT_WIDTH] / scale, stats[1:, cv2.CC_STAT_HEIGHT] / scale
        if ((height > 2.5) & (height < 40) & (width < 80)).sum() >= 5:
            return False
    return True


def _next_to(first: Char, second: Char) -> bool:
    """Whether two characters belong to one word or phrase on the same line."""
    size = first.obj.size
    return abs(first.level - second.level) < 0.3 * size and -2 * size < second.start - first.end < size


def _as_read(grid: Grid, runs: list[Run]) -> Grid:
    """Number the rows and columns the way the text runs: wide tables are often printed sideways."""
    turn = pdf_text.main_turn([run for run in runs if inside(run.box, grid.box)])
    if turn == 0:
        return grid
    cells = []
    for cell in grid.cells:
        from_below = grid.row_count - cell.row - cell.row_span
        from_right = grid.column_count - cell.column - cell.column_span
        row, column = ((from_right, cell.row), (from_below, from_right), (cell.column, from_below))[turn - 1]
        spans = (cell.row_span, cell.column_span) if turn == 2 else (cell.column_span, cell.row_span)
        cells.append(GridCell(row, column, *spans, cell.box))
    cells.sort(key=lambda cell: (cell.row, cell.column))
    size = (grid.row_count, grid.column_count) if turn == 2 else (grid.column_count, grid.row_count)
    return Grid(grid.box, *size, cells)


def _tables_together(blocks: list[list[Run]], grids: list[Grid]) -> list[list[Run]]:
    """Read each table row by row at the place where its first block stands."""
    cells = [(number, cell.row, cell.column) for number, grid in enumerate(grids) for cell in grid.cells]
    index = BoxIndex(cell.box for grid in grids for cell in grid.cells)
    around = [index.holding_middle(block[0].box) for block in blocks]
    places = [cells[found[0]] if found.size else None for found in around]
    result: list[list[Run]] = []
    done: set[int] = set()
    for block, place in zip(blocks, places, strict=True):
        if place is None:
            result.append(block)
        elif place[0] not in done:
            done.add(place[0])
            members = [(p, i) for i, p in enumerate(places) if p is not None and p[0] == place[0]]
            result += [blocks[i] for _, i in sorted(members)]
    return result


class _Layer(NamedTuple):
    """Something painted that keeps its place among the others: a graphic, or a watermark."""

    order: float
    element: Element
    boxes: list[Box]
    """Where it is; a line without a width needs a little. A watermark has one box for each letter."""


def _paint_order(texts: list[tuple[Run, TextElement]], layers: list[_Layer]) -> list[Element]:
    """Graphics in the order of the file, then the text in reading order, then what is painted over text.

    Text keeps its place in the paint order when what covers it cannot move to the end.
    """
    orders = np.array([layer.order for layer in layers])
    hiding = np.array([_hides(layer.element) for layer in layers], dtype=bool)
    owners = np.array([number for number, layer in enumerate(layers) for _ in layer.boxes], dtype=int)
    index = BoxIndex(box for layer in layers for box in layer.boxes)
    covering = []
    for run, _ in texts:
        near = owners[index.touching(run.core)]
        covering.append(near[hiding[near] & (orders[near] > run.order)].tolist())
    movable = _movable_to_end(texts, layers, set(itertools.chain(*covering)), index, owners)
    placed = [(layer.order, layer.element) for number, layer in enumerate(layers) if number not in movable]
    free: list[Element] = []
    for (run, element), above in zip(texts, covering, strict=True):
        if movable.issuperset(above):
            free.append(element)
        else:
            placed.append((run.order, element))
    placed.sort(key=lambda item: item[0])
    return [element for _, element in placed] + free + [layers[number].element for number in sorted(movable)]


def _movable_to_end(
    texts: list[tuple[Run, TextElement]],
    layers: list[_Layer],
    over_text: set[int],
    index: BoxIndex,
    owners: np.ndarray,
) -> set[int]:
    """Those of the layers over text, such as underlines and stamps, that nothing else is painted on later."""
    bounds = BoxIndex(run.box for run, _ in texts)
    text_orders = np.array([run.order for run, _ in texts])
    stays = np.ones(len(layers), dtype=bool)
    for number in sorted(over_text, reverse=True):
        order, _, boxes = layers[number]
        stays[number] = any(
            (text_orders[bounds.touching(box)] > order).any()
            or any(stays[other] for other in owners[index.touching(box)] if other > number)
            for box in boxes
        )
    return set(np.flatnonzero(~stays).tolist())


def _hides(element: Element) -> bool:
    return not isinstance(element, RectElement | PathElement) or element.fill is not None


def _tables(grids: list[Grid], texts: list[tuple[Run, TextElement]], fills: list[Box]) -> list[Table]:
    tables = []
    for grid in grids:
        places = BoxIndex(cell.box for cell in grid.cells)
        content: list[list[tuple[Run, TextElement]]] = [[] for _ in grid.cells]
        for text in texts:
            number = _cell_of(text[0], grid, places)
            if number is not None:
                content[number].append(text)
        cells = []
        for cell, members in zip(grid.cells, content, strict=True):
            cells.append(
                TableCell(
                    row=cell.row,
                    column=cell.column,
                    row_span=cell.row_span,
                    column_span=cell.column_span,
                    text=_cell_text([run for run, _ in members]),
                    bbox=cell.box.meet(grid.box).to_bbox(),
                    element_ids=[element.id for _, element in members],
                )
            )
        first = [cell for cell in cells if cell.row == 0]
        filled = sum(bool(cell.text) for cell in cells)
        if filled < 2 or (filled < 0.25 * len(cells) and sum(bool(c.text) for c in first) * 2 < len(first)):
            continue
        if _is_header(first, cells, texts, fills):
            for cell in first:
                cell.header = True
        tables.append(
            Table(
                id=f"t{len(tables) + 1}",
                bbox=grid.box.to_bbox(),
                row_count=grid.row_count,
                column_count=grid.column_count,
                cells=cells,
            )
        )
    return tables


def _cell_of(run: Run, grid: Grid, places: BoxIndex) -> int | None:
    """Position of the cell a text belongs to. Text that is too wide runs over into empty neighbours."""

    def at(x: float, y: float) -> int | None:
        found = places.holding_middle(Box(x, y, x, y))
        return int(found[0]) if found.size else None

    x, y = (run.box.x0 + run.box.x1) / 2, (run.box.y0 + run.box.y1) / 2
    middle = at(x, y)
    dx, dy, size = round(run.obj.dx), round(run.obj.dy), run.obj.size
    if abs(dx) + abs(dy) != 1 or abs(run.obj.dx * run.obj.dy) > 0.01 or middle is None:
        return middle
    half = (run.end - run.start) / 2

    def margins(number: int) -> tuple[float, float]:
        """Room before and after the text in a cell, negative where it runs over the border."""
        box = grid.cells[number].box
        low, high = sorted((box.x0 * dx + box.y0 * dy, box.x1 * dx + box.y1 * dy))
        place = x * dx + y * dy
        return place - half - low, high - place - half

    before, after = margins(middle)
    centred = before < 0 and after < 0 and abs(before - after) < 0.5 * size
    if min(before, after) > -0.5 * size:
        return middle
    inset = max(half - 0.25 * size, 0)
    start, end = at(x - inset * dx, y - inset * dy), at(x + inset * dx, y + inset * dy)
    if start is None or end is None:
        return end if start is None and end is not None else middle if start is None else start
    if centred and margins(start)[0] > 0.6 * size:
        return middle
    right_aligned = margins(start)[0] > max(0.5 * size, margins(end)[1]) and 0 <= margins(end)[1] < size
    return end if right_aligned else start


def _cell_text(runs: list[Run]) -> str:
    turn = pdf_text.main_turn(runs)
    placed = [(pdf_text.turned(run.box, turn), run) for run in runs]
    lines: list[list[tuple[Box, Run]]] = []
    for box, run in sorted(placed, key=lambda item: (item[0].y0 + item[0].y1, item[0].x0)):
        if lines:
            anchor = lines[-1][0][0]
            apart = abs(box.y0 + box.y1 - anchor.y0 - anchor.y1) / 2
            if apart < 0.4 * max(anchor.height, box.height):
                lines[-1].append((box, run))
                continue
        lines.append([(box, run)])
    parts = []
    for line in lines:
        line.sort(key=lambda item: item[0].x0)
        text = line[0][1].text
        for (before, _), (box, run) in itertools.pairwise(line):
            text += (" " if box.x0 - before.x1 > 0.1 * run.obj.size else "") + run.text
        parts.append(text)
    return "\n".join(parts)


def _is_header(
    first: list[TableCell], cells: list[TableCell], texts: list[tuple[Run, TextElement]], fills: list[Box]
) -> bool:
    """The first row is a header when it alone is bold or alone stands on a colour."""
    if sum(bool(cell.text) for cell in first) < 2:
        return False
    bold = {element.id: run.obj.bold for run, element in texts}
    top = [bold[i] for cell in first for i in cell.element_ids]
    rest = [bold[i] for cell in cells if cell.row > 0 for i in cell.element_ids]
    if all(top) and rest and not all(rest):
        return True

    def shaded(cell: TableCell) -> bool:
        b = cell.bbox
        middle = Box(b.x, b.y, b.x + b.width, b.y + b.height).grow(-0.2 * min(b.width, b.height))
        return any(fill.covers(middle) for fill in fills)

    below = [cell for cell in cells if cell.row == 1]
    return all(shaded(cell) for cell in first) and not any(shaded(cell) for cell in below)
