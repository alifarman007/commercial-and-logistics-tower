"""Settings, read from environment variables and ``backend/.env``."""

import re
from functools import lru_cache
from pathlib import Path
from typing import Annotated, Literal
from urllib.parse import urlsplit

from pydantic import Field, HttpUrl, SecretStr, field_validator
from pydantic_settings import BaseSettings, NoDecode, SettingsConfigDict
from sqlalchemy.engine import make_url
from sqlalchemy.exc import ArgumentError

BACKEND_DIR = Path(__file__).resolve().parents[2]

# Options that only PostgreSQL's own client library knows; hosting providers add them to their URLs.
_LIBPQ_ONLY = {"channel_binding", "gssencmode", "connect_timeout", "application_name"}
_HEADER_LINE = re.compile(r"[\w-]+: *[!-~](?:[ -~]*[!-~])?", re.ASCII)


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=BACKEND_DIR / ".env",
        env_file_encoding="utf-8",
        env_ignore_empty=True,
        extra="ignore",
        hide_input_in_errors=True,  # a wrong value may contain a password
    )

    # Azure Foundry
    azure_foundry_endpoint: str | None = None
    azure_foundry_api_key: SecretStr | None = None
    azure_foundry_deployment: str = "gpt-6.3-astra"

    # OCR behaviour
    ocr_reasoning_effort: Literal["low", "medium", "high", "xhigh", "max"] = "medium"
    ocr_image_detail: Literal["original", "high", "auto"] = "original"
    ocr_verify: bool = True
    ocr_extract_fields: bool = True
    ocr_page_concurrency: Annotated[int, Field(ge=1, le=64)] = 4
    ocr_max_output_tokens: Annotated[int, Field(ge=4_000, le=128_000)] = 32_000
    ocr_page_timeout_seconds: Annotated[int, Field(ge=30)] = 900

    # Database and files
    database_url: str = "postgresql+asyncpg://ocr:ocr@127.0.0.1:5432/ocr_agent"
    storage_dir: Path = BACKEND_DIR / "storage"

    # Limits
    max_upload_mb: Annotated[int, Field(ge=1)] = 50
    max_pages: Annotated[int, Field(ge=1)] = 200
    extraction_timeout_seconds: Annotated[int, Field(ge=10)] = 900

    # API
    api_key: SecretStr | None = None
    cors_origins: Annotated[list[str], NoDecode] = ["http://localhost:3000", "http://127.0.0.1:3000"]
    allowed_hosts: Annotated[list[str], NoDecode] = ["localhost", "127.0.0.1", "::1"]
    log_level: Literal["DEBUG", "INFO", "WARNING", "ERROR"] = "INFO"

    # Where selected fields are sent. The address can contain a key, so it is not shown either.
    send_fields_url: Annotated[HttpUrl | None, Field(repr=False)] = None
    send_fields_header: SecretStr | None = None

    # Worker
    worker_enabled: bool = True
    worker_concurrency: Annotated[int, Field(ge=1, le=16)] = 2
    soffice_path: str | None = None

    @field_validator("cors_origins", "allowed_hosts", mode="before")
    @classmethod
    def _split_list(cls, value: object) -> object:
        if isinstance(value, str):
            return [entry.strip().rstrip("/").lower() for entry in value.split(",") if entry.strip()]
        return value

    @field_validator("database_url")
    @classmethod
    def _use_asyncpg(cls, value: str) -> str:
        """Accept the plain URL that hosting providers show, with its options."""
        try:
            url = make_url(re.sub(r"^postgres(ql)?(\+\w+)?://", "postgresql+asyncpg://", value.strip()))
        except ArgumentError:
            raise ValueError("must look like postgresql://user:password@host:5432/database") from None
        options = {key: option for key, option in url.query.items() if key not in _LIBPQ_ONLY}
        if "sslmode" in options:
            options["ssl"] = options.pop("sslmode")
        return url.set(query=options).render_as_string(hide_password=False)

    @field_validator("send_fields_header")
    @classmethod
    def _one_header_line(cls, value: SecretStr | None) -> SecretStr | None:
        if value and not _HEADER_LINE.fullmatch(value.get_secret_value()):
            raise ValueError("must be one header line such as Authorization: Bearer abc")
        return value

    @field_validator("storage_dir", "soffice_path")
    @classmethod
    def _no_control_characters(cls, value: Path | str | None) -> Path | str | None:
        if any(ord(char) < 32 for char in str(value or "")):
            raise ValueError(
                "contains a control character: in double quotes, \\t and \\n in a Windows path become a tab and "
                "a line break. Write the path without quotes or in single quotes"
            )
        return value

    @field_validator("storage_dir")
    @classmethod
    def _absolute_storage(cls, value: Path) -> Path:
        return value if value.is_absolute() else BACKEND_DIR / value

    @property
    def vision_configured(self) -> bool:
        return bool(self.azure_foundry_endpoint and self.azure_foundry_api_key)

    @property
    def azure_base_url(self) -> str:
        """The v1 base URL, whatever form of the endpoint was pasted from the Azure portal.

        The portal shows several: the resource URL, the project URL (``/api/projects/...``) and full
        "target URIs" with an api-version. They all share the host, and the v1 API lives at one path.
        """
        raw = (self.azure_foundry_endpoint or "").strip()
        parts = urlsplit(raw if "://" in raw else f"https://{raw}")
        return f"{parts.scheme}://{parts.netloc}/openai/v1/"


@lru_cache
def get_settings() -> Settings:
    return Settings()
