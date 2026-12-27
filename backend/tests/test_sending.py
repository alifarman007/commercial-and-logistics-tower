"""Sending selected fields to another program, with a real server as the receiver."""

import asyncio
import json
import socket
from collections.abc import AsyncIterator
from typing import Any

import pytest
from pydantic import HttpUrl, SecretStr
from sqlalchemy import update

from app.core.config import get_settings
from app.db.session import get_session_factory
from app.models import Page
from app.services import sending
from tests.conftest import upload, wait_until_done
from tests.fake_azure import fields_answer

ORDER = (
    "Invoice No: INV-1042\nContainer: MSKU 1\nContainer: TGHU 2\nমোট: ১,২৫০.০০ টাকা\fCartons: 0460\nগ্রহীতা: ঢাকা\n"
)
ACCEPTED = b"HTTP/1.1 204 No Content\r\n\r\n"


class Receiver:
    def __init__(self) -> None:
        self.requests: list[tuple[str, dict[str, str], bytes]] = []
        self.answer: bytes | None = ACCEPTED
        """What it writes back, as it goes over the wire. None: it stays silent."""
        self.repeats = False

    async def serve(self, reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
        start, *lines = (await reader.readuntil(b"\r\n\r\n")).decode("latin-1").strip().split("\r\n")
        headers = {name.lower(): value.strip() for name, _, value in (line.partition(":") for line in lines)}
        self.requests.append((start, headers, await reader.readexactly(int(headers["content-length"]))))
        if self.answer is None:
            await reader.read()  # until the other side gives up
        else:
            writer.write(self.answer)
            while self.repeats and not writer.is_closing():
                await asyncio.sleep(0.1)
                writer.write(self.answer)
        writer.close()

    @property
    def messages(self) -> list[dict[str, Any]]:
        return [json.loads(body) for _, _, body in self.requests]


@pytest.fixture
async def receiver(client, monkeypatch) -> AsyncIterator[Receiver]:
    made = Receiver()
    async with await asyncio.start_server(made.serve, "127.0.0.1", 0) as server:
        port = server.sockets[0].getsockname()[1]
        url = HttpUrl(f"http://127.0.0.1:{port}/fields?key=secret-address")
        monkeypatch.setattr(get_settings(), "send_fields_url", url)
        monkeypatch.setattr(get_settings(), "send_fields_header", None)
        yield made


def name_and_value(asked):
    """A model that takes every line of the form "name: value" for a field."""
    rows = [row.split("\t") for row in asked.task.split("\ttext\n", 1)[1].split("\n")]
    return fields_answer(
        fields=[
            {"key": text.split(":")[0], "label_ids": [], "value_ids": [int(number)]}
            for number, _, text in rows
            if ": " in text
        ]
    )


async def read_order(client, azure) -> tuple[str, list[dict[str, Any]]]:
    """A document of two pages, and all its fields the way the frontend sends them."""
    azure.answer = name_and_value
    document = await wait_until_done(client, (await upload(client, "order ঢাকা.txt", ORDER.encode()))["id"])
    fields = []
    for page in (1, 2):
        shown = (await client.get(f"/api/v1/documents/{document['id']}/pages/{page}")).json()["layout"]
        fields += [
            {"page": page} | {name: field[name] for name in ("id", "key", "label", "value")}
            for field in shown["fields"]
        ]
    assert [(f["page"], f["id"]) for f in fields] == [
        (1, "f1"),
        (1, "f2"),
        (1, "f3"),
        (1, "f4"),
        (2, "f1"),
        (2, "f2"),
    ]
    return document["id"], fields


async def send(client, document_id: str, fields: list[dict[str, Any]]):
    return await client.post(f"/api/v1/documents/{document_id}/send", json={"fields": fields})


async def test_selected_fields_arrive_as_json(client, azure, receiver):
    document_id, fields = await read_order(client, azure)
    # In the order of the clicks, and one of them twice.
    response = await send(client, document_id, [fields[i] for i in (5, 2, 1, 3, 1)])
    assert response.status_code == 200, response.text

    [(start, headers, body)] = receiver.requests
    assert start == "POST /fields?key=secret-address HTTP/1.1"
    assert headers["content-type"] == "application/json"
    assert "মোট".encode() in body  # readable text, not \u codes
    message = json.loads(body)
    assert message == response.json()
    assert message.pop("sent_at").endswith("Z")
    assert message == {
        "document_id": document_id,
        "filename": "order ঢাকা.txt",
        "fields": [
            {"page": 1, "key": "container", "label": "Container:", "value": "MSKU 1", "confidence": None},
            {"page": 1, "key": "container", "label": "Container:", "value": "TGHU 2", "confidence": None},
            {"page": 1, "key": "field", "label": "মোট:", "value": "১,২৫০.০০ টাকা", "confidence": None},
            {"page": 2, "key": "field", "label": "গ্রহীতা:", "value": "ঢাকা", "confidence": None},
        ],
    }


async def test_receiver_that_asks_for_a_key(client, azure, receiver, monkeypatch):
    document_id, fields = await read_order(client, azure)
    assert (await send(client, document_id, fields[:1])).status_code == 200
    monkeypatch.setattr(get_settings(), "send_fields_header", SecretStr("X-API-Key: a:b c"))
    assert (await send(client, document_id, fields[:1])).status_code == 200
    without, with_key = (headers for _, headers, _ in receiver.requests)
    assert "x-api-key" not in without
    assert with_key["x-api-key"] == "a:b c"


@pytest.mark.parametrize(
    "change",
    [
        {"value": "INV-1043"},
        {"label": None},
        {"key": "other"},
        {"id": "f2"},
        {"id": "f99"},
        {"page": 2},
        {"page": 7},
    ],
)
async def test_nothing_is_sent_when_one_field_is_not_as_it_was_shown(client, azure, receiver, change):
    document_id, fields = await read_order(client, azure)
    response = await send(client, document_id, [fields[1], fields[0] | change])
    assert (response.status_code, response.json()["error"]["code"]) == (409, "fields_changed")
    assert response.json()["error"]["message"].startswith(f"Page {change.get('page', 1)} was read again")
    assert receiver.requests == []


async def test_page_that_was_read_again_has_other_fields_under_the_same_ids(client, azure, receiver):
    document_id, fields = await read_order(client, azure)
    await read_order(client, azure)  # the same file once more: its fields must not count

    def without_the_first(asked):
        answer = name_and_value(asked)
        return answer | {"fields": answer["fields"][1:]}

    azure.answer = without_the_first
    await client.post(f"/api/v1/documents/{document_id}/reprocess")
    await wait_until_done(client, document_id)
    response = await send(client, document_id, [fields[0], fields[4]])
    assert response.json()["error"]["code"] == "fields_changed"
    assert "Pages 1 and 2 were read again" in response.json()["error"]["message"]
    assert receiver.requests == []


async def test_page_that_is_still_being_read(client, azure, receiver):
    """Its first fields can come from text that the AI doubts, and are replaced a moment later."""
    document_id, fields = await read_order(client, azure)
    async with get_session_factory()() as session:
        await session.execute(update(Page).where(Page.page_number == 1).values(status="pending"))
        await session.commit()
    assert (await send(client, document_id, fields[:1])).json()["error"]["code"] == "fields_changed"
    assert (await send(client, document_id, fields[4:])).status_code == 200
    assert [field["page"] for field in receiver.messages[0]["fields"]] == [2, 2]


async def test_no_address_is_set(client, azure, receiver, monkeypatch):
    document_id, fields = await read_order(client, azure)
    monkeypatch.setattr(get_settings(), "send_fields_url", None)
    response = await send(client, document_id, fields)
    assert (response.status_code, response.json()["error"]["code"]) == (503, "send_not_configured")
    assert "SEND_FIELDS_URL" in response.json()["error"]["message"]


async def test_wrong_requests(client, azure, receiver):
    document_id, fields = await read_order(client, azure)
    assert (await send(client, document_id, [])).json()["error"]["code"] == "invalid_request"
    assert (await send(client, document_id, [fields[0] | {"page": 2**40}])).status_code == 422
    missing = "00000000-0000-4000-8000-000000000000"
    assert (await send(client, missing, fields)).json()["error"]["code"] == "document_not_found"
    assert receiver.requests == []


@pytest.mark.parametrize(
    "answer",
    [
        ACCEPTED,
        b"HTTP/1.1 200 OK\r\nContent-Length: 5000\r\n\r\nit breaks off",
        b"HTTP/1.1 202 Accepted\r\nTransfer-Encoding: chunked\r\n\r\nthis is no chunk",
        b"HTTP/1.1 200 OK\r\nContent-Type: text/html\r\nContent-Length: 9\r\n\r\n<p>ok</p>",
    ],
)
async def test_every_2xx_means_accepted(client, azure, receiver, answer):
    document_id, fields = await read_order(client, azure)
    receiver.answer = answer
    assert (await send(client, document_id, fields)).status_code == 200
    assert len(receiver.requests) == 1


REFUSALS = {
    302: b"HTTP/1.1 302 Found\r\nLocation: /elsewhere\r\nContent-Length: 0\r\n\r\n",
    401: b"HTTP/1.1 401 Unauthorized\r\nContent-Length: 12\r\n\r\nsecret-trace",
    500: b"HTTP/1.1 500 Internal Server Error\r\nContent-Length: 12\r\n\r\nsecret-trace",
    503: b"HTTP/1.1 503 Service Unavailable\r\nContent-Length: 0\r\n\r\n",
}


@pytest.mark.parametrize(
    ("answer", "status", "code"),
    [
        *((answer, 502, "receiver_refused") for answer in REFUSALS.values()),
        (b"HTTP/1.1 502 Bad Gateway\r\nContent-Length: 0\r\n\r\n", 504, "receiver_no_answer"),
        (b"HTTP/1.1 504 Gateway Timeout\r\nContent-Length: 0\r\n\r\n", 504, "receiver_no_answer"),
        (None, 504, "receiver_no_answer"),
        (b"", 504, "receiver_no_answer"),
        (b"SSH-2.0-OpenSSH_9.9\r\n", 504, "receiver_no_answer"),
        ("closed port", 502, "receiver_unreachable"),
        ("unknown name", 502, "receiver_unreachable"),
        ("no https there", 502, "receiver_unreachable"),
    ],
)
async def test_failures_are_told_once_and_without_secrets(
    client, azure, receiver, monkeypatch, caplog, answer, status, code
):
    document_id, fields = await read_order(client, azure)
    monkeypatch.setattr(get_settings(), "send_fields_header", SecretStr("Authorization: Bearer secret-key"))
    monkeypatch.setattr(sending, "_TIMEOUT", 0.5)
    address = str(get_settings().send_fields_url)
    if isinstance(answer, str):
        with socket.socket() as probe:
            probe.bind(("127.0.0.1", 0))
            port = probe.getsockname()[1]
        address = {
            "closed port": f"http://127.0.0.1:{port}/?key=secret-address",
            "unknown name": "http://receiver.invalid/?key=secret-address",
            "no https there": address.replace("http:", "https:"),
        }[answer]
        monkeypatch.setattr(get_settings(), "send_fields_url", HttpUrl(address))
    else:
        receiver.answer = answer

    response = await send(client, document_id, fields)
    assert (response.status_code, response.json()["error"]["code"]) == (status, code)
    if code == "receiver_refused":
        assert f"(HTTP {answer[9:12].decode()})" in response.json()["error"]["message"]
    assert len(receiver.requests) == (0 if isinstance(answer, str) else 1)  # no second attempt
    [entry] = [r.getMessage() for r in caplog.records if r.name == "app.services.sending"]
    assert document_id in entry
    for text in (response.text, caplog.text):
        assert "secret" not in text
        assert "INV-1042" not in text


async def test_receiver_that_never_comes_to_an_end(client, azure, receiver, monkeypatch):
    """Every piece of its answer arrives in time."""
    document_id, fields = await read_order(client, azure)
    monkeypatch.setattr(sending, "_LIMIT", 0.6)
    receiver.answer = b"HTTP/1.1 102 Processing\r\n\r\n"
    receiver.repeats = True
    response = await asyncio.wait_for(send(client, document_id, fields), 10)
    assert (response.status_code, response.json()["error"]["code"]) == (504, "receiver_no_answer")
    assert len(receiver.requests) == 1
