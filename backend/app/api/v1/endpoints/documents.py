import asyncio
import base64
import uuid
from collections.abc import AsyncIterator, Sequence
from pathlib import Path
from typing import Annotated, Any

from fastapi import APIRouter, Form, Query, Request, Response, UploadFile
from fastapi import Path as PathParameter
from fastapi.responses import FileResponse, PlainTextResponse, StreamingResponse

from app.api.deps import SessionDep, SettingsDep
from app.core.errors import NotFoundError
from app.db.session import get_session_factory
from app.export.html import PAGE_END, page_start, render_missing_page, render_page
from app.extractors.base import OcrMode
from app.models import Asset, Document, Page
from app.schemas.document import (
    DocumentDetail,
    DocumentList,
    DocumentStatus,
    DocumentSummary,
    ErrorInfo,
    ErrorResponse,
    PageDetail,
    PageSummary,
    Selection,
    SentFields,
    TokenUsage,
)
from app.schemas.layout import ImageElement, PageLayout
from app.services import documents, sending, storage

router = APIRouter(
    prefix="/documents",
    tags=["documents"],
    responses={code: {"model": ErrorResponse} for code in (404, 422)},
)

# Every new result gets new ids, so a URL never changes its content.
_CACHE_FOREVER = {
    "Cache-Control": "private, max-age=31536000, immutable",
    "X-Content-Type-Options": "nosniff",
}
_HTML_HEADERS = {
    "Content-Security-Policy": "default-src 'none'; img-src data:; style-src 'unsafe-inline'",
    "X-Content-Type-Options": "nosniff",
    "Cache-Control": "no-cache",
}
_NOT_READY = {409: {"model": ErrorResponse, "description": "There is nothing to show (yet)"}}

_MAX_INTEGER = 2**31 - 1  # what the database column holds
PageNumber = Annotated[int, PathParameter(ge=1, le=_MAX_INTEGER)]
PageQuery = Annotated[int | None, Query(alias="page", ge=1, le=_MAX_INTEGER, description="Only this page")]


def _answers(*media_types: str) -> dict[int | str, dict[str, Any]]:
    """Describes an answer that is not JSON. Its errors are."""
    content = {
        media_type: {
            "schema": {"type": "string"}
            if media_type.startswith("text/")
            else {"type": "string", "format": "binary"}
        }
        for media_type in media_types
    }
    return {200: {"description": "The content", "content": content}}


_PICTURES = _answers("image/png", "image/jpeg", "image/gif")


@router.post(
    "",
    status_code=202,
    summary="Upload a document",
    responses={code: {"model": ErrorResponse} for code in (413, 415)},
)
async def upload_document(
    request: Request,
    session: SessionDep,
    settings: SettingsDep,
    file: UploadFile,
    ocr_mode: Annotated[
        OcrMode,
        Form(
            description="'auto' uses the exact text stored in digital files and reads scans with the AI. "
            "'vision' reads every page with the AI, for files whose own text is known to be wrong."
        ),
    ] = "auto",
) -> DocumentDetail:
    """Accepts one file and returns at once. Poll `GET /documents/{id}` until the status is final."""
    document = await documents.create_document(
        session, file.file, file.filename, ocr_mode, settings.max_upload_mb * 1024 * 1024
    )
    _wake_worker(request)
    return _detail(request, document, [])


@router.get("", summary="List documents, newest first")
async def list_documents(
    session: SessionDep,
    limit: Annotated[int, Query(ge=1, le=200)] = 50,
    offset: Annotated[int, Query(ge=0, le=_MAX_INTEGER)] = 0,
    status: DocumentStatus | None = None,
    search: Annotated[str | None, Query(max_length=200, description="Part of the file name")] = None,
) -> DocumentList:
    rows, total = await documents.list_documents(
        session, limit=limit, offset=offset, status=status, search=search
    )
    return DocumentList(items=[DocumentSummary(**_summary(d, done)) for d, done in rows], total=total)


@router.get("/{document_id}", summary="Status and page overview")
async def get_document(request: Request, session: SessionDep, document_id: uuid.UUID) -> DocumentDetail:
    document = await documents.get_document(session, document_id)
    return _detail(request, document, await documents.page_overview(session, document_id))


