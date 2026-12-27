"""Sends selected fields to another program: one POST request with JSON to SEND_FIELDS_URL."""

import asyncio
import logging
import uuid
from collections.abc import Sequence
from datetime import UTC, datetime

import httpx2
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import Settings
from app.core.errors import AppError, ConflictError, one_line
from app.models import Page
from app.schemas.document import SelectedField, SentField, SentFields
from app.services import documents

logger = logging.getLogger(__name__)

# The receiver may store the fields before it answers. Every piece of an answer starts the 20 seconds anew, so
# there is a limit for the whole delivery too.
_TIMEOUT = httpx2.Timeout(20, connect=5)
_LIMIT = 30


async def send_fields(
    session: AsyncSession, document_id: uuid.UUID, selected: Sequence[SelectedField], settings: Settings
) -> SentFields:
    """Send the fields and wait until the receiver has accepted them.

    There is one attempt only. Trying again by itself could deliver the same fields twice.
    """
    if settings.send_fields_url is None:
        raise AppError(
            "send_not_configured",
            "Sending is not set up yet. Set SEND_FIELDS_URL in backend/.env to the address that should "
            "receive the fields, then restart the backend.",
            503,
        )
    document = await documents.get_document(session, document_id)
    message = SentFields(
        document_id=document_id,
        filename=document.filename,
        sent_at=datetime.now(UTC).replace(microsecond=0),
        fields=await _as_stored(session, document_id, selected),
    )
    await session.close()  # a slow receiver must not hold a database connection
    await _deliver(message, settings)
    logger.info("%s fields of %s were sent", len(message.fields), document_id)
    return message


async def _as_stored(
    session: AsyncSession, document_id: uuid.UUID, selected: Sequence[SelectedField]
) -> list[SentField]:
    """The selected fields from the database, in the order of the pages.

    A page can have been read again since the person selected something on it. Its ids then stand for other
    fields, so everything that the person saw must still be the same. Otherwise nothing is sent.
    """
    wanted = {(field.page, field.id, field.key, field.label, field.value) for field in selected}
    rows = await session.execute(
        select(Page.page_number, Page.layout["fields"])
        .where(
            Page.document_id == document_id,
            Page.page_number.in_({page for page, *_ in wanted}),
            Page.status == "completed",  # before that, the fields can still change
        )
        .order_by(Page.page_number)
    )
    result = []
    for number, fields in rows:
        for field in fields or ():
            seen = (number, field["id"], field["key"], field["label"], field["value"])
            if seen in wanted:
                wanted.remove(seen)
                result.append(SentField(page=number, **field))
    if wanted:
        raise ConflictError("fields_changed", _changed_note(sorted({page for page, *_ in wanted})))
    return result


def _changed_note(pages: list[int]) -> str:
    if len(pages) == 1:
        return (
            f"Page {pages[0]} was read again after you selected its fields, or is still being read. "
            "Open the page and select them again."
        )
    return (
        f"Pages {', '.join(map(str, pages[:-1]))} and {pages[-1]} were read again after you selected their "
        "fields, or are still being read. Open the pages and select them again."
    )


async def _deliver(message: SentFields, settings: Settings) -> None:
    """Every failure says whether the fields can have arrived. The address and the key stay out of the log."""
    no_answer = AppError(
        "receiver_no_answer", "The receiver gave no answer. Please check there before you send again.", 504
    )
    headers = {"Content-Type": "application/json"}
    if settings.send_fields_header:
        name, value = settings.send_fields_header.get_secret_value().split(":", 1)
        headers[name] = value.strip()
    try:
        async with (
            asyncio.timeout(_LIMIT),
            httpx2.AsyncClient(timeout=_TIMEOUT) as client,
            # Only the status counts. An answer that breaks off after it is an acceptance all the same.
            client.stream(
                "POST", str(settings.send_fields_url), content=message.model_dump_json(), headers=headers
            ) as answer,
        ):
            status = answer.status_code
    except (httpx2.ConnectError, httpx2.ConnectTimeout, httpx2.ProxyError) as error:
        logger.warning("fields of %s were not sent: %s", message.document_id, one_line(error))
        raise AppError(
            "receiver_unreachable", "The receiver cannot be reached. Please try again later.", 502
        ) from None
    except (httpx2.HTTPError, OSError) as error:
        logger.warning("no answer about the fields of %s: %s", message.document_id, type(error).__name__)
        raise no_answer from None
    # These come from a gateway. The program behind it can have stored the fields all the same.
    if status in (502, 504):
        logger.warning("no answer about the fields of %s: HTTP %s", message.document_id, status)
        raise no_answer
    if not 200 <= status < 300:
        logger.warning("fields of %s were refused: HTTP %s", message.document_id, status)
        raise AppError(
            "receiver_refused",
            f"The receiver did not accept the fields (HTTP {status}). Please tell the person who looks after it.",
            502,
        )
