"""The Azure client against the real wire format, including everything that can go wrong."""

import asyncio
import json

import pytest

from app.core.config import get_settings
from app.core.errors import VisionError
from app.vision import client as client_module
from app.vision import prompts
from app.vision.client import Picture, Usage, VisionClient
from tests.fake_azure import (
    broken_connection,
    error_response,
    page_answer,
    read_line,
    stream_error,
    stream_response,
)


@pytest.fixture
def ask(azure, monkeypatch):
    pauses = []

    async def note_pause(seconds):
        pauses.append(seconds)

    monkeypatch.setattr(client_module, "_pause", note_pause)
    vision = VisionClient(get_settings())
    usage = Usage()

    async def call(limit=None):
        return await vision.ask(
            instructions="read",
            pictures=[Picture(b"fake", "image/jpeg")],
            task=prompts.read_page_task(10, 10),
            schema_name="page_reading",
            schema=prompts.PAGE_SCHEMA,
            usage=usage,
            limit=limit,
        )

    call.usage, call.pauses = usage, pauses
    return call


async def test_request_follows_the_responses_api(azure, ask):
    azure.answer = lambda _: page_answer(lines=[read_line(1, (1, 2, 3, 4), "চালান ১২৩")])
    answer = await ask()
    assert answer["lines"][0]["text"] == "চালান ১২৩"
    body = azure.asked[0].body
    assert body["model"] == "gpt-6.3-astra"
    assert body["store"] is False
    assert body["stream"] is True
    assert "temperature" not in body
    assert body["input"][0]["content"][0]["detail"] == "original"
    assert body["input"][0]["content"][0]["image_url"].startswith("data:image/jpeg;base64,")
    assert body["text"]["format"]["strict"] is True
    assert azure.asked[0].headers["authorization"] == "Bearer test-key"
    assert (ask.usage.input_tokens, ask.usage.cached_input_tokens, ask.usage.output_tokens) == (
        1000,
        400,
        200,
    )


async def test_long_answer_is_asked_again_with_more_room(azure, ask):
    def answer(asked):
        if asked.body["max_output_tokens"] < 128_000:
            return stream_response('{"rot', status="incomplete", reason="max_output_tokens")
        return page_answer()

    azure.answer = answer
    assert (await ask())["lines"] == []
    assert [a.body["max_output_tokens"] for a in azure.asked] == [32_000, 128_000]
    assert ask.usage.output_tokens == 400  # the cut-off answer was paid for too


async def test_broken_streams_and_server_errors_are_repeated(azure, ask):
    answers = iter(
        [
            stream_response("{}", cut_off=True),
            stream_response(status="failed", error={"code": "server_error", "message": "busy"}),
            stream_response("not json"),
            error_response(500, "server_error"),
            page_answer(),
        ]
    )
    azure.answer = lambda _: next(answers)
    assert (await ask())["rotation"] == 0
    assert len(azure.asked) == 5
    assert ask.pauses == sorted(ask.pauses)  # it waits longer every time


async def test_lost_connection_is_repeated(azure, ask):
    answers = iter([broken_connection(), stream_error("server_error", None), page_answer()])
    azure.answer = lambda _: next(answers)
    assert (await ask())["rotation"] == 0


async def test_waits_for_capacity_without_using_up_the_time_of_the_page(azure, ask):
    refusals = [
        error_response(429, "rate_limit_exceeded", retry_after="30"),
        stream_error("too_many_requests", "no_capacity"),
        stream_response(status="failed", error={"code": "rate_limit_exceeded", "message": "slow down"}),
    ]
    answers = iter([*refusals, page_answer()])
    azure.answer = lambda _: next(answers)
    async with asyncio.timeout(60) as limit:
        end = limit.when()
        assert (await ask(limit))["rotation"] == 0
        assert limit.when() == pytest.approx(end + sum(ask.pauses))
    assert 30 <= ask.pauses[0] <= 38