@router.delete("/{document_id}", status_code=204, summary="Delete a document and all its files")
async def delete_document(session: SessionDep, document_id: uuid.UUID) -> Response:
    await documents.delete_document(session, document_id)
    return Response(status_code=204)


@router.post(
    "/{document_id}/reprocess",
    status_code=202,
    summary="Read the file again",
    responses={409: {"model": ErrorResponse}},
)
async def reprocess_document(
    request: Request,
    session: SessionDep,
    document_id: uuid.UUID,
    page: Annotated[
        int | None, Query(ge=1, le=_MAX_INTEGER, description="Only this page, and the pages that failed")
    ] = None,
    ocr_mode: OcrMode | None = None,
) -> DocumentDetail:
    document = await documents.reprocess(session, document_id, ocr_mode, page)
    _wake_worker(request)
    return _detail(request, document, await documents.page_overview(session, document_id))


@router.post(
    "/{document_id}/send",
    summary="Send selected fields to the connected system",
    responses={code: {"model": ErrorResponse} for code in (409, 502, 503, 504)},
)
async def send_fields(
    session: SessionDep, settings: SettingsDep, document_id: uuid.UUID, selection: Selection
) -> SentFields:
    """Posts the fields as JSON to `SEND_FIELDS_URL`. The answer is the JSON that was accepted there.

    Give every field as its page shows it. If one of them has changed since, nothing is sent.
    """
    return await sending.send_fields(session, document_id, selection.fields, settings)


@router.get("/{document_id}/pages/{page_number}", summary="One page: everything needed to redraw it")
async def get_page(
    request: Request, session: SessionDep, document_id: uuid.UUID, page_number: PageNumber
) -> PageDetail:
    page = await documents.get_page(session, document_id, page_number, with_content=True)
    layout = PageLayout.model_validate(page.layout) if page.layout else None
    if layout:
        for element in layout.elements:
            if isinstance(element, ImageElement):
                element.url = str(
                    request.app.url_path_for(
                        "get_asset", document_id=document_id, asset_id=uuid.UUID(element.asset_id)
                    )
                )
    return PageDetail(**_page_summary(request, page, layout is not None), layout=layout)


@router.get(
    "/{document_id}/pages/{page_number}/image",
    summary="Picture of the source page",
    response_class=FileResponse,
    responses=_PICTURES,
)
async def get_page_image(
    session: SessionDep, document_id: uuid.UUID, page_number: PageNumber
) -> FileResponse:
    page = await documents.get_page(session, document_id, page_number)
    if page.image_path is None:
        raise NotFoundError("no_page_image", "This kind of document has no page pictures.")
    return FileResponse(
        _existing(storage.resolve(document_id, page.image_path)),
        media_type=page.image_mime_type,
        headers=_CACHE_FOREVER,
    )


@router.get(
    "/{document_id}/assets/{asset_id}",
    summary="A logo, stamp, signature or photo from a page",
    response_class=FileResponse,
    responses=_PICTURES,
)
async def get_asset(session: SessionDep, document_id: uuid.UUID, asset_id: uuid.UUID) -> FileResponse:
    asset = await documents.get_asset(session, document_id, asset_id)
    return FileResponse(
        _existing(storage.resolve(document_id, asset.path)),
        media_type=asset.mime_type,
        headers=_CACHE_FOREVER,
    )


@router.get(
    "/{document_id}/file",
    summary="Download the uploaded file",
    response_class=FileResponse,
    responses=_answers("application/octet-stream"),
)
async def get_original(session: SessionDep, document_id: uuid.UUID) -> FileResponse:
    """The answer has the media type of the upload, for example application/pdf."""
    document = await documents.get_document(session, document_id)
    return FileResponse(
        _existing(storage.source_path(document_id, document.extension)),
        media_type=document.mime_type,
        filename=document.filename,
        headers={"X-Content-Type-Options": "nosniff"},
    )


