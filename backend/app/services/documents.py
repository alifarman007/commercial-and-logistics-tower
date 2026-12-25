"""Operations on documents that the API offers."""

import asyncio
import hashlib
import uuid
from collections.abc import Sequence
from pathlib import Path, PurePosixPath
from typing import BinaryIO

from sqlalchemy import delete, func, or_, select, update
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import defer

from app.core.errors import AppError, ConflictError, NotFoundError
from app.extractors.base import OcrMode
from app.extractors.detect import detect
from app.models import Asset, Document, Page
from app.schemas.layout import clean_text
from app.services import storage

_CHUNK = 1024 * 1024


async def create_document(
    session: AsyncSession, stream: BinaryIO, filename: str | None, ocr_mode: OcrMode, max_bytes: int
) -> Document:
    """Check an upload, keep it, and put it in the queue."""
    name = _display_name(filename)
    incoming = await asyncio.to_thread(storage.new_upload_path)
    document_id = uuid.uuid4()
    try:
        size, digest = await asyncio.to_thread(_receive, stream, incoming, max_bytes)
        file_type = await asyncio.to_thread(detect, incoming, name)
        target = storage.source_path(document_id, file_type.extension)
        await asyncio.to_thread(target.parent.mkdir, parents=True)
        await asyncio.to_thread(incoming.replace, target)
        document = Document(
            id=document_id,
            filename=name,
            kind=file_type.kind,
            extension=file_type.extension,
            mime_type=file_type.mime_type,
            size_bytes=size,
            sha256=digest,
            ocr_mode=ocr_mode,
        )
        session.add(document)
        await session.commit()
    except BaseException:
        await asyncio.to_thread(storage.delete_document_files, document_id)
        raise
    finally:
        await asyncio.to_thread(incoming.unlink, missing_ok=True)
    await session.refresh(document)
    return document


async def list_documents(
    session: AsyncSession, *, limit: int, offset: int, status: str | None, search: str | None
) -> tuple[list[tuple[Document, int]], int]:
    """Newest first, each with the number of finished pages, plus the total number of matches."""
    conditions = []
    if status:
        conditions.append(Document.status == status)
    if search:
        conditions.append(Document.filename.icontains(clean_text(search), autoescape=True))
    done = (
        select(func.count())
        .where(Page.document_id == Document.id, Page.status != "pending")
        .correlate(Document)
        .scalar_subquery()
    )
    rows = await session.execute(
        select(Document, done)
        .where(*conditions)
        .order_by(Document.created_at.desc(), Document.id)
        .limit(limit)
        .offset(offset)
    )
    total = await session.scalar(select(func.count()).select_from(Document).where(*conditions))
    return [(document, count) for document, count in rows], total or 0


async def get_document(session: AsyncSession, document_id: uuid.UUID) -> Document:
    document = await session.get(Document, document_id)
    if document is None:
        raise NotFoundError("document_not_found", "This document does not exist.")
    return document


async def page_overview(session: AsyncSession, document_id: uuid.UUID) -> list[Page]:
    """All pages without their layout, which can be megabytes."""
    rows = await session.execute(
        select(
            *(c for c in Page.__table__.c if c.key not in ("layout", "text")),
            Page.layout.is_not(None).label("has_layout"),
        )
        .where(Page.document_id == document_id)
        .order_by(Page.page_number)
    )
    return list(rows)


async def get_page(
    session: AsyncSession, document_id: uuid.UUID, page_number: int, *, with_content: bool = False
) -> Page:
    """One page. Its layout and text can be megabytes, so they are loaded only on request."""
    query = select(Page).where(Page.document_id == document_id, Page.page_number == page_number)
    if not with_content:
        query = query.options(defer(Page.layout, raiseload=True), defer(Page.text, raiseload=True))
    page = await session.scalar(query)
    if page is None:
        await get_document(session, document_id)
        raise NotFoundError("page_not_found", f"Page {page_number} does not exist, or is not ready yet.")
    return page


async def pages_to_export(
    session: AsyncSession, document: Document, page_number: int | None
) -> Sequence[int]:
    """The pages an export has to show: all of them, also those that could not be read.

    Raises when there is nothing to show at all, or when the one page that was asked for has no content.
    """
    if page_number is None:
        if document.page_count:
            return range(1, document.page_count + 1)
        if document.status == "failed":
            raise ConflictError(document.error_code or "failed", document.error_message or "Reading failed.")
        raise ConflictError("document_not_ready", "The document has not been read yet. Try again shortly.")
    page = await get_page(session, document.id, page_number)
    if not await session.scalar(select(Page.layout.is_not(None)).where(Page.id == page.id)):
        raise ConflictError(
            page.error_code or "page_not_ready",
            page.error_message or f"Page {page_number} has not been read yet. Try again shortly.",
        )
    return [page_number]


