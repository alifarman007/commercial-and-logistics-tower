"""Nothing is lost or done twice when workers crash, stop or compete."""

import asyncio
import uuid
from datetime import timedelta

import pytest
from sqlalchemy import func, select, update

from app.db.session import get_session_factory
from app.models import Document, Page
from app.worker import queue


@pytest.fixture
async def sessions(database):
    return get_session_factory()


async def add(sessions, **values) -> uuid.UUID:
    document = Document(
        filename="a.txt", kind="text", extension=".txt", mime_type="text/plain", size_bytes=1, sha256="0" * 64
    )
    for name, value in values.items():
        setattr(document, name, value)
    async with sessions.begin() as session:
        session.add(document)
    return document.id


def page(document_id, number=1, status="completed") -> Page:
    return Page(
        id=uuid.uuid4(),
        document_id=document_id,
        page_number=number,
        status=status,
        width=1,
        height=1,
        source="native",
    )


async def expire(sessions, document_id) -> None:
    async with sessions.begin() as session:
        await session.execute(
            update(Document)
            .where(Document.id == document_id)
            .values(locked_until=func.now() - timedelta(seconds=1))
        )


async def test_many_workers_never_get_the_same_document(sessions):
    ids = {await add(sessions) for _ in range(8)}
    claimed = await asyncio.gather(*(queue.claim_next(sessions, f"w{n}") for n in range(12)))
    got = [d.id for d in claimed if d]
    assert len(got) == len(set(got)) == 8
    assert set(got) == ids


async def test_abandoned_document_is_continued_by_another_worker(sessions):
    document_id = await add(sessions)
    first = await queue.claim_next(sessions, "first")
    assert first.attempts == 1
    assert await queue.claim_next(sessions, "second") is None  # still held
    await queue.save_page(sessions, "first", page(document_id, 1), [], 2)

    await expire(sessions, document_id)
    second = await queue.claim_next(sessions, "second")
    assert (second.id, second.attempts) == (document_id, 2)
    assert await queue.finished_pages(sessions, document_id) == {1}

    # The first worker wakes up late: it must not be able to write any more.
    with pytest.raises(queue.LeaseLostError):
        await queue.save_page(sessions, "first", page(document_id, 2), [], 2)
    with pytest.raises(queue.LeaseLostError):
        await queue.extend_lease(sessions, document_id, "first")
    with pytest.raises(queue.LeaseLostError):
        await queue.finish(sessions, document_id, "first", "failed")
    async with sessions() as session:
        assert (await session.get(Document, document_id)).status == "processing"


async def test_stopping_gives_the_document_back_without_using_up_an_attempt(sessions):
    document_id = await add(sessions)
    await queue.claim_next(sessions, "w")
    await queue.release(sessions, document_id, "w")
    again = await queue.claim_next(sessions, "w2")
    assert (again.id, again.attempts) == (document_id, 1)


async def test_saving_a_page_twice_replaces_it(sessions):
    document_id = await add(sessions)
    await queue.claim_next(sessions, "w")
    await queue.save_page(sessions, "w", page(document_id, 1, "pending"), [], 1)
    await queue.save_page(sessions, "w", page(document_id, 1, "completed"), [], 1)
    async with sessions() as session:
        assert list(await session.scalars(select(Page.status))) == ["completed"]


async def test_saving_a_page_of_a_deleted_document(sessions):
    document_id = await add(sessions)
    await queue.claim_next(sessions, "w")
    async with sessions.begin() as session:
        await session.delete(await session.get(Document, document_id))
    with pytest.raises(queue.LeaseLostError):
        await queue.save_page(sessions, "w", page(document_id), [], 1)
