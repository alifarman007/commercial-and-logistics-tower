"""The HTTP API with the real database and the real worker."""

import asyncio
import io
import uuid

import pytest
from PIL import Image, ImageDraw
from pydantic import SecretStr

from app.core.config import get_settings
from app.services import documents
from tests.conftest import upload, wait_until_done
from tests.fake_azure import error_response, fields_answer, page_answer, read_line

NOTE = "DELIVERY NOTE\n\nInvoice No: INV-1042\nTotal: 1,250.00 USD\nবাংলা চালান ১২৩\n".encode()


async def test_upload_read_and_copy(client, azure):
    azure.answer = lambda _: fields_answer(
        document_type="delivery_note",
        fields=[{"key": "Invoice No.", "label_ids": [], "value_ids": [2, 99]}],
    )
    created = await upload(client, "note বাংলা.txt", NOTE)
    assert created["status"] == "queued"
    assert created["filename"] == "note বাংলা.txt"

    document = await wait_until_done(client, created["id"])
    assert document["status"] == "completed"
    assert document["page_count"] == document["pages_done"] == 1
    assert document["usage"] == {"input_tokens": 1000, "cached_input_tokens": 400, "output_tokens": 200}
    assert document["pages"][0]["has_layout"] is True

    page = (await client.get(f"/api/v1/documents/{created['id']}/pages/1")).json()
    layout = page["layout"]
    texts = [e["text"] for e in layout["elements"] if e["type"] == "text"]
    assert texts == ["DELIVERY NOTE", "Invoice No: INV-1042", "Total: 1,250.00 USD", "বাংলা চালান ১২৩"]
    assert layout["document_type"] == "delivery_note"
    assert layout["fields"][0]["key"] == "invoice_no"
    assert (layout["fields"][0]["label"], layout["fields"][0]["value"]) == ("Invoice No:", "INV-1042")

    text = await client.get(f"/api/v1/documents/{created['id']}/text")
    assert "বাংলা চালান ১২৩" in text.text
    html = await client.get(f"/api/v1/documents/{created['id']}/html")
    assert "Invoice No: INV-1042</text>" in html.text
    assert "script-src" not in html.headers["content-security-policy"]
    assert "default-src 'none'" in html.headers["content-security-policy"]

    original = await client.get(f"/api/v1/documents/{created['id']}/file")
    assert original.content == NOTE
    assert original.headers["content-disposition"].startswith("attachment")


async def test_list_search_and_delete(client, storage_dir):
    ids = [(await upload(client, name, NOTE))["id"] for name in ("a_1.txt", "b%2.txt", "a_3.txt")]
    for document_id in ids:
        await wait_until_done(client, document_id)

    listing = (await client.get("/api/v1/documents", params={"limit": 2})).json()
    assert listing["total"] == 3
    assert [d["filename"] for d in listing["items"]] == ["a_3.txt", "b%2.txt"]
    assert listing["items"][0]["pages_done"] == 1
    for search, count in (("A_", 2), ("%", 1), ("_", 2), ("nothing", 0)):  # no wildcards
        found = (await client.get("/api/v1/documents", params={"search": search})).json()
        assert found["total"] == count, search
    assert (await client.get("/api/v1/documents", params={"status": "failed"})).json()["total"] == 0

    folder = storage_dir / "documents" / ids[0]
    assert folder.exists()
    assert (await client.delete(f"/api/v1/documents/{ids[0]}")).status_code == 204
    assert not folder.exists()
    assert (await client.get(f"/api/v1/documents/{ids[0]}")).status_code == 404
    assert (await client.delete(f"/api/v1/documents/{ids[0]}")).status_code == 404


@pytest.mark.parametrize(
    ("name", "content", "status", "code"),
    [
        ("virus.exe", b"MZ\x90\x00" + bytes(200), 415, "unsupported_file_type"),
        ("empty.pdf", b"", 422, "empty_file"),
        ("huge.txt", b"x" * (5 * 1024 * 1024 + 1), 413, "file_too_large"),
        ("much-bigger.txt", b"x" * (6 * 1024 * 1024), 413, "file_too_large"),
    ],
)
async def test_bad_uploads_are_refused_and_leave_nothing_behind(
    client, storage_dir, name, content, status, code
):
    before = {p.name for p in (storage_dir / "documents").glob("*")}
    response = await client.post("/api/v1/documents", files={"file": (name, content)})
    assert response.status_code == status
    assert response.json()["error"]["code"] == code
    assert {p.name for p in (storage_dir / "documents").glob("*")} == before
    assert not list((storage_dir / "incoming").glob("*"))
    assert (await client.get("/api/v1/documents")).json()["total"] == 0


async def test_upload_without_declared_length_is_limited_too(client):
    async def body():
        yield b'--b\r\nContent-Disposition: form-data; name="file"; filename="x.txt"\r\n\r\n'
        for _ in range(12):
            yield b"x" * 1024 * 1024

    headers = {"content-type": "multipart/form-data; boundary=b"}
    response = await client.post("/api/v1/documents", content=body(), headers=headers)
    assert response.status_code == 413
    assert response.json()["error"]["code"] == "file_too_large"


