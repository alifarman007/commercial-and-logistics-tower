"""Everything that happens to one document between upload and result."""

import asyncio
import logging
import uuid
from contextlib import aclosing
from dataclasses import replace
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.core.config import Settings
from app.core.errors import AppError, one_line
from app.db.session import is_outage
from app.export.text import render_text
from app.extractors.base import AssetFile, ExtractContext, ImageFile, PageResult
from app.models import Asset, Document, Page
from app.schemas.layout import PageLayout
from app.services import storage
from app.vision.client import Usage
from app.vision.compare import same_text
from app.vision.reader import PageReader
from app.worker import queue
from app.worker.extraction import extract_pages

logger = logging.getLogger(__name__)

# Seconds to wait before a page is saved again. A short restart of the database must not cost pages
# that the AI has read, and that were paid for.
_SAVE_PAUSES = (1, 2, 4, 8, 15)


class DocumentPipeline:
    """Reads one document. Create one per document; ``run`` returns the final status."""

    def __init__(
        self,
        document: Document,
        worker: str,
        *,
        sessions: async_sessionmaker[AsyncSession],
        reader: PageReader,
        settings: Settings,
    ) -> None:
        self._document = document
        self._worker = worker
        self._sessions = sessions
        self._reader = reader
        self._settings = settings
        self._folder = storage.document_dir(document.id)
        self._failures: list[AppError] = []
        self._doubted: dict[int, tuple[PageResult, Usage]] = {}
        """Pages whose own text is not what they show, as far as the AI can tell. They are read like a
        scan. With what it cost to find that out."""
        self._pages_read = 0

    async def run(self) -> tuple[str, AppError | None]:
        try:
            done = await queue.finished_pages(self._sessions, self._document.id)
            self._pages_read = len(done)
            if not done:
                await asyncio.to_thread(storage.delete_results, self._document.id)
            await self._run_pages(self._document.ocr_mode, skip=done)
            if self._doubted:
                await self._run_pages("vision", only=set(self._doubted))
        except BaseExceptionGroup as group:
            raise _root_cause(group) from group
        if not self._pages_read and not self._failures:
            self._failures.append(AppError("empty_document", "This file has no pages."))
        if not self._failures:
            return "completed", None
        return "partial" if self._pages_read else "failed", self._failures[0]

    async def _run_pages(
        self, mode: str, *, skip: set[int] = frozenset(), only: set[int] | None = None
    ) -> None:
        context = ExtractContext(
            source=storage.source_path(self._document.id, self._document.extension),
            work_dir=self._folder,
            mode=mode,
            max_pages=self._settings.max_pages,
            soffice_path=self._settings.soffice_path,
        )
        pages = extract_pages(
            context, self._document.filename, timeout_seconds=self._settings.extraction_timeout_seconds
        )
        async with asyncio.TaskGroup() as tasks, aclosing(pages):
            try:
                async for page in pages:
                    number = page.layout.page_number
                    if number in skip or (only is not None and number not in only):
                        continue
                    if page.error:
                        await self._fail(page, AppError(page.error.code, page.error.message), Usage())
                    elif page.needs_vision or self._ai_can_add_to(page):
                        # Store what is known, so the client can show the page while the AI works on it.
                        spent = replace(self._doubted[number][1]) if number in self._doubted else Usage()
                        await self._save(page, page.layout, page.image, page.assets, spent, status="pending")
                        tasks.create_task(self._finish_page(page, spent))
                    else:
                        if page.regions:
                            page.layout.warnings.append(
                                "This page holds pictures that seem to contain text. They were not read, "
                                "because Azure is not configured."
                            )
                        await self._save(page, page.layout, page.image, page.assets, Usage())
                        self._pages_read += 1
            except AppError as error:
                # The file broke halfway. Pages that came out before that are still good.
                self._failures.append(error)

    def _ai_can_add_to(self, page: PageResult) -> bool:
        return self._reader.client.configured and (self._settings.ocr_extract_fields or bool(page.regions))

    async def _finish_page(self, page: PageResult, usage: Usage) -> None:
        number = page.layout.page_number
        try:
            if page.needs_vision:
                reading = await self._reader.read_scan(page, self._folder, usage)
                original, _ = self._doubted.get(number, (None, None))
                if original and same_text(original.layout, reading.layout):
                    # The doubt was wrong, and the text of the file is exact.
                    await self._save(original, original.layout, page.image, original.assets, usage)
                else:
                    await self._save(page, reading.layout, reading.image, reading.assets, usage)
            else:
                matches = await self._understand(page, usage)
                if not matches:
                    self._doubted[number] = page, usage
                    await self._save(page, page.layout, page.image, page.assets, usage, status="pending")
                    return
                await self._save(page, page.layout, page.image, page.assets, usage)
            self._pages_read += 1
        except Exception as error:
            if isinstance(error, queue.LeaseLostError) or is_outage(error):
                raise
            if isinstance(error, AppError):
                logger.warning("page %s of %s failed: %s", number, self._document.id, error)
            else:
                logger.exception("page %s of %s failed unexpectedly", number, self._document.id)
                error = AppError(
                    "internal_error", "This page could not be read because of an internal error."
                )
            await self._fail(page, error, usage)

    async def _fail(self, page: PageResult, error: AppError, usage: Usage) -> None:
        self._failures.append(error)
        await self._save(page, page.layout, page.image, page.assets, usage, status="failed", error=error)

    async def _understand(self, page: PageResult, usage: Usage) -> bool:
        """Let the AI add to a page whose text is already exact. Its failure never costs the page.

        Returns False when the AI says that the text in the file is not what the page shows.
        """
        layout = page.layout
        for region in page.regions:
            source = next(a for a in page.assets if a.id == region.asset_id)
            with _NoteFailure(layout, "The text inside a picture of this page could not be read"):
                page.assets += await self._reader.read_region(
                    layout, region, self._folder / source.path, self._folder, usage
                )
                layout.text = ""  # derived again, with what was added
        if self._settings.ocr_extract_fields:
            with _NoteFailure(layout, "The text is complete, but fields were not detected"):
                picture = self._folder / page.image.path if page.image else None
                return await self._reader.find_fields(layout, picture, usage)
        return True

    async def _save(
        self,
        page: PageResult,
        layout: PageLayout,
        image: ImageFile | None,
        assets: list[AssetFile],
        usage: Usage,
        *,
        status: str = "completed",
        error: AppError | None = None,
    ) -> None:
        # The text of a digital page is known from the start, that of a scan only when it was read.
        readable = status == "completed" or not (page.needs_vision or page.error)
        if readable and not layout.text:
            layout.text = await asyncio.to_thread(render_text, layout)
        used = {e.asset_id for e in layout.elements if e.type == "image"}
        values: dict[str, Any] = {
            "document_id": self._document.id,
            "page_number": layout.page_number,
            "status": status,
            "name": layout.name,
            "width": layout.width,
            "height": layout.height,
            "source": "vision" if page.needs_vision else "native",
            "vision_reason": page.vision_reason,
            "image_path": image.path if image else None,
            "image_mime_type": image.mime_type if image else None,
            "layout": layout.model_dump(mode="json") if readable else None,
            "text": layout.text if readable else None,
            "error_code": error.code if error else None,
            "error_message": error.message if error else None,
            "model": self._reader.client.model if usage.input_tokens else None,
            "input_tokens": usage.input_tokens,
            "cached_input_tokens": usage.cached_input_tokens,
            "output_tokens": usage.output_tokens,
            "finished_at": None if status == "pending" else datetime.now(UTC),
        }
        for pause in (*_SAVE_PAUSES, None):
            row = Page(id=uuid.uuid4(), **values)
            pictures = [
                Asset(
                    id=uuid.UUID(a.id),
                    page_id=row.id,
                    path=Path(a.path).as_posix(),
                    mime_type=a.mime_type,
                    width=a.width,
                    height=a.height,
                )
                for a in assets
                if a.id in used
            ]
            try:
                await queue.save_page(self._sessions, self._worker, row, pictures, page.total_pages)
                return
            except Exception as problem:
                if pause is None or not is_outage(problem):
                    raise
                logger.warning(
                    "page %s is saved again in %s s: %s", row.page_number, pause, one_line(problem)
                )
                await asyncio.sleep(pause)


