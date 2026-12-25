"""Talk to the GPT-6.3 Astra deployment in Azure Foundry through the v1 Responses API.

One method, ``ask``: pictures and a task go in, JSON that follows a schema comes out. Everything
that can go wrong on the way becomes a VisionError with a message an administrator can act on.
"""

import asyncio
import base64
import json
import logging
import random
from collections.abc import Mapping
from dataclasses import dataclass
from typing import Any

import openai
from openai import AsyncOpenAI
from openai.types.responses import Response

from app.core.config import Settings
from app.core.errors import VisionError

logger = logging.getLogger(__name__)

MODEL_OUTPUT_LIMIT = 128_000
_ATTEMPTS = 5
_QUOTA_PATIENCE = 20 * 60  # seconds one question waits for a deployment that is out of quota or capacity
_LONGEST_WAIT = 60
# Azure reports a lack of quota as HTTP 429, or inside an answer that had already started.
_QUOTA_CODES = {"rate_limit_exceeded", "too_many_requests", "no_capacity", "429"}
_FINAL_TYPES = {"user_error", "invalid_request_error", "forbidden"}


@dataclass(frozen=True)
class Picture:
    data: bytes
    mime_type: str


@dataclass
class Usage:
    """Tokens spent, summed over all calls made for one page."""

    input_tokens: int = 0
    cached_input_tokens: int = 0
    output_tokens: int = 0

    def add(self, other: "Usage") -> None:
        self.input_tokens += other.input_tokens
        self.cached_input_tokens += other.cached_input_tokens
        self.output_tokens += other.output_tokens


class _TruncatedError(Exception):
    """The answer hit max_output_tokens."""


class _DetailRefusedError(Exception):
    """The deployment does not know the image detail that was asked for."""


class _TransientError(Exception):
    """The call failed in a way that is worth repeating."""


class _QuotaError(Exception):
    """The deployment has no quota or capacity left for the moment."""

    def __init__(self, retry_after: float | None = None) -> None:
        super().__init__()
        self.retry_after = retry_after


class VisionClient:
    def __init__(self, settings: Settings) -> None:
        self._settings = settings
        self._detail = settings.ocr_image_detail
        self._client: AsyncOpenAI | None = None
        if settings.vision_configured:
            self._client = AsyncOpenAI(
                api_key=settings.azure_foundry_api_key.get_secret_value(),
                base_url=settings.azure_base_url,
                max_retries=0,  # ``ask`` repeats calls itself, because it also has to repeat broken answers
                # Between two parts of an answer; a reasoning model can be silent for a while.
                timeout=openai.Timeout(300, connect=20),
            )

    @property
    def configured(self) -> bool:
        return self._client is not None

    @property
    def model(self) -> str:
        return self._settings.azure_foundry_deployment

    async def close(self) -> None:
        if self._client:
            await self._client.close()

    async def ask(
        self,
        *,
        instructions: str,
        pictures: list[Picture],
        task: str,
        schema_name: str,
        schema: dict[str, Any],
        usage: Usage,
        limit: asyncio.Timeout | None = None,
    ) -> dict[str, Any]:
        """Return the model's answer as a dict that follows ``schema``; add the cost to ``usage``.

        ``limit`` is the caller's time limit. Waiting for quota does not count against it.
        """
        if self._client is None:
            raise VisionError(
                "azure_not_configured",
                "This page has to be read by the AI model, but Azure is not configured. Set "
                "AZURE_FOUNDRY_ENDPOINT and AZURE_FOUNDRY_API_KEY in backend/.env and restart.",
                503,
            )
        budget = self._settings.ocr_max_output_tokens
        failures = quota_waits = 0
        waited = 0.0
        while True:
            detail = self._detail
            try:
                return await self._ask_once(
                    instructions, pictures, task, schema_name, schema, usage, budget, detail
                )
            except _TruncatedError:
                if budget >= MODEL_OUTPUT_LIMIT:
                    raise VisionError(
                        "page_too_dense", "The page holds more text than the AI model can return at once."
                    ) from None
                budget = MODEL_OUTPUT_LIMIT
                logger.info("answer was cut off; asking again with room for %s tokens", budget)
            except _DetailRefusedError:
                if self._detail == detail:
                    logger.warning(
                        "the deployment refuses image detail '%s'; using 'auto' from now on", detail
                    )
                    self._detail = "auto"
            except _QuotaError as error:
                wait = error.retry_after or min(5 * 2**quota_waits, _LONGEST_WAIT)
                wait += random.uniform(0, 0.2 * wait + 1)  # keeps parallel pages from retrying in step
                quota_waits += 1
                if waited + wait > _QUOTA_PATIENCE:
                    raise _rate_limited() from None
                logger.info("the deployment is out of quota; asking again in %.0f s", wait)
                waited += wait
                if limit and (end := limit.when()) is not None:
                    limit.reschedule(end + wait)
                await _pause(wait)
            except _TransientError as error:
                failures += 1
                if failures == _ATTEMPTS:
                    raise VisionError("azure_unavailable", f"{error}. Please try again.") from None
                logger.warning("call failed, trying again: %s (%r)", error, error.__cause__)
                await _pause(2**failures + random.random())

    async def _ask_once(
        self,
        instructions: str,
        pictures: list[Picture],
        task: str,
        schema_name: str,
        schema: dict[str, Any],
        usage: Usage,
        budget: int,
        detail: str,
    ) -> dict[str, Any]:
        # Pictures come before the task, so that several questions about a page start in the same way.
        content: list[dict[str, Any]] = [
            {
                "type": "input_image",
                "image_url": f"data:{p.mime_type};base64,{base64.b64encode(p.data).decode('ascii')}",
                "detail": detail,
            }
            for p in pictures
        ]
        content.append({"type": "input_text", "text": task})
        try:
            stream = await self._client.responses.create(
                model=self.model,
                instructions=instructions,
                input=[{"role": "user", "content": content}],
                reasoning={"effort": self._settings.ocr_reasoning_effort},
                text={
                    "format": {"type": "json_schema", "name": schema_name, "schema": schema, "strict": True}
                },
                max_output_tokens=budget,
                store=False,  # business documents must not be kept by the service
                stream=True,  # keeps the connection alive during long answers
            )
            response = await _final_response(stream)
        except (openai.APITimeoutError, openai.APIConnectionError) as error:
            raise _TransientError("There is no connection to Azure") from error
        except openai.APIError as error:
            if pictures and detail != "auto" and _is_about_detail(error):
                raise _DetailRefusedError from error
            raise self._explain(error) from error

        if response.usage:
            usage.add(
                Usage(
                    input_tokens=response.usage.input_tokens,
                    cached_input_tokens=getattr(response.usage.input_tokens_details, "cached_tokens", 0) or 0,
                    output_tokens=response.usage.output_tokens,
                )
            )
        return _parse(response)

    def _explain(self, error: openai.APIError) -> Exception:
        """What an error means for us: wait, repeat, or a message an administrator can act on.

        The same error can arrive as an HTTP status or inside an answer that had started normally.
        """
        status = getattr(error, "status_code", None)
        if error.code == "content_filter" or "content_filter" in str(error.body or ""):
            return _content_filtered()
        if error.code == "insufficient_quota":
            return VisionError("azure_error", f"Azure answered with an error: {error.message}")
        if status == 429 or {error.code, error.type} & _QUOTA_CODES:
            return _QuotaError(_retry_after(error))
        if status in (401, 403) or error.type == "forbidden":
            return VisionError(
                "azure_auth_failed",
                "Azure refused access. Check that AZURE_FOUNDRY_API_KEY belongs to the resource in "
                "AZURE_FOUNDRY_ENDPOINT, and that the resource allows this network.",
            )
        if status == 404:
            return VisionError(
                "azure_deployment_not_found",
                f"Azure has no deployment named '{self.model}' at this endpoint. Set "
                "AZURE_FOUNDRY_DEPLOYMENT to the deployment name shown in the Foundry portal.",
            )
        if status in (408, 409) or ((status or 500) >= 500 and error.type not in _FINAL_TYPES):
            return _TransientError(f"Azure has a problem: {error.message.rstrip('.')}")
        return VisionError("azure_error", f"Azure answered with an error: {error.message}")


