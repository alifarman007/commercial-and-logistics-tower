"""Run an extractor in its own process.

Uploaded files are untrusted and the parsers are native code: a hostile or damaged file may crash
or hang them. In a child process that costs one document, not the whole service, and a time limit
can really be enforced. Pages are handed over one by one, so the AI model can start on page 1
while page 2 is still being rendered.
"""

import asyncio
import errno
import logging
import multiprocessing
import signal
import tempfile
import time
from collections.abc import AsyncGenerator
from dataclasses import replace
from multiprocessing.connection import Connection
from pathlib import Path

from app.core.errors import AppError, ExtractionError
from app.core.threads import run_to_end
from app.extractors import office
from app.extractors.base import ExtractContext, PageResult
from app.worker.process_tree import ProcessTree, open_process_tree

logger = logging.getLogger(__name__)

STARTED, DONE = "started", "done"

_START_ATTEMPTS = 3
_DISK_FULL = {errno.ENOSPC, getattr(errno, "EDQUOT", errno.ENOSPC)}
_spawn = multiprocessing.get_context("spawn")


def _child(connection: Connection, context: ExtractContext, filename: str) -> None:
    """Entry point of the child process: send STARTED, the pages, then DONE or an error."""
    for name in ("SIGINT", "SIGBREAK"):
        # Ctrl+C reaches every process of the console. The service stops first, then it stops us.
        if hasattr(signal, name):
            signal.signal(getattr(signal, name), signal.SIG_IGN)
    try:
        open_process_tree()
        from app.extractors.detect import detect
        from app.extractors.registry import get_extractor

        connection.send(STARTED)
        extract = get_extractor(detect(context.source, filename))
        for page in extract(context):
            connection.send(page)
        connection.send(DONE)
    except AppError as error:
        connection.send(error)
    except MemoryError:
        connection.send(ExtractionError("file_too_complex", "The file needs too much memory to be read."))
    except Exception as error:
        logging.getLogger(__name__).exception("extractor failed")
        connection.send(_explain(error))
    finally:
        connection.close()


def _explain(error: Exception) -> ExtractionError:
    if isinstance(error, OSError) and error.errno in _DISK_FULL:
        return ExtractionError("disk_full", "The disk of the server is full.", 507)
    if isinstance(error, ImportError):
        return ExtractionError(
            "reader_failed", "The server lacks a part it needs for this kind of file. Its log names it.", 500
        )
    return ExtractionError(
        "damaged_file", f"The file could not be read ({type(error).__name__}). It may be damaged."
    )


async def extract_pages(
    context: ExtractContext, filename: str, *, timeout_seconds: float
) -> AsyncGenerator[PageResult, None]:
    """Yield the pages of a document as soon as each one is ready.

    Raises ExtractionError when the file cannot be read, crashes the parser, or takes too long.
    """
    context.work_dir.mkdir(parents=True, exist_ok=True)
    deadline = time.monotonic() + timeout_seconds
    for attempt in range(1, _START_ATTEMPTS + 1):
        reader, started = _Reader(context, filename), False
        try:
            await run_to_end(reader.start)
            while True:
                message = await run_to_end(reader.receive, 0.5)
                if message is None:
                    if time.monotonic() > deadline:
                        raise ExtractionError(
                            "extraction_timeout", "Reading the file took too long and was stopped."
                        )
                elif isinstance(message, PageResult):
                    yield message
                elif isinstance(message, AppError):
                    raise message
                elif message == DONE:
                    return
                else:
                    started = True
        except EOFError:
            logger.error("the process that read %s died with exit code %s", filename, reader.exit_code)
            if started:
                # When everything is being stopped, this process can be the first to go. The file is
                # only blamed when nobody cancels us in the meantime.
                await asyncio.sleep(2)
                raise ExtractionError(
                    "damaged_file", "The file made the reader crash. It is probably damaged."
                ) from None
        finally:
            await run_to_end(reader.close)
        await asyncio.sleep(attempt)  # it died before it touched the file, which says nothing about the file
    raise ExtractionError(
        "reader_failed", "The process that reads files could not be started. The server's log says more.", 500
    )


class _Reader:
    """The child process that reads one file, and what has to be cleaned up after it. Its methods block."""

    def __init__(self, context: ExtractContext, filename: str) -> None:
        self._context = context
        self._filename = filename
        self._temp_dir: Path | None = None
        self._receiver: Connection | None = None
        self._process: multiprocessing.context.SpawnProcess | None = None
        self._tree: ProcessTree | None = None
        self.exit_code: int | None = None

    def start(self) -> None:
        self._temp_dir = Path(tempfile.mkdtemp(prefix=office.TEMP_PREFIX))
        context = replace(self._context, temp_dir=self._temp_dir)
        self._receiver, sender = _spawn.Pipe(duplex=False)
        process = _spawn.Process(target=_child, args=(sender, context, self._filename), daemon=True)
        try:
            process.start()
        finally:
            sender.close()
        self._process, self._tree = process, ProcessTree(process)

    def receive(self, seconds: float) -> object | None:
        """The next message, or None when none came in time. Raises EOFError when the process is dead."""
        try:
            if self._receiver.poll(seconds):
                return self._receiver.recv()
            if self._process.is_alive():
                return None
            if self._receiver.poll(0):  # sent just before the end
                return self._receiver.recv()
        except (EOFError, BrokenPipeError):  # Windows reports either
            pass
        self._process.join(5)
        self.exit_code = self._process.exitcode
        raise EOFError

    def close(self) -> None:
        """Stop the process with everything it started, and remove its temporary files."""
        if self._process is not None:
            self._process.join(1)  # normally it has ended by itself
            self._tree.kill()
            self._process.join(10)
            self._process.close()
        if self._receiver is not None:
            self._receiver.close()
        if self._temp_dir is not None:
            office.clean_up(self._temp_dir)