async def page_with_assets(
    session: AsyncSession, document_id: uuid.UUID, page_number: int
) -> tuple[Page | None, dict[str, Asset]]:
    """A page and its pictures, both from the same moment although the worker may replace the page."""
    await session.connection(execution_options={"isolation_level": "REPEATABLE READ"})
    page = await session.scalar(
        select(Page).where(Page.document_id == document_id, Page.page_number == page_number)
    )
    if page is None:
        return None, {}
    assets = await session.scalars(select(Asset).where(Asset.page_id == page.id))
    return page, {asset.id.hex: asset for asset in assets}


async def page_texts(session: AsyncSession, document_id: uuid.UUID, numbers: Sequence[int]) -> list[str]:
    """The text of each page, or a note in its place, so that the pages stay countable."""
    rows = await session.execute(
        select(Page.page_number, Page.text, Page.error_message).where(Page.document_id == document_id)
    )
    found = {number: (text, problem) for number, text, problem in rows}
    result = []
    for number in numbers:
        text, problem = found.get(number, (None, None))
        result.append(text if text is not None else f"[{missing_page_note(number, problem)}]")
    return result


def missing_page_note(page_number: int, problem: str | None) -> str:
    if problem:
        return f"Page {page_number} could not be read: {problem}"
    return f"Page {page_number} has not been read yet."


async def get_asset(session: AsyncSession, document_id: uuid.UUID, asset_id: uuid.UUID) -> Asset:
    asset = await session.scalar(
        select(Asset)
        .join(Page, Page.id == Asset.page_id)
        .where(Asset.id == asset_id, Page.document_id == document_id)
    )
    if asset is None:
        raise NotFoundError("asset_not_found", "This picture does not exist.")
    return asset


async def reprocess(
    session: AsyncSession, document_id: uuid.UUID, ocr_mode: OcrMode | None, page_number: int | None = None
) -> Document:
    """Throw the result away and read the file again: all of it, or one page and those that failed."""
    document = await session.get(Document, document_id, with_for_update=True)
    if document is None:
        raise NotFoundError("document_not_found", "This document does not exist.")
    if document.status in ("queued", "processing"):
        raise ConflictError(
            "still_processing", "The document is still being read. Try again when it is done."
        )
    pages = select(Page.id).where(Page.document_id == document_id)
    if page_number is not None and not await session.scalar(pages.where(Page.page_number == page_number)):
        raise NotFoundError("page_not_found", f"Page {page_number} does not exist, or is not ready yet.")
    good = pages.where(Page.status == "completed", Page.page_number != page_number).limit(1)
    if page_number is not None and await session.scalar(good):
        # The worker goes on with the pages that are not completed, and leaves the others alone.
        await session.execute(
            update(Page)
            .where(
                Page.document_id == document_id,
                or_(Page.page_number == page_number, Page.status == "failed"),
            )
            .values(status="pending", error_code=None, error_message=None, finished_at=None)
        )
    else:
        await session.execute(delete(Page).where(Page.document_id == document_id))
        document.page_count = None
    document.status = "queued"
    document.ocr_mode = ocr_mode or document.ocr_mode
    document.attempts = 0
    document.error_code = document.error_message = None
    document.started_at = document.finished_at = None
    await session.commit()
    return document


async def delete_document(session: AsyncSession, document_id: uuid.UUID) -> None:
    """Delete a document at any time. A worker that is reading it notices and stops."""
    deleted = await session.scalar(delete(Document).where(Document.id == document_id).returning(Document.id))
    if deleted is None:
        raise NotFoundError("document_not_found", "This document does not exist.")
    await session.commit()
    await asyncio.to_thread(storage.delete_document_files, document_id)


def _display_name(filename: str | None) -> str:
    """The upload's own name without folders or control characters. Used for display only."""
    name = PurePosixPath((filename or "").replace("\\", "/")).name
    name = " ".join(clean_text(name).split())
    return name[-255:] or "document"


def _receive(stream: BinaryIO, target: Path, max_bytes: int) -> tuple[int, str]:
    digest, size = hashlib.sha256(), 0
    with target.open("wb") as file:
        while chunk := stream.read(_CHUNK):
            size += len(chunk)
            if size > max_bytes:
                raise AppError(
                    "file_too_large", f"The file is larger than {max_bytes // _CHUNK} MB.", status_code=413
                )
            digest.update(chunk)
            file.write(chunk)
    return size, digest.hexdigest()
