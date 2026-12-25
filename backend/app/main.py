"""The web service. Start it with ``uv run python scripts/dev.py`` or ``uvicorn app.main:app``."""

from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from fastapi import FastAPI, HTTPException, Request
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from starlette.exceptions import HTTPException as StarletteHTTPException
from starlette.middleware.gzip import GZipMiddleware

from app.api.v1.router import router
from app.core.config import get_settings
from app.core.errors import AppError
from app.core.logging import configure_logging
from app.core.middleware import BodyLimitMiddleware, UnexpectedErrorMiddleware
from app.db.session import get_engine, get_session_factory
from app.worker.runner import Worker


@asynccontextmanager
async def lifespan(app: FastAPI) -> AsyncIterator[None]:
    settings = get_settings()
    configure_logging(settings.log_level)
    app.state.worker = None
    if settings.worker_enabled:
        app.state.worker = Worker(settings, get_session_factory())
        app.state.worker.start()
    yield
    if app.state.worker:
        await app.state.worker.stop()
    await get_engine().dispose()


def create_app() -> FastAPI:
    settings = get_settings()
    app = FastAPI(
        title="OCR Agent API",
        version="1.0.0",
        description="Upload a document and get it back as positioned, copyable text that looks like the source.",
        lifespan=lifespan,
    )
    app.add_middleware(BodyLimitMiddleware, max_megabytes=settings.max_upload_mb)
    app.add_middleware(GZipMiddleware, minimum_size=2048, compresslevel=5)
    app.add_middleware(UnexpectedErrorMiddleware)
    # Outermost, so that error responses carry CORS headers too.
    app.add_middleware(
        CORSMiddleware,
        allow_origins=settings.cors_origins,
        allow_methods=["*"],
        allow_headers=["*"],
        expose_headers=["Content-Disposition"],
    )
    app.include_router(router)
    app.add_exception_handler(AppError, _app_error)
    app.add_exception_handler(RequestValidationError, _validation_error)
    app.add_exception_handler(StarletteHTTPException, _http_error)
    return app


def _error(status: int, code: str, message: str) -> JSONResponse:
    return JSONResponse({"error": {"code": code, "message": message}}, status_code=status)


async def _app_error(_: Request, error: AppError) -> JSONResponse:
    return _error(error.status_code, error.code, error.message)


async def _validation_error(_: Request, error: RequestValidationError) -> JSONResponse:
    problems = "; ".join(f"{'.'.join(map(str, e['loc'][1:]))}: {e['msg']}" for e in error.errors())
    return _error(422, "invalid_request", problems)


async def _http_error(_: Request, error: HTTPException) -> JSONResponse:
    if isinstance(error.detail, dict):
        return JSONResponse({"error": error.detail}, status_code=error.status_code)
    return _error(error.status_code, "http_error", str(error.detail))


app = create_app()
