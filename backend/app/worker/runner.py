"""Background worker: takes documents from the queue and reads them."""

import asyncio
import contextlib
import logging
import os
import socket

from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.core.config import Settings
from app.core.errors import AppError, one_line
from app.db.session import is_outage
from app.extractors import office
from app.models import Document
from app.services import storage
from app.vision.client import VisionClient
from app.vision.reader import PageReader
from app.worker import queue
from app.worker.pipeline import DocumentPipeline

logger = logging.getLogger(__name__)

_POLL_SECONDS = 2
_HEARTBEAT_SECONDS = queue.LEASE.total_seconds() / 4


class Worker:
    def __init__(self, settings: Settings, sessions: async_sessionmaker[AsyncSession]) -> None:
        self._settings = settings
        self._sessions = sessions
        self._reader = PageReader(VisionClient(settings), settings)
        self._wake = asyncio.Event()
        self._loops: list[asyncio.Task[None]] = []
        self._tidying: asyncio.Task[None] | None = None

    def start(self) -> None:
        name = f"{socket.gethostname()}:{os.getpid()}"
        self._loops = [
            asyncio.create_task(self._loop(f"{name}:{number}"), name=f"worker-{number}")
            for number in range(self._settings.worker_concurrency)
        ]
        self._tidying = asyncio.create_task(self._tidy(), name="tidy")
        if not self._reader.client.configured:
            logger.warning(
                "Azure is not configured: digital PDFs, Office files and spreadsheets work, scans do not. "
                "Fill in AZURE_FOUNDRY_ENDPOINT and AZURE_FOUNDRY_API_KEY in backend/.env."
            )

    @property
    def is_running(self) -> bool:
        return bool(self._loops) and not any(task.done() for task in self._loops)

    def wake(self) -> None:
        """Look for work now instead of at the next poll."""
        self._wake.set()

    async def stop(self) -> None:
        tasks = [*self._loops, self._tidying]
        for task in tasks:
            task.cancel()
        await asyncio.gather(*tasks, return_exceptions=True)
        await self._reader.client.close()

    async def _loop(self, name: str) -> None:
        """Runs until it is cancelled. No error may end it, because nobody would start it again."""
        while True:
            self._wake.clear()
            try:
                if document := await queue.claim_next(self._sessions, name):
                    await self._process(document, name)
                    continue
            except Exception as error:
                if is_outage(error):
                    logger.error("database or disk out of reach, trying again in 5 s: %s", one_line(error))
                else:
                    logger.exception("worker %s: unexpected error, continuing", name)
                await asyncio.sleep(5)
                continue
            with contextlib.suppress(TimeoutError):
                await asyncio.wait_for(self._wake.wait(), _POLL_SECONDS)

    async def _process(self, document: Document, name: str) -> None:
        logger.info("reading %s (%s)", document.id, document.filename)
        try:
            status, error = await self._read(document, name)
            await queue.finish(
                self._sessions,
                document.id,
                name,
                status,
                error_code=error.code if error else None,
                error_message=error.message if error else None,
            )
            logger.info("%s: %s", document.id, status)
        except asyncio.CancelledError:  # the service is stopping
            await self._give_back(document, name)
            raise
        except queue.LeaseLostError:
            logger.info("%s was deleted or taken over while it was read", document.id)
            if not await self._exists(document):
                await asyncio.to_thread(storage.delete_document_files, document.id)

    async def _read(self, document: Document, name: str) -> tuple[str, AppError | None]:
        """Returns the final status of the document and the reason for it."""
        if document.attempts > queue.MAX_ATTEMPTS:
            return (
                "partial" if await queue.finished_pages(self._sessions, document.id) else "failed",
                AppError(
                    "processing_interrupted",
                    "Processing was interrupted several times. The file may be too demanding.",
                ),
            )
        try:
            return await self._run_while_held(document, name)
        except queue.LeaseLostError:
            raise
        except Exception as error:
            if is_outage(error):
                raise  # the claim runs out, and the document is continued when the database is back
            logger.exception("reading %s failed unexpectedly", document.id)
            return "failed", AppError("internal_error", "Reading failed because of an internal error.")

    async def _run_while_held(self, document: Document, name: str) -> tuple[str, AppError | None]:
        """Read the document, and stop at once when the claim on it is lost."""
        pipeline = DocumentPipeline(
            document, name, sessions=self._sessions, reader=self._reader, settings=self._settings
        )
        reading = asyncio.create_task(pipeline.run())
        heartbeat = asyncio.create_task(self._heartbeat(document, name))
        try:
            await asyncio.wait((reading, heartbeat), return_when=asyncio.FIRST_COMPLETED)
            # The heartbeat only ends by raising LeaseLostError.
            return await (reading if reading.done() else heartbeat)
        finally:
            reading.cancel()
            heartbeat.cancel()
            await asyncio.gather(reading, heartbeat, return_exceptions=True)

    async def _heartbeat(self, document: Document, name: str) -> None:
        while True:
            await asyncio.sleep(_HEARTBEAT_SECONDS)
            try:
                await queue.extend_lease(self._sessions, document.id, name)
            except queue.LeaseLostError:
                raise
            except Exception as error:
                logger.warning("could not extend the claim on %s: %s", document.id, one_line(error))

    async def _give_back(self, document: Document, name: str) -> None:
        """Put a document back into the queue. If that fails, its claim runs out by itself.

        Never raises: the caller is being cancelled, and an error here would hide that.
        """
        try:
            async with asyncio.timeout(5):
                await queue.release(self._sessions, document.id, name)
        except Exception as error:
            logger.warning("could not give %s back: %s", document.id, one_line(error))

    async def _exists(self, document: Document) -> bool:
        async with self._sessions() as session:
            return await session.get(Document, document.id) is not None

    async def _tidy(self) -> None:
        """Remove files that a crash or a file lock left behind: at the start, then every few minutes."""
        jobs = (storage.remove_abandoned_uploads, office.remove_leftovers, storage.finish_deletions)
        while True:
            for job in jobs:
                try:
                    await asyncio.to_thread(job)
                except Exception as error:
                    logger.warning("%s failed: %s", job.__name__, one_line(error))
            await asyncio.sleep(120)
