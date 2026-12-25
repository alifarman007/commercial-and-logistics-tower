"""The OCR agent: reads a scanned page, looks for what it missed, and checks its own work.

The AI model supplies the words, their meaning and an approximate place. Pixel analysis supplies
what a language model is bad at: exact positions, ruling lines, colours, and proof that no ink on
the page was left unread.

    straighten -> read -> place on the ink -> read missed areas -> check against the picture
"""

import asyncio
import logging
from collections.abc import Sequence
from dataclasses import dataclass
from pathlib import Path

import numpy as np

from app.core.config import Settings
from app.core.errors import VisionError
from app.core.threads import run_to_end
from app.extractors.base import AssetFile, ImageFile, PageResult, VisionRegion
from app.schemas.layout import BBox, ImageElement, PageLayout, TextElement
from app.vision import pictures, prompts
from app.vision.assemble import build_fields, build_page, build_region, build_tables
from app.vision.boxes import covered
from app.vision.client import Usage, VisionClient
from app.vision.image_analysis import Box, PageAnalysis, rotate
from app.vision.scan import Scan, read_entry

logger = logging.getLogger(__name__)

MAX_FIELD_LINES = 600  # beyond this a page is a data table, not a form with fields
_MISSED_ROUNDS = 3
_OVERVIEW_SIDE = 1_700  # pixels; enough to see the structure of a page whose text is known already
_SERVICE_DOWN = {"azure_rate_limited", "azure_unavailable"}
_LATE_TEXT = "Some text was found only at a second look and may be missing in the fields and tables"


@dataclass
class PageReading:
    layout: PageLayout
    image: ImageFile
    assets: list[AssetFile]


@dataclass
class _Talk:
    """The questions about one page: what they cost and how long they may take."""

    client: VisionClient
    usage: Usage
    limit: asyncio.Timeout

    async def about_page(self, sent: pictures.Sent, task: str) -> prompts.PageAnswer:
        answer = await self.client.ask(
            instructions=prompts.READER_INSTRUCTIONS,
            pictures=[sent.picture],
            task=task,
            schema_name="page_reading",
            schema=prompts.PAGE_SCHEMA,
            usage=self.usage,
            limit=self.limit,
        )
        return prompts.parse_answer(prompts.PageAnswer, answer)

    async def about_fields(
        self, sent: pictures.Sent | None, lines: Sequence[tuple[int, Box, str]], *, find_tables: bool
    ) -> prompts.FieldsAnswer:
        """``lines`` are the id, the box and the text of every line, in pixels of the picture."""
        listing = [(number, tuple(map(round, box)), " ".join(text.split())) for number, box, text in lines]
        answer = await self.client.ask(
            instructions=prompts.FIELD_INSTRUCTIONS,
            pictures=[sent.picture] if sent else [],
            task=prompts.fields_task(listing, find_tables=find_tables),
            schema_name="document_fields",
            schema=prompts.FIELDS_SCHEMA,
            usage=self.usage,
            limit=self.limit,
        )
        return prompts.parse_answer(prompts.FieldsAnswer, answer)