@router.get(
    "/{document_id}/html",
    summary="The document redrawn as a web page",
    response_class=Response,
    responses=_NOT_READY | _answers("text/html"),
)
async def get_html(session: SessionDep, document_id: uuid.UUID, page_number: PageQuery = None) -> Response:
    """Self-contained HTML that looks like the source. All text in it can be selected and copied.

    A page that could not be read, or is not read yet, is shown as an empty sheet with a note.
    """
    document = await documents.get_document(session, document_id)
    numbers = await documents.pages_to_export(session, document, page_number)
    return StreamingResponse(
        _stream_html(document, numbers), media_type="text/html; charset=utf-8", headers=_HTML_HEADERS
    )


@router.get(
    "/{document_id}/text",
    summary="Plain text that follows the layout",
    response_class=Response,
    responses=_NOT_READY | _answers("text/plain"),
)
async def get_text(session: SessionDep, document_id: uuid.UUID, page_number: PageQuery = None) -> Response:
    """Pages are separated by a form feed. A note in square brackets stands for a page without a result."""
    document = await documents.get_document(session, document_id)
    numbers = await documents.pages_to_export(session, document, page_number)
    texts = await documents.page_texts(session, document_id, numbers)
    return PlainTextResponse("\n\f\n".join(texts), headers={"X-Content-Type-Options": "nosniff"})


async def _stream_html(document: Document, numbers: Sequence[int]) -> AsyncIterator[str]:
    yield page_start(document.filename)
    for number in numbers:
        # A session per page: a slow reader must not hold a connection while a page is being sent.
        async with get_session_factory()() as session:
            page, assets = await documents.page_with_assets(session, document.id, number)
        yield await asyncio.to_thread(_page_html, document.id, number, page, assets)
    yield PAGE_END


def _page_html(document_id: uuid.UUID, number: int, page: Page | None, assets: dict[str, Asset]) -> str:
    if page is None or page.layout is None:
        note = documents.missing_page_note(number, page.error_message if page else None)
        return render_missing_page(number, note, *((page.width, page.height) if page else ()))

    def load(element: ImageElement) -> str | None:
        asset = assets.get(uuid.UUID(element.asset_id).hex)
        path = storage.resolve(document_id, asset.path) if asset else None
        if path is None or not path.is_file():  # deleted or read again in this moment
            return None
        return f"data:{asset.mime_type};base64,{base64.b64encode(path.read_bytes()).decode('ascii')}"

    return render_page(PageLayout.model_validate(page.layout), load)


def _existing(path: Path) -> Path:
    if not path.is_file():
        raise NotFoundError("file_missing", "This file is no longer in the storage folder of the server.")
    return path


def _wake_worker(request: Request) -> None:
    if worker := getattr(request.app.state, "worker", None):
        worker.wake()


def _summary(document: Document, pages_done: int) -> dict[str, Any]:
    return {
        "id": document.id,
        "filename": document.filename,
        "kind": document.kind,
        "mime_type": document.mime_type,
        "size_bytes": document.size_bytes,
        "ocr_mode": document.ocr_mode,
        "status": document.status,
        "page_count": document.page_count,
        "pages_done": pages_done,
        "error": _error(document),
        "created_at": document.created_at,
        "started_at": document.started_at,
        "finished_at": document.finished_at,
    }


def _detail(request: Request, document: Document, pages: Sequence[Any]) -> DocumentDetail:
    return DocumentDetail(
        **_summary(document, sum(page.status != "pending" for page in pages)),
        pages=[PageSummary(**_page_summary(request, page, page.has_layout)) for page in pages],
        usage=TokenUsage(
            input_tokens=sum(page.input_tokens for page in pages),
            cached_input_tokens=sum(page.cached_input_tokens for page in pages),
            output_tokens=sum(page.output_tokens for page in pages),
        ),
    )


def _page_summary(request: Request, page: Page, has_layout: bool) -> dict[str, Any]:
    image_url = None
    if page.image_path:
        path = request.app.url_path_for(
            "get_page_image", document_id=page.document_id, page_number=page.page_number
        )
        image_url = f"{path}?v={page.id.hex[:12]}"
    return {
        "page_number": page.page_number,
        "name": page.name,
        "status": page.status,
        "has_layout": has_layout,
        "source": page.source,
        "width": page.width,
        "height": page.height,
        "image_url": image_url,
        "error": _error(page),
    }


def _error(row: Document | Page) -> ErrorInfo | None:
    return ErrorInfo(code=row.error_code, message=row.error_message or "") if row.error_code else None
