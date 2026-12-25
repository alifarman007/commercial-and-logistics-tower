"""The OCR agent end to end on a scan whose true content is known.

A page is drawn, scanned (turned, blurred, noisy) and uploaded as a picture. The fake model answers
like a good but imperfect reader: boxes are off, one line is forgotten, one character is wrong.
The result must still be exact, because the agent measures positions and checks its own work.
"""

import io
import random
import threading

import cv2
import numpy as np
import pypdfium2 as pdfium
import pytest
from PIL import Image
from reportlab.lib.colors import HexColor
from reportlab.pdfgen.canvas import Canvas

from tests.conftest import upload, wait_until_done
from tests.fake_azure import error_response, fields_answer, page_answer, read_line

WIDTH, HEIGHT, DPI = 595, 842, 200
BAND, RED = "#1f4e79", "#c00000"

# x, baseline from the top, text, font, size, colour
LINES = [
    (40, 52, "COMMERCIAL INVOICE", "Helvetica-Bold", 18, "#ffffff"),
    (400, 52, "ACME LOGISTICS LTD", "Helvetica-Bold", 11, "#ffffff"),
    (40, 100, "Invoice No:", "Helvetica-Bold", 10, "#000000"),
    (105, 100, "INV-2026-01042", "Helvetica", 10, "#000000"),
    (330, 100, "Date:", "Helvetica-Bold", 10, "#000000"),
    (380, 100, "25/12/2026", "Helvetica", 10, "#000000"),
    (40, 118, "Container:", "Helvetica-Bold", 10, "#000000"),
    (105, 118, "MSKU 908170-5", "Helvetica", 10, "#000000"),
    (330, 118, "Status:", "Helvetica-Bold", 10, "#000000"),
    (380, 118, "UNPAID", "Helvetica-Bold", 10, RED),
    *(
        (x, 170 + 20 * row, text, "Helvetica-Bold" if row == 0 else "Helvetica", 9, "#000000")
        for row, cells in enumerate(
            [
                ("Item", "Description", "Qty", "Amount"),
                ("1", "Cotton T-shirts, white", "1,200", "3,540.00"),
                ("2", "Denim trousers", "450", "4,117.50"),
                ("3", "Knitted sweaters", "300", "2,985.00"),
                ("4", "Leather belts", "80", "396.80"),
            ]
        )
        for x, text in zip((48, 95, 350, 450), cells, strict=True)
    ),
    (350, 290, "Total USD", "Helvetica-Bold", 11, "#000000"),
    (450, 290, "11,039.30", "Helvetica-Bold", 11, "#000000"),
    (40, 800, "Goods remain our property until paid in full.", "Helvetica", 7, "#000000"),
    (520, 800, "Page 1 of 1", "Helvetica", 7, "#000000"),
]
PROPORTIONS = {"3": 0.7, "300": 2.2, "2,985.00": 4.4, "Knitted sweaters": 9.8}
"""The words of the forgotten row, and how wide they are for their height."""
TRUE_NUMBER, MISREAD = "MSKU 908170-5", "MSKU 908110-5"


def draw() -> bytes:
    buffer = io.BytesIO()
    canvas = Canvas(buffer, pagesize=(WIDTH, HEIGHT))
    canvas.setFillColor(HexColor(BAND))
    canvas.rect(0, HEIGHT - 70, WIDTH, 45, stroke=0, fill=1)
    canvas.setLineWidth(1)
    for row in range(6):
        canvas.line(40, HEIGHT - 156 - 20 * row, 555, HEIGHT - 156 - 20 * row)
    for x in (40, 85, 340, 440, 555):
        canvas.line(x, HEIGHT - 156, x, HEIGHT - 256)
    for x, y, text, font, size, color in LINES:
        canvas.setFont(font, size)
        canvas.setFillColor(HexColor(color))
        canvas.drawString(x, HEIGHT - y, text)
    canvas.save()
    return buffer.getvalue()


