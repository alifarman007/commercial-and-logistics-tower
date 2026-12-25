"""A stand-in for the Azure Foundry v1 Responses API that speaks its real wire format.

Tests decide what the "model" answers, so everything from the HTTP request to the database can be
tested without a key, and failures of the service can be produced at will.
"""

import base64
import io
import json
import re
import socket
import threading
import time
from collections.abc import Callable, Iterator
from dataclasses import dataclass
from typing import Any

import uvicorn
from fastapi import FastAPI, Request
from fastapi.concurrency import run_in_threadpool
from fastapi.responses import JSONResponse, Response, StreamingResponse
from PIL import Image


@dataclass
class Asked:
    """One request as the model would see it."""

    body: dict[str, Any]
    headers: dict[str, str]

    @property
    def schema_name(self) -> str:
        return self.body["text"]["format"]["name"]

    @property
    def task(self) -> str:
        return next(p["text"] for p in self.body["input"][0]["content"] if p["type"] == "input_text")

    @property
    def kind(self) -> str:
        """Which of the agent's questions this is."""
        if self.schema_name == "document_fields":
            return "fields"
        for start, kind in (
            ("Read this page", "read"),
            ("These strips", "missed"),
            ("This page was", "check"),
        ):
            if self.task.startswith(start):
                return kind
        raise AssertionError(f"unknown task: {self.task[:80]}")

    @property
    def image(self) -> Image.Image:
        url = next(p["image_url"] for p in self.body["input"][0]["content"] if p["type"] == "input_image")
        return Image.open(io.BytesIO(base64.b64decode(url.split(",", 1)[1]))).convert("RGB")

    @property
    def stated_size(self) -> tuple[int, int]:
        width, height = re.search(r"(\d+) pixels wide and (\d+) pixels high", self.task).groups()
        return int(width), int(height)


def page_answer(**changes: Any) -> dict[str, Any]:
    empty = {
        "rotation": 0,
        "language": "en",
        "document_type": "test",
        "lines": [],
        "pictures": [],
        "fields": [],
    }
    return empty | changes


def read_line(number: int, box: Any, text: str, **changes: Any) -> dict[str, Any]:
    line = {
        "id": number, "box": [round(v) for v in box], "text": text, "role": "text", "style": "regular",
        "font": "sans", "angle": 0, "block": number, "cell": "", "unsure": False,
    }  # fmt: skip
    return line | changes


def fields_answer(**changes: Any) -> dict[str, Any]:
    empty = {
        "text_matches_picture": True,
        "language": "en",
        "document_type": "test",
        "fields": [],
        "tables": [],
    }
    return empty | changes


def error_response(
    status: int, code: str, message: str = "simulated", *, param: str | None = None, retry_after: str = ""
) -> Response:
    return JSONResponse(
        {"error": {"code": code, "message": message, "param": param}},
        status_code=status,
        headers={"retry-after": retry_after} if retry_after else None,
    )


def stream_error(kind: str, code: str | None, message: str = "simulated") -> Response:
    """An error inside an answer that had started with HTTP 200, as Azure documents it."""
    data = {"type": "error", "error": {"type": kind, "code": code, "message": message, "param": None}}
    return Response(f"event: error\ndata: {json.dumps(data)}\n\n", media_type="text/event-stream")


def broken_connection() -> Response:
    """The connection is lost while the answer is being sent."""

    def events() -> Iterator[str]:
        yield "event: response.created\ndata: {"
        raise ConnectionResetError

    return StreamingResponse(events(), media_type="text/event-stream")


def stream_response(
    text: str = "", *, status: str = "completed", refusal: str | None = None, reason: str | None = None,
    error: dict[str, str] | None = None, cut_off: bool = False,
) -> Response:  # fmt: skip
    """The event stream of one answer."""
    part = (
        {"type": "refusal", "refusal": refusal}
        if refusal
        else {"type": "output_text", "text": text, "annotations": []}
    )
    base = {
        "id": "resp_1", "object": "response", "created_at": 1, "model": "gpt-6.3-astra", "tools": [],
        "parallel_tool_calls": True, "tool_choice": "auto", "output": [], "error": None,
        "incomplete_details": None, "instructions": None, "metadata": {}, "temperature": 1, "top_p": 1,
    }  # fmt: skip
    final = base | {
        "status": status,
        "error": error,
        "incomplete_details": {"reason": reason} if reason else None,
        "output": [
            {"id": "rs_1", "type": "reasoning", "summary": []},
            {"id": "msg_1", "type": "message", "role": "assistant", "status": "completed", "content": [part]},
        ],
        "usage": {
            "input_tokens": 1000, "input_tokens_details": {"cached_tokens": 400, "cache_write_tokens": 0},
            "output_tokens": 200, "output_tokens_details": {"reasoning_tokens": 50}, "total_tokens": 1200,
        },
    }  # fmt: skip

    def events() -> Iterator[str]:
        number = 0

        def event(kind: str, **data: Any) -> str:
            nonlocal number
            number += 1
            return f"event: {kind}\ndata: {json.dumps({'type': kind, 'sequence_number': number, **data})}\n\n"

        yield event("response.created", response=base | {"status": "in_progress"})
        for start in range(0, len(text), 2000):
            yield event(
                "response.output_text.delta", item_id="msg_1", output_index=1, content_index=0,
                delta=text[start : start + 2000], logprobs=[],
            )  # fmt: skip
        if not cut_off:
            yield event(f"response.{status}", response=final)

    return StreamingResponse(events(), media_type="text/event-stream")


Answer = dict[str, Any] | Response


class FakeAzure:
    def __init__(self) -> None:
        self.asked: list[Asked] = []
        self.answer: Callable[[Asked], Answer] = self.default
        app = FastAPI()
        app.post("/openai/v1/responses")(self._respond)
        with socket.socket() as probe:
            probe.bind(("127.0.0.1", 0))
            self.port = probe.getsockname()[1]
        self._server = uvicorn.Server(uvicorn.Config(app, port=self.port, log_level="error"))
        self._thread = threading.Thread(target=self._server.run, daemon=True)

    @property
    def endpoint(self) -> str:
        return f"http://127.0.0.1:{self.port}"

    @staticmethod
    def default(asked: Asked) -> Answer:
        return fields_answer() if asked.kind == "fields" else page_answer()

    def reset(self) -> None:
        self.asked, self.answer = [], self.default

    def start(self) -> None:
        self._thread.start()
        while not self._server.started:
            time.sleep(0.02)

    def stop(self) -> None:
        self._server.should_exit = True
        self._thread.join(5)

    async def _respond(self, request: Request) -> Response:
        asked = Asked(await request.json(), dict(request.headers))
        self.asked.append(asked)
        answer = await run_in_threadpool(self.answer, asked)
        return answer if isinstance(answer, Response) else stream_response(json.dumps(answer))
