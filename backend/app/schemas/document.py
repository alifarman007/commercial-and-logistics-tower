"""What the API returns about documents, and the fields that are sent. The page layout itself is in
``schemas/layout.py``."""

import uuid
from datetime import datetime
from typing import Annotated, Literal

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


class SelectedField(BaseModel):
    """A field exactly as the page shows it. It is sent only while that is still what is stored."""

    page: Annotated[int, Field(ge=1, le=2**31 - 1)]
    id: str
    key: str
    label: str | None
    value: str


class Selection(BaseModel):
    fields: list[SelectedField] = Field(min_length=1)


class SentField(BaseModel):
    page: int
    key: str = Field(
        description="Name that the AI gave the field, e.g. 'invoice_number'. It can appear several times"
    )
    label: str | None = Field(
        description="The name as it is printed. Null when no separate one was found; it can then be part of the value"
    )
    value: str = Field(description="The text as it is printed")
    confidence: float | None = Field(
        description="Null when read directly from the file. Below 0.7 a person should check the value"
    )


class SentFields(BaseModel):
    """The JSON that arrives at SEND_FIELDS_URL."""

    document_id: uuid.UUID
    filename: str
    sent_at: datetime
    fields: list[SentField] = Field(description="In the order of the pages and of the fields on them")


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