def scan(pdf: bytes, *, skew: float = 0, turn: int = 0) -> bytes:
    """Render the page and make it look scanned."""
    page = pdfium.PdfDocument(pdf)[0]
    rgb = np.asarray(page.render(scale=DPI / 72).to_pil().convert("RGB")).copy()
    height, width = rgb.shape[:2]
    matrix = cv2.getRotationMatrix2D((width / 2, height / 2), skew, 1)
    rgb = cv2.warpAffine(rgb, matrix, (width, height), flags=cv2.INTER_CUBIC, borderValue=(255, 255, 255))
    noise = np.random.default_rng(1).normal(0, 6, rgb.shape)
    rgb = np.clip(cv2.GaussianBlur(rgb, (3, 3), 0) + noise, 0, 255).astype(np.uint8)
    buffer = io.BytesIO()
    Image.fromarray(np.rot90(rgb, turn // 90).copy()).save(buffer, "JPEG", quality=85, dpi=(DPI, DPI))
    return buffer.getvalue()


def true_boxes() -> list[tuple[float, float, float, float]]:
    """Ink boxes in points, measured from the drawing instructions."""
    from reportlab.pdfbase.pdfmetrics import stringWidth

    return [
        (x, y - 0.73 * size, x + stringWidth(text, font, size), y + 0.02 * size)
        for x, y, text, font, size, _ in LINES
    ]


class ImperfectModel:
    """Reads the known page with typical mistakes."""

    def __init__(self, *, jitter: float = 12, sideways: bool = False) -> None:
        self.random = random.Random(7)
        self.jitter = jitter
        self.sideways = sideways
        self.kinds: list[str] = []

    def __call__(self, asked):
        self.kinds.append(asked.kind)
        if asked.kind == "fields":
            return self._fields(asked.task)
        assert asked.image.size == asked.stated_size  # coordinates refer to the picture that was sent
        width, height = asked.image.size
        if asked.kind == "read":
            if self.sideways and width > height:
                return page_answer(rotation=90)
            return self._read(width / WIDTH, height / HEIGHT)
        if asked.kind == "missed":
            return self._strips(np.asarray(asked.image.convert("L")))
        number = next(n for n, *_, text in self._listing(asked.task) if text == MISREAD)
        return page_answer(lines=[read_line(number, (0, 0, 1, 1), TRUE_NUMBER)])

    def _fields(self, task):
        """Assign fields and the table from the listed lines alone, like the real model."""
        ids = {text: number for number, *_, text in self._listing(task)}
        table = [text for _, y, text, *_ in LINES if 170 <= y <= 250]
        return fields_answer(
            fields=[
                {"key": key, "label_ids": [ids[label]], "value_ids": [ids[value]]}
                for key, label, value in [
                    ("invoice_number", "Invoice No:", "INV-2026-01042"),
                    ("container_number", "Container:", TRUE_NUMBER),
                    ("status", "Status:", "UNPAID"),
                ]
            ],
            tables=[
                {"rows": ["|".join(str(ids.get(t, "")) for t in table[n : n + 4]) for n in range(0, 20, 4)]}
            ],
        )

    def _read(self, sx, sy):
        lines, ids = [], {}
        rows = {150 + 20 * n: n for n in range(1, 6)}
        for number, ((x, y, text, font, *_), box) in enumerate(zip(LINES, true_boxes(), strict=True), 1):
            row = rows.get(y)
            if row == 4:
                continue  # forgets a whole table row
            shift = [self.random.gauss(0, self.jitter) for _ in range(4)]
            place = [
                box[0] * sx + shift[0],
                box[1] * sy + shift[1],
                box[2] * sx + shift[2],
                box[3] * sy + shift[1],
            ]
            column = {48: 1, 95: 2, 350: 3, 450: 4}[x] if row else 0
            row = 4 if row == 5 else row  # and does not notice the gap
            ids[text] = number
            lines.append(
                read_line(
                    number, place, MISREAD if text == TRUE_NUMBER else text,
                    style="bold" if "Bold" in font else "regular", cell=f"1.{row}.{column}" if row else "",
                )
            )  # fmt: skip
        fields = [
            {
                "key": "invoice_number",
                "label_ids": [ids["Invoice No:"]],
                "value_ids": [ids["INV-2026-01042"]],
            },
            {"key": "container_number", "label_ids": [ids["Container:"]], "value_ids": [ids[TRUE_NUMBER]]},
        ]
        return page_answer(document_type="commercial_invoice", lines=lines, fields=fields)

    def _strips(self, grey):
        """Find the words of the forgotten row in the strips. Specks and line ends are no words."""
        ink = (grey < 120).astype(np.uint8)
        count, words = cv2.connectedComponents(cv2.dilate(ink, np.ones((5, 45), np.uint8)))
        lines = []
        for number in range(1, count):
            x, y, w, h = cv2.boundingRect(ink * (words == number))
            text, usual = min(PROPORTIONS.items(), key=lambda known: abs(np.log(w / h / known[1])))
            if h > 15 and 0.7 < w / h / usual < 1.4:
                lines.append(read_line(len(lines) + 1, (x, y, x + w, y + h), text))
        return page_answer(lines=lines)

    @staticmethod
    def _listing(task):
        """Rows of id and text, or of id, box and text."""
        for row in task.split("text\n", 1)[1].splitlines():
            number, *rest = row.split("\t")
            yield int(number), *rest


def overlap(a, b) -> float:
    width = min(a[2], b[2]) - max(a[0], b[0])
    height = min(a[3], b[3]) - max(a[1], b[1])
    shared = max(0, width) * max(0, height)
    return shared / ((a[2] - a[0]) * (a[3] - a[1]) + (b[2] - b[0]) * (b[3] - b[1]) - shared)


async def read(client, content: bytes, name: str = "scan.jpg"):
    document = await wait_until_done(client, (await upload(client, name, content))["id"])
    page = (await client.get(f"/api/v1/documents/{document['id']}/pages/1")).json()
    return document, page


@pytest.mark.parametrize("skew", [0, 1.3])
async def test_scan_is_read_exactly_and_placed_on_the_ink(client, azure, skew):
    azure.answer = model = ImperfectModel()
    document, page = await read(client, scan(draw(), skew=skew))
    assert document["status"] == "completed", document["error"]
    assert model.kinds == ["read", "missed", "check", "fields"]
    layout = page["layout"]
    assert layout["source"] == "vision"

    # Every word, including the forgotten row, and the misread character corrected.
    found = {e["text"]: e for e in layout["elements"] if e["type"] == "text"}
    assert sorted(found) == sorted({text for _, _, text, *_ in LINES})

    # Position: compare with where the text was drawn, after allowing for the straightened canvas.
    dx, dy = (layout["width"] - WIDTH) / 2, (layout["height"] - HEIGHT) / 2
    scores = []
    for (_, _, text, *_), (x0, y0, x1, y1) in zip(LINES, true_boxes(), strict=True):
        box = found[text]["bbox"]
        actual = (box["x"], box["y"], box["x"] + box["width"], box["y"] + box["height"])
        scores.append(overlap(actual, (x0 + dx, y0 + dy, x1 + dx, y1 + dy)))
    assert np.mean(scores) > 0.75, dict(zip([t for _, _, t, *_ in LINES], np.round(scores, 2), strict=True))
    assert min(scores) > 0.4

    # Lines, fills and colours of the source.
    lines = [e for e in layout["elements"] if e["type"] == "line"]
    horizontal = [e for e in lines if abs(e["y1"] - e["y2"]) < 2 and abs(e["x1"] - e["x2"]) > 480]
    vertical = [e for e in lines if abs(e["x1"] - e["x2"]) < 2 and abs(e["y1"] - e["y2"]) > 90]
    assert (len(horizontal), len(vertical)) == (6, 5)
    band = next(e for e in layout["elements"] if e["type"] == "rect")
    assert color_distance(band["fill"], BAND) < 30
    assert found["COMMERCIAL INVOICE"]["style"]["color"] > "#e0e0e0"
    assert color_distance(found["UNPAID"]["style"]["color"], RED) < 60
    assert found["INV-2026-01042"]["style"]["color"] == "#000000"
    assert found["Total USD"]["style"]["font_size"] == pytest.approx(11, rel=0.15)

    # Meaning: fields follow the correction, and the table can be copied.
    fields = {f["key"]: f["value"] for f in layout["fields"]}
    assert fields == {
        "invoice_number": "INV-2026-01042",
        "container_number": TRUE_NUMBER,
        "status": "UNPAID",
    }
    cells = {(c["row"], c["column"]): c["text"] for c in layout["tables"][0]["cells"]}
    table = [text for _, y, text, *_ in LINES if 170 <= y <= 250]
    assert [cells[(row, column)] for row in range(5) for column in range(4)] == table
    assert document["usage"]["output_tokens"] == 200 * len(model.kinds)


async def test_page_lying_on_its_side_is_turned(client, azure):
    azure.answer = model = ImperfectModel(sideways=True)
    document, page = await read(client, scan(draw(), turn=90))
    assert document["status"] == "completed"
    assert model.kinds[:2] == ["read", "read"]
    assert page["layout"]["height"] > page["layout"]["width"]
    texts = {e["text"] for e in page["layout"]["elements"] if e["type"] == "text"}
    assert texts == {text for _, _, text, *_ in LINES}
    image = Image.open(io.BytesIO((await client.get(page["image_url"])).content))
    assert image.height > image.width


async def test_page_is_read_even_when_the_model_keeps_turning_it(client, azure):
    model = ImperfectModel()

    def answer(asked):
        if asked.kind == "read" and "turned already" not in asked.task:
            return page_answer(rotation=180)
        return model(asked)

    azure.answer = answer
    document, page = await read(client, scan(draw()))
    assert document["status"] == "completed"
    texts = {e["text"] for e in page["layout"]["elements"] if e["type"] == "text"}
    assert texts == {text for _, _, text, *_ in LINES}


@pytest.mark.parametrize(
    ("failing", "problem", "lost"),
    [
        ("missed", "Parts of this page that may hold more text could not be read", set(PROPORTIONS)),
        ("check", "The text was read, but not checked a second time", {TRUE_NUMBER}),
        ("fields", "Some text was found only at a second look", set()),
    ],
)
async def test_failed_second_look_keeps_the_first_reading(client, azure, failing, problem, lost):
    model = ImperfectModel()

    def answer(asked):
        if asked.kind == failing:
            return error_response(400, "content_filter")
        return model(asked)

    azure.answer = answer
    document, page = await read(client, scan(draw()))
    assert document["status"] == "completed"
    layout = page["layout"]
    assert any(problem in warning for warning in layout["warnings"]), layout["warnings"]
    texts = {e["text"] for e in layout["elements"] if e["type"] == "text"}
    assert {text for _, _, text, *_ in LINES} - texts == lost
    fields = {f["key"]: f["value"] for f in layout["fields"]}
    assert fields["invoice_number"] == "INV-2026-01042"


async def test_slow_second_look_keeps_the_first_reading(client, azure, monkeypatch):
    model, done = ImperfectModel(), threading.Event()

    def answer(asked):
        if asked.kind == "check":
            done.wait(40)
        return model(asked)

    azure.answer = answer
    monkeypatch.setattr(client.app.state.worker._reader, "_timeout", 8)
    document, page = await read(client, scan(draw()))
    done.set()
    assert document["status"] == "completed"
    assert page["layout"]["warnings"] == [
        "The text was not checked completely, because reading took too long."
    ]
    texts = {e["text"] for e in page["layout"]["elements"] if e["type"] == "text"}
    assert {text for _, _, text, *_ in LINES} - texts == {TRUE_NUMBER}


async def test_scan_without_a_working_ai_fails_with_a_reason(client, azure):
    azure.answer = lambda _: error_response(404, "DeploymentNotFound")
    document, page = await read(client, scan(draw()))
    assert document["status"] == "failed"
    assert document["error"]["code"] == "azure_deployment_not_found"
    assert "AZURE_FOUNDRY_DEPLOYMENT" in document["error"]["message"]
    assert page["layout"] is None
    assert (await client.get(page["image_url"])).status_code == 200  # the page can still be looked at


async def test_blank_page(client, azure):
    buffer = io.BytesIO()
    Image.new("RGB", (800, 1100), "white").save(buffer, "PNG")
    document, page = await read(client, buffer.getvalue(), "blank.png")
    assert document["status"] == "completed"
    assert page["layout"]["elements"] == []
    assert page["layout"]["text"] == ""


def color_distance(a: str, b: str) -> int:
    return max(abs(int(a[i : i + 2], 16) - int(b[i : i + 2], 16)) for i in (1, 3, 5))
