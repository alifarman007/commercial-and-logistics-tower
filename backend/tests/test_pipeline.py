"""Documents with several pages: failures, restarts and limits."""

import asyncio
import io
import threading

import httpx
import pytest
from PIL import Image, ImageDraw
from reportlab.lib.pdfencrypt import StandardEncryption
from reportlab.pdfgen.canvas import Canvas

from app.core.errors import ExtractionError
from app.vision import reader
from app.worker import pipeline
from tests.conftest import upload, wait_until_done
from tests.fake_azure import error_response, fields_answer, page_answer, read_line


def scanned_pdf(pages: int) -> bytes:
    """A PDF of pictures. Page n is 600 + 40 n pixels wide, so the fake model can tell pages apart."""
    images = []
    for number in range(1, pages + 1):
        image = Image.new("RGB", (600 + 40 * number, 900), "white")
        ImageDraw.Draw(image).text((80, 100), f"PAGE NUMBER {number}", fill="black", font_size=40)
        images.append(image)
    buffer = io.BytesIO()
    images[0].save(buffer, "PDF", save_all=True, append_images=images[1:], resolution=100)
    return buffer.getvalue()


def page_number(asked) -> int:
    width, height = asked.image.size
    return round((width / height * 900 - 600) / 40)


def answer_for(asked, number: int):
    """What a perfect reader returns for a page of scanned_pdf."""
    if asked.kind != "read":
        return page_answer()
    _, height = asked.image.size
    scale = height / 900
    return page_answer(
        lines=[read_line(1, [v * scale for v in (80, 105, 420, 140)], f"PAGE NUMBER {number}")]
    )


async def page_texts(client, document) -> list[str]:
    pages = [
        (await client.get(f"/api/v1/documents/{document['id']}/pages/{p['page_number']}")).json()
        for p in document["pages"]
        if p["has_layout"]
    ]
    return [page["layout"]["text"] for page in pages]


async def test_one_unreadable_page_does_not_spoil_the_document(client, azure):
    def answer(asked):
        number = page_number(asked)
        return error_response(400, "content_filter") if number == 3 else answer_for(asked, number)

    azure.answer = answer
    document = await wait_until_done(client, (await upload(client, "scan.pdf", scanned_pdf(4)))["id"])
    assert document["status"] == "partial"
    assert [p["status"] for p in document["pages"]] == ["completed", "completed", "failed", "completed"]
    assert document["pages"][2]["error"]["code"] == document["error"]["code"] == "content_filtered"
    assert document["pages_done"] == 4
    assert await page_texts(client, document) == ["PAGE NUMBER 1", "PAGE NUMBER 2", "PAGE NUMBER 4"]


async def test_programming_error_costs_one_page_only(client, azure, monkeypatch):
    build_page = reader.build_page

    def broken(scan, base, unit, folder):
        if base.page_number == 2:
            raise RuntimeError("simulated bug")
        return build_page(scan, base, unit, folder)

    monkeypatch.setattr(reader, "build_page", broken)
    azure.answer = lambda asked: answer_for(asked, page_number(asked))
    document = await wait_until_done(client, (await upload(client, "scan.pdf", scanned_pdf(3)))["id"])
    assert document["status"] == "partial"
    assert [p["status"] for p in document["pages"]] == ["completed", "failed", "completed"]
    assert document["pages"][1]["error"]["code"] == "internal_error"


async def test_unusable_answer_costs_one_page_only(client, azure):
    def answer(asked):
        number = page_number(asked)
        return {"rotation": None} if number == 1 else answer_for(asked, number)

    azure.answer = answer
    document = await wait_until_done(client, (await upload(client, "scan.pdf", scanned_pdf(2)))["id"])
    assert [p["status"] for p in document["pages"]] == ["failed", "completed"]
    assert document["error"]["code"] == "bad_answer"


async def test_file_without_any_page_fails_with_a_reason(client, monkeypatch):
    async def no_pages(*args, **options):
        for page in ():
            yield page

    monkeypatch.setattr(pipeline, "extract_pages", no_pages)
    document = await wait_until_done(client, (await upload(client, "scan.pdf", scanned_pdf(1)))["id"])
    assert document["status"] == "failed"
    assert document["error"]["code"] == "empty_document"