async def test_gives_up_after_waiting_long_enough_for_capacity(azure, ask):
    azure.answer = lambda _: stream_error("too_many_requests", "no_capacity")
    with pytest.raises(VisionError) as caught:
        await ask()
    assert caught.value.code == "azure_rate_limited"
    assert 15 * 60 < sum(ask.pauses) <= 20 * 60


@pytest.mark.parametrize(
    "refusal",
    [
        {"message": "Invalid value: 'original' for 'detail'."},
        {"message": "Invalid value.", "param": "input[0].content[0].detail"},
    ],
)
async def test_falls_back_when_original_detail_is_refused(azure, ask, refusal):
    def answer(asked):
        if asked.body["input"][0]["content"][0]["detail"] == "original":
            return error_response(400, "invalid_value", **refusal)
        return page_answer()

    azure.answer = answer
    # Pages are read at the same time, so several questions are refused before the first one knows.
    assert len(await asyncio.gather(*(ask() for _ in range(4)))) == 4
    before = len(azure.asked)
    await ask()
    details = [a.body["input"][0]["content"][0]["detail"] for a in azure.asked]
    assert details[before:] == ["auto"]


@pytest.mark.parametrize(
    ("answer", "code"),
    [
        (lambda: error_response(401, "401", "Access denied"), "azure_auth_failed"),
        (lambda: error_response(404, "DeploymentNotFound"), "azure_deployment_not_found"),
        (lambda: error_response(429, "429"), "azure_rate_limited"),
        (lambda: error_response(400, "content_filter"), "content_filtered"),
        (lambda: error_response(400, "invalid_request_error", "Bad schema"), "azure_error"),
        (lambda: error_response(429, "insufficient_quota"), "azure_error"),
        (lambda: error_response(503, "unavailable"), "azure_unavailable"),
        (lambda: stream_error("user_error", "invalid_payload"), "azure_error"),
        (lambda: stream_error("forbidden", None), "azure_auth_failed"),
        (lambda: stream_error("server_error", "content_filter"), "content_filtered"),
        (lambda: stream_response(refusal="No."), "model_refused"),
        (lambda: stream_response("{", status="incomplete", reason="content_filter"), "content_filtered"),
        (lambda: stream_response("{", status="incomplete", reason="max_output_tokens"), "page_too_dense"),
        (lambda: stream_response("[]"), "azure_unavailable"),
        (
            lambda: stream_response(status="failed", error={"code": "invalid_image", "message": "bad"}),
            "model_failed",
        ),
    ],
)
async def test_failures_get_a_useful_code(azure, ask, answer, code):
    azure.answer = lambda _: answer()
    with pytest.raises(VisionError) as caught:
        await ask()
    assert caught.value.code == code
    assert "test-key" not in caught.value.message
    if code not in ("azure_rate_limited", "azure_unavailable", "page_too_dense"):
        assert len(azure.asked) == 1  # repeating would not help


async def test_not_configured():
    settings = get_settings().model_copy(update={"azure_foundry_api_key": None})
    with pytest.raises(VisionError) as caught:
        await VisionClient(settings).ask(
            instructions="", pictures=[], task="", schema_name="x", schema={}, usage=Usage()
        )
    assert caught.value.code == "azure_not_configured"


def test_schema_stays_inside_azure_limits():
    unsupported = {
        "minLength",
        "maxLength",
        "pattern",
        "format",
        "minimum",
        "maximum",
        "minItems",
        "maxItems",
    }

    def check(node, level):
        assert not unsupported & node.keys()
        assert level <= 5
        if node["type"] == "object":
            assert node["additionalProperties"] is False
            assert set(node["required"]) == set(node["properties"])
            return len(node["properties"]) + sum(check(p, level + 1) for p in node["properties"].values())
        return check(node["items"], level + 1) if node["type"] == "array" else 0

    assert check(prompts.PAGE_SCHEMA, 1) <= 100
    assert check(prompts.FIELDS_SCHEMA, 1) <= 100
    json.dumps(prompts.PAGE_SCHEMA)