async def test_errors_share_one_shape(client):
    missing = uuid.uuid4()
    cases = [
        (await client.get(f"/api/v1/documents/{missing}"), 404, "document_not_found"),
        (await client.get(f"/api/v1/documents/{missing}/pages/1"), 404, "document_not_found"),
        (await client.get(f"/api/v1/documents/{missing}/assets/{missing}"), 404, "asset_not_found"),
        (await client.get("/api/v1/documents/not-an-id"), 422, "invalid_request"),
        (await client.get(f"/api/v1/documents/{missing}/pages/99999999999"), 422, "invalid_request"),
        (await client.get(f"/api/v1/documents/{missing}/text?page=99999999999"), 422, "invalid_request"),
        (await client.get("/api/v1/documents?offset=99999999999"), 422, "invalid_request"),
        (await client.post("/api/v1/documents"), 422, "invalid_request"),
        (await client.get("/nowhere"), 404, "http_error"),
    ]
    for response, status, code in cases:
        assert response.status_code == status
        assert response.json()["error"]["code"] == code
        assert response.json()["error"]["message"]


async def test_page_that_does_not_exist(client):
    document = await wait_until_done(client, (await upload(client, "a.txt", NOTE))["id"])
    for path in ("pages/2", "html?page=2", "text?page=2"):
        response = await client.get(f"/api/v1/documents/{document['id']}/{path}")
        assert response.json()["error"]["code"] == "page_not_found", path
    response = await client.get(f"/api/v1/documents/{document['id']}/pages/1/image")
    assert response.json()["error"]["code"] == "no_page_image"


async def test_exports_show_pages_that_could_not_be_read(client, azure):
    images = [Image.new("RGB", (600, 900), "white") for _ in range(2)]
    for image in images:
        ImageDraw.Draw(image).text((80, 100), "PAGE", fill="black", font_size=40)
    buffer = io.BytesIO()
    images[0].save(buffer, "PDF", save_all=True, append_images=images[1:], resolution=100)
    refused = []

    def answer(asked):
        if asked.kind == "read" and not refused:
            refused.append(asked)
            return error_response(400, "content_filter")
        return page_answer(lines=[read_line(1, (80, 105, 200, 140), "PAGE")] if asked.kind == "read" else [])

    azure.answer = answer
    document = await wait_until_done(client, (await upload(client, "a.pdf", buffer.getvalue()))["id"])
    assert document["status"] == "partial"
    good, bad = sorted(
        (p["page_number"] for p in document["pages"]), key=lambda n: document["pages"][n - 1]["status"]
    )
    base = f"/api/v1/documents/{document['id']}"

    texts = (await client.get(f"{base}/text")).text.split("\n\f\n")
    assert texts[good - 1] == "PAGE"
    assert texts[bad - 1].startswith(f"[Page {bad} could not be read: ")
    html = (await client.get(f"{base}/html")).text
    assert html.count("<section") == 2
    assert f"Page {bad} could not be read: " in html
    for kind in ("text", "html"):
        assert (await client.get(f"{base}/{kind}?page={good}")).status_code == 200
        single = await client.get(f"{base}/{kind}?page={bad}")
        assert (single.status_code, single.json()["error"]["code"]) == (409, "content_filtered")


async def test_export_of_a_document_without_pages(client):
    broken = await wait_until_done(client, (await upload(client, "a.pdf", b"%PDF-1.7\nnothing"))["id"])
    assert broken["status"] == "failed"
    for kind in ("text", "html"):
        response = await client.get(f"/api/v1/documents/{broken['id']}/{kind}")
        assert (response.status_code, response.json()["error"]) == (409, broken["error"])


async def test_digital_file_survives_an_ai_outage(client, azure):
    """The text of a digital file is exact without the AI, so a failing AI must not cost it."""
    azure.answer = lambda _: error_response(401, "401", "Access denied")
    document = await wait_until_done(client, (await upload(client, "a.txt", NOTE))["id"])
    assert document["status"] == "completed"
    layout = (await client.get(f"/api/v1/documents/{document['id']}/pages/1")).json()["layout"]
    assert layout["fields"] == []
    assert "AZURE_FOUNDRY_API_KEY" in layout["warnings"][0]


async def test_reprocess(client, azure):
    document = await wait_until_done(client, (await upload(client, "a.txt", NOTE))["id"])
    azure.answer = lambda _: fields_answer(document_type="second_run")
    response = await client.post(f"/api/v1/documents/{document['id']}/reprocess")
    assert response.status_code == 202
    assert response.json()["pages"] == []
    again = await wait_until_done(client, document["id"])
    assert again["status"] == "completed"
    layout = (await client.get(f"/api/v1/documents/{document['id']}/pages/1")).json()["layout"]
    assert layout["document_type"] == "second_run"


