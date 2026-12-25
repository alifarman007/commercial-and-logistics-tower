import secrets
from collections.abc import AsyncIterator
from typing import Annotated
from urllib.parse import urlsplit

from fastapi import Depends, Request, Security
from fastapi.security import APIKeyHeader
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import Settings, get_settings
from app.core.errors import AppError
from app.db.session import get_session_factory


async def _session() -> AsyncIterator[AsyncSession]:
    async with get_session_factory()() as session:
        yield session


def require_access(
    request: Request,
    settings: Annotated[Settings, Depends(get_settings)],
    key: Annotated[str | None, Security(APIKeyHeader(name="X-API-Key", auto_error=False))],
) -> None:
    """With API_KEY set, callers must send it. Without it, only programs on this computer are trusted.

    A browser on this computer also runs the pages of strangers. They must neither send requests that
    change something nor reach the API under a name of their own that points to this computer.
    """
    if expected := settings.api_key:
        if not secrets.compare_digest((key or "").encode(), expected.get_secret_value().encode()):
            raise AppError("invalid_api_key", "The X-API-Key header is missing or wrong.", status_code=401)
        return
    host = request.headers.get("host", "")
    if urlsplit(f"//{host}").hostname not in settings.allowed_hosts:
        raise AppError(
            "unknown_host",
            f"The API was called as '{host}', which it does not know. Set API_KEY in backend/.env, or add "
            "that name to ALLOWED_HOSTS.",
            status_code=403,
        )
    origin = request.headers.get("origin")
    if (
        request.method not in ("GET", "HEAD", "OPTIONS")
        and origin is not None
        and origin not in settings.cors_origins
        and "*" not in settings.cors_origins
        and urlsplit(origin).netloc != host
    ):
        raise AppError(
            "unknown_origin",
            f"Web pages from {origin} may not use this API. Add that address to CORS_ORIGINS in backend/.env.",
            status_code=403,
        )


# Closed before the answer is sent: a slow download must not hold a database connection.
SessionDep = Annotated[AsyncSession, Depends(_session, scope="function")]
SettingsDep = Annotated[Settings, Depends(get_settings)]
