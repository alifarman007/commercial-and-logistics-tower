"""Check the Azure settings in backend/.env with two small, real requests.

uv run python scripts/check_azure.py
"""

import asyncio
import sys
from pathlib import Path

import cv2
import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from app.core.config import get_settings
from app.core.errors import VisionError
from app.core.logging import configure_logging
from app.vision import prompts
from app.vision.client import Picture, Usage, VisionClient

EXPECTED = "INV-1042"


async def main() -> int:
    settings = get_settings()
    configure_logging("WARNING")
    if not settings.vision_configured:
        print("AZURE_FOUNDRY_ENDPOINT and AZURE_FOUNDRY_API_KEY are not set in backend/.env")
        return 1
    print(f"Endpoint:   {settings.azure_base_url}\nDeployment: {settings.azure_foundry_deployment}")

    picture = np.full((240, 640, 3), 255, np.uint8)
    cv2.putText(picture, f"Invoice No: {EXPECTED}", (30, 130), cv2.FONT_HERSHEY_SIMPLEX, 1.3, (0, 0, 0), 3)
    _, data = cv2.imencode(".png", picture)
    client, usage = VisionClient(settings), Usage()
    try:
        answer = await client.ask(
            instructions=prompts.READER_INSTRUCTIONS,
            pictures=[Picture(data.tobytes(), "image/png")],
            task=prompts.read_page_task(640, 240),
            schema_name="page_reading",
            schema=prompts.PAGE_SCHEMA,
            usage=usage,
        )
        page = prompts.parse_answer(prompts.PageAnswer, answer)
        for line in page.lines:
            print(f"Read:       {line.text!r} at {line.box}")
        if EXPECTED not in " ".join(line.text for line in page.lines):
            print(f"FAILED: the model answered, but did not read {EXPECTED!r}")
            return 1
        answer = await client.ask(
            instructions=prompts.FIELD_INSTRUCTIONS,
            pictures=[],
            task=prompts.fields_task(
                [(1, (30, 90, 270, 140), "Invoice No:"), (2, (290, 90, 480, 140), EXPECTED)]
            ),
            schema_name="document_fields",
            schema=prompts.FIELDS_SCHEMA,
            usage=usage,
        )
        for field in prompts.parse_answer(prompts.FieldsAnswer, answer).fields:
            print(f"Field:      {field.key}, value in line {field.value_ids}")
    except VisionError as error:
        print(f"FAILED ({error.code}): {error.message}")
        return 1
    finally:
        await client.close()
    print(f"Tokens:     {usage.input_tokens} in, {usage.output_tokens} out")
    print("OK: Azure works and scanned documents can be read.")
    return 0


if __name__ == "__main__":
    sys.exit(asyncio.run(main()))