async def test_document_can_be_deleted_while_it_is_read(client, azure, storage_dir):
    release = asyncio.Event()
    started = asyncio.Event()
    loop = asyncio.get_running_loop()

    def slow(_asked):
        loop.call_soon_threadsafe(started.set)
        asyncio.run_coroutine_threadsafe(release.wait(), loop).result(20)
        return fields_answer()

    azure.answer = slow
    created = await upload(client, "a.txt", NOTE)
    await asyncio.wait_for(started.wait(), 20)
    busy = await client.post(f"/api/v1/documents/{created['id']}/reprocess")
    assert busy.status_code == 409
    assert (await client.delete(f"/api/v1/documents/{created['id']}")).status_code == 204
    release.set()

    azure.answer = azure.default
    other = await wait_until_done(client, (await upload(client, "b.txt", NOTE))["id"])
    assert other["status"] == "completed"  # the worker is fine
    for _ in range(100):
        if not (storage_dir / "documents" / created["id"]).exists():
            break
        await asyncio.sleep(0.1)
    assert not (storage_dir / "documents" / created["id"]).exists()
    assert (await client.get("/api/v1/documents")).json()["total"] == 1


async def test_health_and_rules(client):
    health = (await client.get("/api/v1/health")).json()
    assert health == {
        "status": "ok",
        "database": True,
        "worker": "running",
        "azure_configured": True,
        "model": "gpt-6.3-astra",
    }
    rules = (await client.get("/api/v1/upload-rules")).json()
    assert {".pdf", ".xlsx", ".png", ".docx"} <= {t["extension"] for t in rules["file_types"]}


async def test_browser_apps_on_allowed_origins_can_call_the_api(client):
    headers = {"Origin": "http://localhost:3000", "Access-Control-Request-Method": "POST"}
    allowed = await client.options("/api/v1/documents", headers=headers)
    assert allowed.headers["access-control-allow-origin"] == "http://localhost:3000"
    refused = await client.options("/api/v1/documents", headers=headers | {"Origin": "http://evil.example"})
    assert "access-control-allow-origin" not in refused.headers
    error = await client.get(f"/api/v1/documents/{uuid.uuid4()}", headers={"Origin": "http://localhost:3000"})
    assert error.headers["access-control-allow-origin"] == "http://localhost:3000"


@pytest.mark.parametrize(
    ("problem", "status", "code"),
    [
        (RuntimeError("password=secret"), 500, "internal_error"),
        (ConnectionRefusedError("10.0.0.7"), 503, "database_unavailable"),
    ],
)
async def test_unexpected_errors_reach_the_browser(client, monkeypatch, problem, status, code):
    async def broken(*_, **__):
        raise problem

    monkeypatch.setattr(documents, "get_document", broken)
    response = await client.get(
        f"/api/v1/documents/{uuid.uuid4()}", headers={"Origin": "http://localhost:3000"}
    )
    assert (response.status_code, response.json()["error"]["code"]) == (status, code)
    assert response.headers["access-control-allow-origin"] == "http://localhost:3000"
    assert str(problem) not in response.text


async def test_without_a_key_only_this_computer_is_served(client, monkeypatch):
    evil = {"Origin": "http://evil.example"}
    for headers in ({"Host": "evil.example"}, {"Host": "192.168.0.7:8000"}, {"Host": ""}):
        refused = await client.get("/api/v1/documents", headers=headers)
        assert (refused.status_code, refused.json()["error"]["code"]) == (403, "unknown_host"), headers
    for headers in ({"Host": "127.0.0.1:8000"}, {"Host": "[::1]:8000"}, {"Host": "LOCALHOST"}):
        assert (await client.get("/api/v1/documents", headers=headers)).status_code == 200, headers

    stranger = await client.post("/api/v1/documents", files={"file": ("a.txt", NOTE)}, headers=evil)
    assert (stranger.status_code, stranger.json()["error"]["code"]) == (403, "unknown_origin")
    assert (await client.delete(f"/api/v1/documents/{uuid.uuid4()}", headers=evil)).status_code == 403
    for origin in ("http://localhost:3000", "http://localhost"):  # an allowed page, and our own /docs
        response = await client.delete(f"/api/v1/documents/{uuid.uuid4()}", headers={"Origin": origin})
        assert response.status_code == 404

    monkeypatch.setattr(get_settings(), "allowed_hosts", ["ocr.office.lan"])
    assert (await client.get("/api/v1/documents", headers={"Host": "ocr.office.lan"})).status_code == 200


async def test_api_key(client, monkeypatch):
    monkeypatch.setattr(get_settings(), "api_key", SecretStr("secret"))
    assert (await client.get("/api/v1/documents")).status_code == 401
    for wrong in ("nope", "sécret"):  # a non-ASCII header must be refused, not crash
        response = await client.get("/api/v1/documents", headers=[(b"X-API-Key", wrong.encode())])
        assert response.json()["error"]["code"] == "invalid_api_key"
    key = {"X-API-Key": "secret"}
    for headers in (key, key | {"Host": "192.168.0.7"}, key | {"Origin": "http://evil.example"}):
        assert (await client.get("/api/v1/documents", headers=headers)).status_code == 200
    assert (await client.get("/api/v1/health")).status_code == 200  # monitoring needs no key
