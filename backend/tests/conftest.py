"""Shared fixtures. Tests use the separate ``<database>_test`` database, a temporary storage folder
and a fake Azure service; they never touch real documents and never call the real model."""

import asyncio
import os
import tempfile
import time
from collections.abc import AsyncIterator, Iterator
from pathlib import Path
from typing import Any

import httpx
import pytest
from sqlalchemy import text
from sqlalchemy.engine import make_url

from app.core.config import Settings
from tests.fake_azure import FakeAzure

_fake = FakeAzure()
_storage = tempfile.TemporaryDirectory(prefix="ocr-tests-", ignore_cleanup_errors=True)
_url = make_url(Settings().database_url)
if not _url.database.endswith("_test"):
    _url = _url.set(database=f"{_url.database}_test")

# Set before anything reads the settings; real environment variables win over backend/.env.
os.environ.update(
    DATABASE_URL=_url.render_as_string(hide_password=False),
    STORAGE_DIR=_storage.name,
    AZURE_FOUNDRY_ENDPOINT=_fake.endpoint,
    AZURE_FOUNDRY_API_KEY="test-key",
    AZURE_FOUNDRY_DEPLOYMENT="gpt-6.3-astra",
    OCR_IMAGE_DETAIL="original",
    OCR_VERIFY="true",
    OCR_EXTRACT_FIELDS="true",
    MAX_UPLOAD_MB="5",
    MAX_PAGES="50",
    API_KEY="",
    WORKER_CONCURRENCY="2",
    # Nobody listens there. An empty value would leave the address of backend/.env in place.
    SEND_FIELDS_URL="http://127.0.0.1:9/",
)


@pytest.fixture(scope="session")
def _azure_server() -> Iterator[FakeAzure]:
    _fake.start()
    yield _fake
    _fake.stop()


@pytest.fixture
def azure(_azure_server: FakeAzure) -> FakeAzure:
    _azure_server.reset()
    return _azure_server


@pytest.fixture(scope="session")
def storage_dir() -> Path:
    return Path(_storage.name)


@pytest.fixture(scope="session")
def _schema() -> None:
    """Build the test database with the real migrations."""
    from alembic import command
    from alembic.config import Config

    from app.core.config import BACKEND_DIR

    config = Config(BACKEND_DIR / "alembic.ini")
    config.attributes["configure_logging"] = False
    command.upgrade(config, "head")


@pytest.fixture
async def database(_schema: None) -> AsyncIterator[None]:
    from app.db.session import get_engine

    async with get_engine().begin() as connection:
        await connection.execute(text("TRUNCATE documents CASCADE"))
    yield


@pytest.fixture
async def client(database: None, azure: FakeAzure) -> AsyncIterator[httpx.AsyncClient]:
    """The running application, including its worker."""
    from app.main import create_app

    app = create_app()
    async with (
        app.router.lifespan_context(app),
        httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app), base_url="http://localhost", timeout=60
        ) as http_client,
    ):
        http_client.app = app
        yield http_client


async def upload(client: httpx.AsyncClient, name: str, content: bytes, **form: str) -> dict[str, Any]:
    response = await client.post("/api/v1/documents", files={"file": (name, content)}, data=form)
    assert response.status_code == 202, response.text
    return response.json()


async def wait_until_done(client: httpx.AsyncClient, document_id: str, seconds: float = 45) -> dict[str, Any]:
    deadline = time.monotonic() + seconds
    while time.monotonic() < deadline:
        document = (await client.get(f"/api/v1/documents/{document_id}")).json()
        if document["status"] in ("completed", "partial", "failed"):
            return document
        await asyncio.sleep(0.1)
    raise AssertionError(f"not finished in time: {document}")
