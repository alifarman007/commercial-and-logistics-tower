"""The job queue: documents waiting in PostgreSQL.

A worker claims a document for a limited time and keeps extending that time while it works. If the
process dies, the time runs out and another worker continues with the pages that are still missing.
Every write checks that the claim is still held, so two workers can never mix their results.
"""

import uuid
from datetime import timedelta

from sqlalchemy import delete, func, or_, select, update
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.models import Asset, Document, Page

LEASE = timedelta(seconds=60)
MAX_ATTEMPTS = 3


class LeaseLostError(Exception):
    """The document was deleted, or another worker took it over."""


async def claim_next(sessions: async_sessionmaker[AsyncSession], worker: str) -> Document | None:
    """Take the oldest document that is waiting or was abandoned, or None."""
    async with sessions.begin() as session:
        document = await session.scalar(
            select(Document)
            .where(
                or_(
                    Document.status == "queued",
                    (Document.status == "processing") & (Document.locked_until < func.now()),
                )
            )
            .order_by(Document.created_at)
            .limit(1)
            .with_for_update(skip_locked=True)
        )
        if document is None:
            return None
        document.status = "processing"
        document.locked_by = worker
        document.locked_until = func.now() + LEASE
        document.started_at = func.coalesce(Document.started_at, func.now())
        document.attempts += 1
        await session.flush()
        await session.refresh(document)
        return document


async def extend_lease(
    sessions: async_sessionmaker[AsyncSession], document_id: uuid.UUID, worker: str
) -> None:
    async with sessions.begin() as session:
        result = await session.execute(
            update(Document).where(*_held_by(document_id, worker)).values(locked_until=func.now() + LEASE)
        )
        if result.rowcount == 0:
            raise LeaseLostError


async def release(sessions: async_sessionmaker[AsyncSession], document_id: uuid.UUID, worker: str) -> None:
    """Give a document back unfinished, e.g. when the service is stopped."""
    async with sessions.begin() as session:
        await session.execute(
            update(Document)
            .where(*_held_by(document_id, worker))
            .values(status="queued", locked_by=None, locked_until=None, attempts=Document.attempts - 1)
        )


async def finish(
    sessions: async_sessionmaker[AsyncSession],
    document_id: uuid.UUID,
    worker: str,
    status: str,
    *,
    error_code: str | None = None,
    error_message: str | None = None,
) -> None:
    """Store the final status. A page that is still waiting then will not get a result any more."""
    async with sessions.begin() as session:
        result = await session.execute(
            update(Document)
            .where(*_held_by(document_id, worker))
            .values(
                status=status,
                error_code=error_code,
                error_message=error_message,
                locked_by=None,
                locked_until=None,
                finished_at=func.now(),
            )
        )
        if result.rowcount == 0:
            raise LeaseLostError
        await session.execute(
            update(Page)
            .where(Page.document_id == document_id, Page.status == "pending")
            .values(
                status="failed",
                error_code=error_code or "not_finished",
                error_message=error_message or "This page was not finished.",
                finished_at=func.now(),
            )
        )


async def finished_pages(sessions: async_sessionmaker[AsyncSession], document_id: uuid.UUID) -> set[int]:
    """Pages an earlier attempt completed. They are not read, and not paid for, again."""
    async with sessions() as session:
        return set(
            await session.scalars(
                select(Page.page_number).where(Page.document_id == document_id, Page.status == "completed")
            )
        )


async def save_page(
    sessions: async_sessionmaker[AsyncSession], worker: str, page: Page, assets: list[Asset], total_pages: int
) -> None:
    """Store a page and its pictures, replacing what was stored for it before."""
    async with sessions.begin() as session:
        # Locks the row, so the document cannot be deleted or handed over halfway.
        held = await session.scalar(
            select(Document).where(*_held_by(page.document_id, worker)).with_for_update(key_share=True)
        )
        if held is None:
            raise LeaseLostError
        held.page_count = total_pages
        await session.execute(
            delete(Page).where(Page.document_id == page.document_id, Page.page_number == page.page_number)
        )
        session.add(page)
        await session.flush()
        session.add_all(assets)


def _held_by(document_id: uuid.UUID, worker: str) -> tuple:
    return (Document.id == document_id, Document.locked_by == worker, Document.status == "processing")