class _NoteFailure:
    """Turns an error of the AI into a warning on the page, because the page is good without it."""

    def __init__(self, layout: PageLayout, message: str) -> None:
        self._layout = layout
        self._message = message

    def __enter__(self) -> None:
        return None

    def __exit__(self, _type: type | None, error: BaseException | None, _traceback: object) -> bool:
        if not isinstance(error, Exception):
            return False  # no error, or a cancellation
        warning = f"{self._message}."
        if isinstance(error, AppError):
            logger.warning("page %s: %s: %s", self._layout.page_number, self._message, error)
            warning = f"{self._message}: {error.message}"
        else:
            logger.error("page %s: %s", self._layout.page_number, self._message, exc_info=error)
        if warning not in self._layout.warnings:
            self._layout.warnings.append(warning)
        return True


def _root_cause(group: BaseExceptionGroup) -> BaseException:
    """The error that explains a failed task group: a lost claim first, then known errors."""
    leaves: list[BaseException] = []
    waiting: list[BaseException] = [group]
    while waiting:
        error = waiting.pop()
        if isinstance(error, BaseExceptionGroup):
            waiting.extend(error.exceptions)
        else:
            leaves.append(error)
    return min(leaves, key=lambda e: (not isinstance(e, queue.LeaseLostError), not isinstance(e, AppError)))