async def test_one_page_is_read_again_without_the_others(client, azure):
    reads: list[int] = []
    broken = {2, 3}

    def answer(asked):
        number = page_number(asked)
        if asked.kind == "read":
            reads.append(number)
            if number in broken:
                return error_response(400, "bad_request", "Not today.")
        return answer_for(asked, number)

    azure.answer = answer
    document = await wait_until_done(client, (await upload(client, "scan.pdf", scanned_pdf(3)))["id"])
    assert document["status"] == "partial"
    assert [page["status"] for page in document["pages"]] == ["completed", "failed", "failed"]
    address = f"/api/v1/documents/{document['id']}/reprocess"

    missing = await client.post(address, params={"page": 9})
    assert missing.status_code == 404
    assert missing.json()["error"]["code"] == "page_not_found"

    reads.clear()
    broken.clear()
    response = await client.post(address, params={"page": 2})
    assert response.status_code == 202
    assert [page["status"] for page in response.json()["pages"]] == ["completed", "pending", "pending"]
    assert response.json()["page_count"] == 3
    again = await wait_until_done(client, document["id"])
    assert again["status"] == "completed"
    assert again["error"] is None
    assert sorted(reads) == [2, 3]  # the page that was asked for, and the other one that had failed
    assert again["pages"][0] == document["pages"][0]
    assert await page_texts(client, again) == [f"PAGE NUMBER {n}" for n in (1, 2, 3)]

    reads.clear()
    await client.post(address, params={"page": 1})
    again = await wait_until_done(client, document["id"])
    assert again["status"] == "completed"
    assert reads == [1]
    assert await page_texts(client, again) == [f"PAGE NUMBER {n}" for n in (1, 2, 3)]


async def test_only_page_is_read_again_from_the_beginning(client, azure):
    document = await wait_until_done(client, (await upload(client, "scan.pdf", scanned_pdf(1)))["id"])
    response = await client.post(f"/api/v1/documents/{document['id']}/reprocess", params={"page": 1})
    assert response.json()["pages"] == []
    again = await wait_until_done(client, document["id"])
    assert again["status"] == "completed"
    assert (await client.get(again["pages"][0]["image_url"])).status_code == 200


async def test_restart_continues_and_does_not_pay_twice(database, azure):
    from app.main import create_app

    reads: list[int] = []
    block = threading.Event()

    def answer(asked):
        number = page_number(asked)
        if asked.kind == "read":
            reads.append(number)
            if number == 3 and not block.is_set():
                block.wait(20)
                return error_response(500, "too_late")
        return answer_for(asked, number)

    azure.answer = answer
    transport = httpx.ASGITransport
    app = create_app()
    async with (
        app.router.lifespan_context(app),
        httpx.AsyncClient(transport=transport(app=app), base_url="http://localhost") as client,
    ):
        document_id = (await upload(client, "scan.pdf", scanned_pdf(3)))["id"]
        for _ in range(300):
            state = (await client.get(f"/api/v1/documents/{document_id}")).json()
            if state["pages_done"] == 2 and 3 in reads:
                break
            await asyncio.sleep(0.1)
        assert state["pages_done"] == 2
        assert state["status"] == "processing"
    block.set()  # the service was stopped in the middle of page 3

    app = create_app()
    async with (
        app.router.lifespan_context(app),
        httpx.AsyncClient(transport=transport(app=app), base_url="http://localhost") as client,
    ):
        document = await wait_until_done(client, document_id)
        assert document["status"] == "completed"
        assert await page_texts(client, document) == [f"PAGE NUMBER {n}" for n in (1, 2, 3)]
    assert sorted(reads) == [1, 2, 3, 3]


async def test_pages_are_read_in_parallel_but_within_the_limit(client, azure):
    running = peak = 0
    lock = threading.Lock()

    def answer(asked):
        nonlocal running, peak
        with lock:
            running += 1
            peak = max(peak, running)
        try:
            threading.Event().wait(0.15)
            return answer_for(asked, page_number(asked))
        finally:
            with lock:
                running -= 1

    azure.answer = answer
    document = await wait_until_done(client, (await upload(client, "scan.pdf", scanned_pdf(9)))["id"])
    assert document["status"] == "completed"
    assert await page_texts(client, document) == [f"PAGE NUMBER {n}" for n in range(1, 10)]
    assert 2 <= peak <= 4


async def test_text_layer_that_differs_from_the_page_is_replaced(client, azure):
    """Old Bengali fonts, for example, store Latin gibberish behind perfectly readable letters."""
    buffer = io.BytesIO()
    canvas = Canvas(buffer, pagesize=(400, 300))
    canvas.drawString(50, 200, "Avgvi bvg")
    canvas.drawString(50, 180, "PvjvY bs")
    canvas.drawString(50, 160, "ZvwiL")
    canvas.save()

    def answer(asked):
        if asked.kind == "fields":
            return fields_answer(text_matches_picture=False)
        if asked.kind == "read":
            scale = asked.image.size[0] / 400
            boxes = [[v * scale for v in (50, 300 - y - 9, 100, 300 - y + 1)] for y in (200, 180, 160)]
            texts = ["আমার নাম", "চালান নং", "তারিখ"]
            return page_answer(
                language="bn",
                lines=[read_line(n, b, t) for n, (b, t) in enumerate(zip(boxes, texts, strict=True), 1)],
            )
        return page_answer()

    azure.answer = answer
    document = await wait_until_done(client, (await upload(client, "bangla.pdf", buffer.getvalue()))["id"])
    assert document["status"] == "completed"
    assert document["pages"][0]["source"] == "vision"
    page = (await client.get(f"/api/v1/documents/{document['id']}/pages/1")).json()
    assert page["layout"]["language"] == "bn"
    assert page["layout"]["text"].split("\n") == ["আমার নাম", "চালান নং", "তারিখ"]


