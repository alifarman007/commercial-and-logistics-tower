"""Digital pages the AI adds something to: scanned inserts, photos with text, fields, tables without lines."""

import io

import pytest
from PIL import Image, ImageDraw
from reportlab.lib.utils import ImageReader
from reportlab.pdfgen.canvas import Canvas

from tests.conftest import upload, wait_until_done
from tests.fake_azure import error_response, fields_answer, page_answer, read_line

INSERT = ["DELIVERY NOTE 5512", "Driver: K. Rahman", "Truck: CTG-11-4471", "Pallets: 14"]
SCALE = 200 / 72  # the insert is a 200 dpi scan


def pdf_with_picture(picture: Image.Image, box: tuple[float, float, float, float]) -> bytes:
    """One page of digital text around a picture; ``box`` is x, y from the top, width, height in points."""
    buffer = io.BytesIO()
    canvas = Canvas(buffer, pagesize=(595, 842))
    canvas.setFont("Helvetica", 11)
    canvas.drawString(50, 842 - 60, "Attachment to invoice INV-7")
    x, top, width, height = box
    canvas.drawImage(ImageReader(picture), x, 842 - top - height, width, height)
    canvas.drawString(50, 842 - 780, "Checked by the warehouse")
    canvas.save()
    return buffer.getvalue()


def scanned_insert() -> Image.Image:
    image = Image.new("RGB", (round(400 * SCALE), round(200 * SCALE)), "#f4f1e8")
    draw = ImageDraw.Draw(image)
    for number, text in enumerate(INSERT):
        draw.text((60, 60 + 110 * number), text, fill="#101010", font_size=42)
    return image


def read_insert(asked):
    """The fake model finds the lines where they were drawn."""
    if asked.kind == "fields":
        return fields_answer()
    if asked.kind != "read":
        return page_answer()
    k = asked.image.size[0] / (400 * SCALE)
    return page_answer(
        lines=[
            read_line(n + 1, [v * k for v in (55, 65 + 110 * n, 60 + 24 * len(t), 105 + 110 * n)], t)
            for n, t in enumerate(INSERT)
        ]
    )


async def first_page(client, name: str, content: bytes) -> tuple[dict, dict]:
    document = await wait_until_done(client, (await upload(client, name, content))["id"])
    assert document["status"] == "completed", document["error"]
    return document, (await client.get(f"/api/v1/documents/{document['id']}/pages/1")).json()


async def test_scanned_insert_becomes_text_in_its_place(client, azure):
    azure.answer = read_insert
    _, page = await first_page(client, "a.pdf", pdf_with_picture(scanned_insert(), (100, 300, 400, 200)))
    layout = page["layout"]
    assert layout["source"] == "native"
    texts = {e["text"]: e for e in layout["elements"] if e["type"] == "text"}
    assert set(texts) == {"Attachment to invoice INV-7", *INSERT, "Checked by the warehouse"}
    assert not any(e["type"] == "image" for e in layout["elements"])

    assert texts["Attachment to invoice INV-7"]["confidence"] is None
    for number, text in enumerate(INSERT):
        element = texts[text]
        assert element["confidence"] > 0.9
        assert element["region"] == "body"
        assert element["bbox"]["x"] == pytest.approx(100 + 60 / SCALE, abs=2)
        middle = element["bbox"]["y"] + element["bbox"]["height"] / 2
        assert middle == pytest.approx(300 + (60 + 110 * number + 26) / SCALE, abs=4)
    paper = next(e for e in layout["elements"] if e["type"] == "rect")
    assert (paper["bbox"]["x"], paper["bbox"]["y"]) == pytest.approx((100, 300), abs=0.3)
    assert "Truck: CTG-11-4471" in layout["text"]


