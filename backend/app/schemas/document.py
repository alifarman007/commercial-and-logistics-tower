"""What the API returns about documents. The page layout itself is in ``schemas/layout.py``."""

import uuid
from datetime import datetime
from typing import Literal

from pydantic import BaseModel, Field

from app.extractors.base import OcrMode
from app.schemas.layout import PageLayout

DocumentStatus = Literal["queued", "processing", "completed", "partial", "failed"]
PageStatus = Literal["pending", "completed", "failed"]


class ErrorInfo(BaseModel):
    code: str = Field(description="Stable identifier, e.g. 'password_protected'")
    message: str = Field(description="Explanation that can be shown to the user")


class ErrorResponse(BaseModel):
    error: ErrorInfo


class TokenUsage(BaseModel):
    """AI tokens spent on the current result."""

    input_tokens: int = 0
    cached_input_tokens: int = Field(
        0, description="Part of input_tokens that was billed at the cached price"
    )
    output_tokens: int = 0


class DocumentSummary(BaseModel):
    id: uuid.UUID
    filename: str
    kind: Literal["pdf", "image", "spreadsheet", "word", "presentation", "text"]
    mime_type: str
    size_bytes: int
    ocr_mode: OcrMode
    status: DocumentStatus
    page_count: int | None = Field(description="Null until the file has been opened")
    pages_done: int
    error: ErrorInfo | None
    created_at: datetime
    started_at: datetime | None
    finished_at: datetime | None


class PageSummary(BaseModel):
    page_number: int
    name: str | None = Field(description="Sheet name for spreadsheets")
    status: PageStatus
    has_layout: bool = Field(
        description="True as soon as the page can be shown. This can be before the status is 'completed'."
    )
    source: Literal["native", "vision"]
    width: float
    height: float
    image_url: str | None = Field(description="Picture of the source page; null for spreadsheets and text")
    error: ErrorInfo | None


class DocumentDetail(DocumentSummary):
    pages: list[PageSummary]
    usage: TokenUsage


class DocumentList(BaseModel):
    items: list[DocumentSummary]
    total: int


class PageDetail(PageSummary):
    layout: PageLayout | None


class FileTypeInfo(BaseModel):
    extension: str
    label: str


class UploadRules(BaseModel):
    max_upload_mb: int
    max_pages: int
    file_types: list[FileTypeInfo]


class Health(BaseModel):
    status: Literal["ok", "unavailable"]
    database: bool
    worker: Literal["running", "stopped", "disabled"] = Field(
        description="'stopped': uploads are accepted but nobody reads them. 'disabled': turned off in .env"
    )
    azure_configured: bool = Field(description="False: digital files work, scans and photos cannot be read")
    model: str