async def test_wrong_doubt_does_not_replace_exact_text(client, azure):
    """The model says that the text of the file is wrong, and then reads the same, with one mistake."""
    texts = ["Commercial Invoice No 2026-01042", "Consignee: ACME Logistics Ltd, Dhaka 1212",
             "Container MSKU 908170-5, 1,200 cartons", "Goods remain our property until paid"]  # fmt: skip
    buffer = io.BytesIO()
    canvas = Canvas(buffer, pagesize=(400, 300))
    for row, text in enumerate(texts):
        canvas.drawString(50, 200 - 20 * row, text)
    canvas.save()

    def answer(asked):
        if asked.kind == "fields":
            number = next(row.split("\t")[0] for row in asked.task.splitlines() if "Container" in row)
            field = {"key": "container_number", "label_ids": [], "value_ids": [int(number)]}
            return fields_answer(text_matches_picture=False, fields=[field])
        if asked.kind == "read":
            scale = asked.image.size[0] / 400
            boxes = [[v * scale for v in (50, 91 + 20 * row, 280, 101 + 20 * row)] for row in range(4)]
            read = [text.replace("property", "properly") for text in texts]
            return page_answer(
                lines=[read_line(n, b, t) for n, (b, t) in enumerate(zip(boxes, read, strict=True), 1)]
            )
        return page_answer()

    azure.answer = answer
    document = await wait_until_done(client, (await upload(client, "a.pdf", buffer.getvalue()))["id"])
    assert document["status"] == "completed"
    assert document["pages"][0]["source"] == "native"
    page = (await client.get(f"/api/v1/documents/{document['id']}/pages/1")).json()
    assert page["layout"]["text"].split("\n") == texts
    assert [field["value"] for field in page["layout"]["fields"]] == [texts[2]]
    assert document["usage"]["output_tokens"] == 200 * len(azure.asked)


async def test_no_page_stays_pending_when_the_second_look_fails(client, azure, monkeypatch):
    extract_pages = pipeline.extract_pages

    async def failing_second_time(context, filename, *, timeout_seconds):
        if context.mode == "vision":
            raise ExtractionError("damaged_file", "simulated")
        async for page in extract_pages(context, filename, timeout_seconds=timeout_seconds):
            yield page

    monkeypatch.setattr(pipeline, "extract_pages", failing_second_time)
    buffer = io.BytesIO()
    canvas = Canvas(buffer, pagesize=(400, 300))
    canvas.drawString(50, 200, "Avgvi bvg")
    canvas.drawString(50, 180, "PvjvY bs")
    canvas.save()
    azure.answer = lambda _: fields_answer(text_matches_picture=False)
    document = await wait_until_done(client, (await upload(client, "bangla.pdf", buffer.getvalue()))["id"])
    assert document["status"] == "failed"
    assert document["pages"][0]["status"] == "failed"
    assert document["pages"][0]["error"]["code"] == "damaged_file"


@pytest.mark.parametrize("mode", ["auto", "vision"])
async def test_mode_decides_who_reads_a_digital_page(client, azure, mode):
    buffer = io.BytesIO()
    canvas = Canvas(buffer, pagesize=(400, 300))
    canvas.drawString(50, 200, "Digital text")
    canvas.save()
    document = await wait_until_done(
        client, (await upload(client, "a.pdf", buffer.getvalue(), ocr_mode=mode))["id"]
    )
    assert document["status"] == "completed"
    assert document["pages"][0]["source"] == {"auto": "native", "vision": "vision"}[mode]
    assert ("read" in {a.kind for a in azure.asked}) == (mode == "vision")


async def test_protected_pdf_explains_itself(client):
    buffer = io.BytesIO()
    canvas = Canvas(buffer, encrypt=StandardEncryption("open-sesame", ownerPassword="x"))
    canvas.drawString(50, 200, "secret")
    canvas.save()
    document = await wait_until_done(client, (await upload(client, "locked.pdf", buffer.getvalue()))["id"])
    assert document["status"] == "failed"
    assert document["error"]["code"] == "password_protected"
    assert document["pages"] == []