class PageReader:
    def __init__(self, client: VisionClient, settings: Settings) -> None:
        self.client = client
        self._verify = settings.ocr_verify
        self._timeout = settings.ocr_page_timeout_seconds
        # Covers image work as well as model calls, so a long scan cannot fill the memory.
        self._slots = asyncio.Semaphore(settings.ocr_page_concurrency)

    async def read_scan(self, page: PageResult, work_dir: Path, usage: Usage) -> PageReading:
        """Read a page that exists only as pixels."""
        async with self._slots:
            rgb = await run_to_end(pictures.load, work_dir / page.image.path)
            unit = page.layout.width / rgb.shape[1]
            straight = await run_to_end(pictures.straighten, rgb)
            scan = await self._read(straight, usage, verify=self._verify)
            image = page.image
            if scan.rgb is not rgb:
                image = await run_to_end(_save_page_picture, scan.rgb, page.layout.page_number, work_dir)
            layout, assets = await run_to_end(build_page, scan, page.layout, unit, work_dir)
        return PageReading(layout=layout, image=image, assets=assets)

    async def read_region(
        self, layout: PageLayout, region: VisionRegion, picture: Path, work_dir: Path, usage: Usage
    ) -> list[AssetFile]:
        """Read a picture embedded in a digital page.

        A scanned insert is replaced by its text; a photo or logo stays and only gets its text attached.
        """
        async with self._slots:
            rgb = await run_to_end(pictures.load, picture)
            analysis = await run_to_end(PageAnalysis, rgb)
            if not await run_to_end(analysis.uncovered, []):
                return []  # nothing in it looks like text
            scan = await self._read(rgb, usage, analysis=analysis, verify=False)
            index, element = next((i, e) for i, e in enumerate(layout.elements) if e.id == region.element_id)
            layout.warnings += [warning for warning in scan.warnings if warning not in layout.warnings]
            # An insert that lies on its side stays a picture, because its text was read upright.
            if len(scan.lines) >= 3 and not scan.turned and not _is_mostly_picture(scan):
                elements, tables, assets = await run_to_end(
                    build_region, scan, region, layout.height, work_dir
                )
                layout.elements[index : index + 1] = elements
                layout.tables.extend(tables)
                return assets
        if isinstance(element, ImageElement):
            words = [p.read.text for p in scan.pictures] + [line.text for line in scan.lines]
            element.text = "\n".join(w for w in words if w) or None
            if scan.pictures:
                element.kind = scan.pictures[0].read.kind
                element.description = scan.pictures[0].read.description or None
        return []

    async def find_fields(self, layout: PageLayout, picture: Path | None, usage: Usage) -> bool:
        """Find label/value pairs and tables on a digital page.

        Returns False when the text in the file is not what the page shows, as far as the AI can tell.
        """
        # With the words of pictures: the AI would take a line that is not in its list for a fault.
        texts = [
            e for e in layout.elements if isinstance(e, TextElement | ImageElement) and (e.text or "").strip()
        ]
        if not 2 <= len(texts) <= MAX_FIELD_LINES:
            return True
        by_number = dict(enumerate(texts, start=1))
        async with self._slots:
            sent = None
            if picture:
                rgb = await run_to_end(pictures.load, picture)
                sent = await run_to_end(pictures.prepare, rgb, None)
            scale = sent.width / layout.width if sent else 1
            listing = [(number, _corners(e.bounds, scale), e.text) for number, e in by_number.items()]
            try:
                async with asyncio.timeout(self._timeout) as limit:
                    talk = _Talk(self.client, usage, limit)
                    # Tables with ruling lines were found already, and exactly.
                    answer = await talk.about_fields(sent, listing, find_tables=not layout.tables)
            except TimeoutError:
                raise _too_slow() from None
        layout.language = answer.language or None
        layout.document_type = answer.document_type or None
        layout.fields = build_fields(answer.fields, by_number)
        layout.tables = layout.tables or build_tables(answer.tables, by_number)
        return answer.text_matches_picture or not picture

    # --- the conversation about one picture -----------------------------------------------------

    async def _read(
        self, rgb: np.ndarray, usage: Usage, *, verify: bool, analysis: PageAnalysis | None = None
    ) -> Scan:
        """Read a picture. Once the first reading is there, nothing that fails later can lose it."""
        scan = None
        try:
            async with asyncio.timeout(self._timeout) as limit:
                talk = _Talk(self.client, usage, limit)
                scan, sent = await self._first_look(rgb, talk, analysis)
                await self._look_again(scan, sent, talk, verify=verify)
        except TimeoutError:
            if scan is None:
                raise _too_slow() from None
            scan.warnings.append("The text was not checked completely, because reading took too long.")
        return scan

    async def _first_look(
        self, rgb: np.ndarray, talk: _Talk, analysis: PageAnalysis | None
    ) -> tuple[Scan, pictures.Sent]:
        """Read everything once. A page lying on its side is turned and read again."""
        turned = 0
        for turns_left in (2, 1, 0):
            analysis = analysis or await run_to_end(PageAnalysis, rgb)
            sent = await run_to_end(pictures.prepare, rgb, analysis.text_height)
            task = prompts.read_page_task(sent.width, sent.height, may_turn=turns_left > 0)
            answer = await talk.about_page(sent, task)
            if not answer.rotation or not turns_left:
                break
            rgb = await run_to_end(rotate, rgb, answer.rotation)
            turned += answer.rotation
            analysis = None
        scan = Scan(rgb=rgb, analysis=analysis, turned=turned % 360)
        await run_to_end(scan.take, answer, sent.to_page)
        return scan, sent

    async def _look_again(self, scan: Scan, sent: pictures.Sent, talk: _Talk, *, verify: bool) -> None:
        """Improve a finished reading. A step that fails becomes a warning."""
        steps = [
            (self._read_missed, "Parts of this page that may hold more text could not be read"),
            (self._check, "The text was read, but not checked a second time"),
            (self._assign_again, _LATE_TEXT),
        ]
        for step, problem in steps:
            if (step == self._check and not (verify and scan.lines)) or (
                step == self._assign_again and not scan.changed
            ):
                continue
            try:
                await step(scan, sent, talk)
            except VisionError as error:
                logger.warning("%s: %s", problem, error)
                scan.warnings.append(f"{problem}: {error.message}")
                if error.code in _SERVICE_DOWN:
                    return

    async def _read_missed(self, scan: Scan, _sent: pictures.Sent, talk: _Talk) -> None:
        """Find ink that nothing explains and read just those parts, enlarged."""
        left_out = 0
        seen: list[Box] = []
        for _ in range(_MISSED_ROUNDS):
            regions = await run_to_end(scan.unexplained)
            # An area that is still there unchanged holds specks or a drawing, and no text.
            regions = [region for region in regions if not any(_same_place(region, old) for old in seen)]
            left_out = 0
            if not regions:
                break
            strips = await run_to_end(pictures.Strips, scan.rgb, regions, scan.analysis.text_height)
            left_out = strips.left_out
            seen += strips.regions
            task = prompts.read_missed_task(strips.sent.width, strips.sent.height)
            answer = await talk.about_page(strips.sent, task)
            lines = [line for entry in answer.lines for line in read_entry(entry, strips.sent.to_page)]
            added = scan.add(await run_to_end(strips.place, lines))
            logger.info("read %s areas again, %s new lines", len(regions), added)
            if not added and not left_out:
                break
        if left_out:
            scan.warnings.append(f"{left_out} small areas with possible text were not read again.")

    async def _check(self, scan: Scan, sent: pictures.Sent, talk: _Talk) -> None:
        """Show the model its own result beside the picture and apply its corrections."""
        task = prompts.check_task(
            sent.width,
            sent.height,
            [(line.id, line.text) for line in scan.lines],
            [picture.read.text for picture in scan.pictures],
        )
        answer = await talk.about_page(sent, task)
        await run_to_end(scan.apply_check, answer.lines, sent.to_page)

    async def _assign_again(self, scan: Scan, _sent: pictures.Sent, talk: _Talk) -> None:
        """Find fields and tables again, because the first reading did not know all lines."""
        if len(scan.lines) > MAX_FIELD_LINES:
            scan.warnings.append(f"{_LATE_TEXT}.")
            return
        sent = await run_to_end(pictures.prepare, scan.rgb, None, _OVERVIEW_SIDE)
        listing = [
            (line.id, tuple(value * sent.scale for value in line.box), line.text) for line in scan.lines
        ]
        answer = await talk.about_fields(sent, listing, find_tables=True)
        if not scan.assign(answer.fields, answer.tables):
            scan.warnings.append(f"{_LATE_TEXT}.")


def _corners(box: BBox, scale: float) -> Box:
    return (box.x * scale, box.y * scale, (box.x + box.width) * scale, (box.y + box.height) * scale)


def _same_place(one: Box, other: Box) -> bool:
    return covered(one, other) > 0.8 and covered(other, one) > 0.8


def _too_slow() -> VisionError:
    return VisionError("page_timeout", "Reading this page took too long and was stopped.")


def _save_page_picture(rgb: np.ndarray, page_number: int, work_dir: Path) -> ImageFile:
    relative = f"pages/page-{page_number:04d}-upright.jpg"
    (work_dir / relative).write_bytes(pictures.encode(rgb).data)
    return ImageFile(path=relative, mime_type="image/jpeg", width=rgb.shape[1], height=rgb.shape[0])


def _is_mostly_picture(scan: Scan) -> bool:
    height, width = scan.rgb.shape[:2]
    return any((p.box[2] - p.box[0]) * (p.box[3] - p.box[1]) > 0.5 * width * height for p in scan.pictures)