async def test_photo_stays_a_picture_and_gets_its_words(client, azure):
    photo = Image.effect_noise((900, 500), 90).convert("RGB")
    ImageDraw.Draw(photo).rectangle((200, 180, 700, 300), fill="white")
    ImageDraw.Draw(photo).text((230, 200), "MSKU 908170-5", fill="black", font_size=60)

    def answer(asked):
        if asked.kind == "fields":
            # The words of the picture are listed too. A line that the AI misses in its list makes it
            # doubt the whole page, which is then read like a scan.
            number = next(int(row.split("\t")[0]) for row in asked.task.splitlines() if "MSKU" in row)
            return fields_answer(fields=[{"key": "container", "label_ids": [], "value_ids": [number]}])
        if asked.kind == "missed":
            return page_answer()
        width, height = asked.image.size
        whole = {"box": [0, 0, width, height], "kind": "photo", "text": "MSKU 908170-5"}
        return page_answer(pictures=[whole | {"description": "A container"}])

    azure.answer = answer
    _, page = await first_page(client, "a.pdf", pdf_with_picture(photo, (100, 300, 400, 222)))
    picture = next(e for e in page["layout"]["elements"] if e["type"] == "image")
    assert (picture["kind"], picture["text"], picture["description"]) == (
        "photo",
        "MSKU 908170-5",
        "A container",
    )
    assert (await client.get(picture["url"])).status_code == 200
    field = page["layout"]["fields"][0]
    assert (field["value"], field["value_element_ids"]) == ("MSKU 908170-5", [picture["id"]])


def table_pdf(*, lines: bool) -> bytes:
    buffer = io.BytesIO()
    canvas = Canvas(buffer, pagesize=(595, 842))
    canvas.drawString(50, 780, "Packing list")
    rows = [("Carton", "Item", "Kg"), ("1-20", "T-shirts", "240.5"), ("21-32", "Scarves", "66.0")]
    for number, row in enumerate(rows):
        for x, text in zip((60, 200, 400), row, strict=True):
            canvas.drawString(x, 700 - 25 * number, text)
    if lines:
        for y in (717, 692, 667, 642):
            canvas.line(50, y, 500, y)
        for x in (50, 190, 390, 500):
            canvas.line(x, 717, x, 642)
    canvas.save()
    return buffer.getvalue()


CELLS = ["Carton", "Item", "Kg", "1-20", "T-shirts", "240.5", "21-32", "Scarves", "66.0"]


async def test_table_without_lines_is_found_by_the_ai(client, azure):
    def answer(asked):
        listed = [row.split("\t") for row in asked.task.splitlines() if row[:1].isdigit()]
        number = {text: n for n, _, text in listed}
        rows = ["|".join(number[text] for text in CELLS[i : i + 3]) for i in (0, 3, 6)]
        field = {"key": "title", "label_ids": [], "value_ids": [int(number["Packing list"])]}
        return fields_answer(tables=[{"rows": rows}], fields=[field])

    azure.answer = answer
    _, page = await first_page(client, "a.pdf", table_pdf(lines=False))
    assert "Find the fields and the tables." in azure.asked[0].task
    table = page["layout"]["tables"][0]
    assert (table["row_count"], table["column_count"]) == (3, 3)
    assert [cell["text"] for cell in table["cells"]] == CELLS
    assert page["layout"]["fields"][0]["value"] == "Packing list"


async def test_table_with_lines_is_not_asked_for(client, azure):
    _, page = await first_page(client, "a.pdf", table_pdf(lines=True))
    assert "Leave tables empty." in azure.asked[0].task
    assert [cell["text"] for cell in page["layout"]["tables"][0]["cells"]] == CELLS


async def test_digital_page_is_complete_when_the_ai_fails(client, azure):
    azure.answer = lambda _: error_response(401, "401")
    content = pdf_with_picture(scanned_insert(), (100, 300, 400, 200))
    _, page = await first_page(client, "a.pdf", content)
    assert [e["type"] for e in page["layout"]["elements"]].count("image") == 1
    assert "Attachment to invoice INV-7" in page["layout"]["text"]
    assert "AZURE_FOUNDRY_API_KEY" in page["layout"]["warnings"][0]