async def _pause(seconds: float) -> None:
    await asyncio.sleep(seconds)


async def _final_response(stream: Any) -> Response:
    """Consume the stream and return the finished response object."""
    try:
        async with stream:
            async for event in stream:
                if event.type in ("response.completed", "response.incomplete", "response.failed"):
                    return event.response
                if event.type == "error":
                    details = getattr(event, "error", None)
                    body = details if isinstance(details, Mapping) else event.to_dict()
                    raise openai.APIError(body.get("message") or "error", stream.response.request, body=body)
    except (openai.OpenAIError, asyncio.CancelledError):
        raise
    except Exception as error:  # the connection broke while the answer was being read
        raise _TransientError("The answer of Azure broke off") from error
    raise _TransientError("The answer of Azure ended early")


def _parse(response: Response) -> dict[str, Any]:
    if response.status == "failed":
        error = response.error
        if error is None or error.code == "server_error":
            raise _TransientError(error.message if error else "the model failed")
        if error.code in _QUOTA_CODES:
            raise _QuotaError
        if error.code == "content_filter":
            raise _content_filtered()
        raise VisionError("model_failed", f"The AI model could not process the page: {error.message}")
    if response.status == "incomplete":
        reason = response.incomplete_details.reason if response.incomplete_details else None
        if reason == "max_output_tokens":
            raise _TruncatedError
        if reason == "content_filter":
            raise _content_filtered()
        raise _TransientError(f"the answer is incomplete ({reason})")
    for item in response.output:
        for part in getattr(item, "content", None) or []:
            if part.type == "refusal":
                raise VisionError("model_refused", f"The AI model declined to read this page: {part.refusal}")
    try:
        answer = json.loads(response.output_text)
    except json.JSONDecodeError as error:
        raise _TransientError("the answer is not valid JSON") from error
    if not isinstance(answer, dict):
        raise _TransientError("the answer is not a JSON object")
    return answer


def _is_about_detail(error: openai.APIError) -> bool:
    """The service names the wrong parameter in ``param``, in the message, or in both."""
    refused = getattr(error, "status_code", None) == 400 or error.type in _FINAL_TYPES
    return refused and "detail" in f"{error.param} {error.message}".lower()


def _retry_after(error: openai.APIError) -> float | None:
    """Seconds the service asks us to wait."""
    headers = getattr(getattr(error, "response", None), "headers", {})
    for name, unit in (("retry-after-ms", 0.001), ("retry-after", 1)):
        try:
            seconds = float(headers[name]) * unit
        except (KeyError, ValueError):
            continue
        if 0 < seconds < _QUOTA_PATIENCE:
            return seconds
    return None


def _content_filtered() -> VisionError:
    return VisionError(
        "content_filtered",
        "Azure's content filter blocked this page. An administrator can adjust the filter of the "
        "deployment in the Foundry portal.",
    )


def _rate_limited() -> VisionError:
    return VisionError(
        "azure_rate_limited",
        "Azure's rate limit was reached and stayed reached. Lower OCR_PAGE_CONCURRENCY or raise the "
        "deployment's quota, then process the document again.",
    )
