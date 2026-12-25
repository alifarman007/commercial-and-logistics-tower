"""A hostile or damaged file may crash or hang its reader, but never the service."""

import asyncio
import contextlib
import errno
import faulthandler
import multiprocessing
import os
import subprocess
import sys
import tempfile
import time
from pathlib import Path

import pytest

from app.core.errors import ExtractionError
from app.extractors import office
from app.extractors.base import ExtractContext, PageResult
from app.schemas.layout import PageLayout
from app.worker import extraction


def _page(number: int) -> PageResult:
    return PageResult(layout=PageLayout(page_number=number, width=10, height=10), total_pages=3)


# These run in the child process, in place of the real reader.


def work(connection, _context, _filename):
    for message in (extraction.STARTED, _page(1), _page(2), extraction.DONE):
        connection.send(message)


def crash(connection, _context, _filename):
    for message in (extraction.STARTED, _page(1), _page(2)):
        connection.send(message)
    faulthandler._read_null()  # a real access violation, as a native parser would cause


def hang(connection, _context, _filename):
    connection.send(extraction.STARTED)
    connection.send(_page(1))
    time.sleep(60)


def refuse(connection, _context, _filename):
    connection.send(extraction.STARTED)
    connection.send(ExtractionError("password_protected", "The file needs a password."))


def die_at_start(_connection, context, _filename):
    with (context.work_dir / "starts").open("a") as file:
        file.write("x")
    os._exit(1)


def die_at_first_start(connection, context, filename):
    if not (context.work_dir / "starts").exists():
        die_at_start(connection, context, filename)
    work(connection, context, filename)


_BEAT = "import sys, time\nwhile True: open(sys.argv[1], 'w').write(str(time.time())); time.sleep(0.05)"


def start_a_program(connection, context, filename):
    """Leaves a copy of the document in the temporary folder, as an interrupted conversion does."""
    (context.temp_dir / "copy.docx").write_text("secret")
    (context.work_dir / "folder").write_text(str(context.temp_dir))
    beat = context.work_dir / "beat"
    subprocess.Popen([sys.executable, "-c", _BEAT, str(beat)])
    while not beat.exists():
        time.sleep(0.05)
    hang(connection, context, filename)


def _temporary_folder(context) -> Path:
    return Path((context.work_dir / "folder").read_text())


@pytest.fixture
def context(tmp_path) -> ExtractContext:
    return ExtractContext(source=tmp_path / "x", work_dir=tmp_path)


@pytest.fixture
def read(monkeypatch, context):
    async def run(child, *, timeout_seconds=30.0, busy=0.0):
        """The pages that arrive, and the error at the end if there is one."""
        monkeypatch.setattr(extraction, "_child", child)
        pages = []
        try:
            async for page in extraction.extract_pages(context, "x", timeout_seconds=timeout_seconds):
                pages.append(page.layout.page_number)
                await asyncio.sleep(busy)
        except ExtractionError as error:
            return pages, error
        return pages, None

    return run


async def test_pages_arrive_in_order(read):
    assert await read(work) == ([1, 2], None)
    assert not multiprocessing.active_children()


@pytest.mark.parametrize("busy", [0, 1.5])
async def test_crash_costs_one_document_and_keeps_its_finished_pages(read, busy):
    pages, error = await read(crash, busy=busy)
    assert pages == [1, 2]
    assert error.code == "damaged_file"


async def test_endless_file_is_stopped(read):
    started = time.monotonic()
    pages, error = await read(hang, timeout_seconds=3)
    assert pages == [1]
    assert error.code == "extraction_timeout"
    assert time.monotonic() - started < 10
    assert not multiprocessing.active_children()


async def test_known_errors_arrive_unchanged(read):
    pages, error = await read(refuse)
    assert (pages, error.code, error.message, error.status_code) == (
        [], "password_protected", "The file needs a password.", 422,
    )  # fmt: skip


async def test_reader_that_cannot_start_is_not_blamed_on_the_file(read, context):
    pages, error = await read(die_at_start)
    assert (pages, error.code, error.status_code) == ([], "reader_failed", 500)
    assert (context.work_dir / "starts").read_text() == "xxx"


async def test_reader_is_started_again(read):
    assert await read(die_at_first_start) == ([1, 2], None)


@pytest.mark.parametrize("times", [1, 3])
async def test_cancelling_stops_the_process_and_its_programs(monkeypatch, context, times):
    monkeypatch.setattr(extraction, "_child", start_a_program)

    async def consume():
        async for _ in extraction.extract_pages(context, "x", timeout_seconds=60):
            reached.set()

    reached = asyncio.Event()
    task = asyncio.create_task(consume())
    await asyncio.wait_for(reached.wait(), 20)
    for _ in range(times):  # for example Ctrl+C, and again because it takes a moment
        task.cancel()
        await asyncio.sleep(0.05)
    with pytest.raises(asyncio.CancelledError):
        await task
    assert not multiprocessing.active_children()
    assert not _temporary_folder(context).exists()
    beat = context.work_dir / "beat"
    last = beat.stat().st_mtime
    await asyncio.sleep(0.5)
    assert beat.stat().st_mtime == last


@pytest.mark.parametrize(
    ("error", "code"),
    [
        (OSError(errno.ENOSPC, "No space left on device"), "disk_full"),
        (ImportError("no module"), "reader_failed"),
        (ValueError("odd"), "damaged_file"),
    ],
)
def test_unexpected_errors_are_explained(error, code):
    explained = extraction._explain(error)
    assert explained.code == code
    assert str(error) not in explained.message


def test_leftovers_of_a_killed_service_are_removed(monkeypatch, tmp_path):
    monkeypatch.setattr(tempfile, "gettempdir", lambda: str(tmp_path))
    stopped = []
    monkeypatch.setattr(office, "_stop_office", lambda process, before: stopped.append(process))
    old, new = tmp_path / f"{office.TEMP_PREFIX}old", tmp_path / f"{office.TEMP_PREFIX}new"
    other = tmp_path / "other"
    for folder in (old, new, other):
        folder.mkdir()
        (folder / "WINWORD.before").touch()
    for folder in (old, other):
        os.utime(folder, (time.time() - 4 * 3600,) * 2)
    monkeypatch.setattr(office, "_office_lock", contextlib.nullcontext)
    office.remove_leftovers()
    assert [old.exists(), new.exists(), other.exists()] == [False, True, True]
    assert stopped == ["WINWORD"]
