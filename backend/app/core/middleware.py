"""What happens to every request before and after its endpoint."""

import logging

from fastapi import HTTPException
from starlette.datastructures import Headers
from starlette.responses import JSONResponse
from starlette.types import ASGIApp, Message, Receive, Scope, Send

from app.db.session import is_outage

logger = logging.getLogger(__name__)


class UnexpectedErrorMiddleware:
    """Answer outages and programming errors with the usual JSON.

    Starlette's own handler for them runs outside of all middleware. Its answer would lack the CORS
    headers, and a browser would only report that the request failed.
    """

    def __init__(self, app: ASGIApp) -> None:
        self._app = app

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        started = False

        async def watched(message: Message) -> None:
            nonlocal started
            started = started or message["type"] == "http.response.start"
            await send(message)

        try:
            await self._app(scope, receive, watched)
        except Exception as error:
            if started or scope["type"] != "http":
                raise  # the broken connection tells the client that the answer is incomplete
            logger.error("unhandled error in %s %s", scope["method"], scope["path"], exc_info=error)
            status, code, message = 500, "internal_error", "Something went wrong on the server."
            if is_outage(error):
                status, code = 503, "database_unavailable"
                message = "The database cannot be reached right now. Try again in a moment."
            body = {"error": {"code": code, "message": message}}
            await JSONResponse(body, status_code=status)(scope, receive, send)


class BodyLimitMiddleware:
    """Refuse oversized uploads while they arrive, before they fill the disk."""

    def __init__(self, app: ASGIApp, max_megabytes: int) -> None:
        self._app = app
        self._message = f"The file is larger than {max_megabytes} MB."
        # The multipart wrapper around the file needs a little room.
        self._limit = max_megabytes * 1024 * 1024 + 64 * 1024

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            await self._app(scope, receive, send)
            return
        declared = Headers(scope=scope).get("content-length", "")
        if declared.isdigit() and int(declared) > self._limit:
            body = {"error": {"code": "file_too_large", "message": self._message}}
            await JSONResponse(body, status_code=413)(scope, receive, send)
            return
        received = 0

        async def limited() -> Message:
            nonlocal received
            message = await receive()
            received += len(message.get("body", b""))
            if received > self._limit:
                raise HTTPException(413, {"code": "file_too_large", "message": self._message})
            return message

        await self._app(scope, limited, send)
