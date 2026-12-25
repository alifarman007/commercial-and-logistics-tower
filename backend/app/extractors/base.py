"""What every extractor receives and returns.

An extractor is a function ``extract(ctx) -> Iterator[PageResult]``. It is deterministic, makes no
network calls, and runs in a child process, so everything it yields must be picklable and every
picture it produces must already be a file inside ``ctx.work_dir``.
"""

from collections.abc import Callable, Iterator
from dataclasses import dataclass
from pathlib import Path
from typing import Literal

from pydantic import BaseModel

from app.schemas.layout import BBox, PageLayout

OcrMode = Literal["auto", "vision"]


@dataclass(frozen=True)
class ExtractContext:
    source: Path
    """The uploaded file. Never trust its name or its content."""
    work_dir: Path
    """Directory owned by this document. Write pictures below it."""
    mode: OcrMode = "auto"
    """'vision' sends every page that can be rendered to the AI model, even with a text layer."""
    max_pages: int = 200
    vision_dpi: int = 300
    preview_dpi: int = 144
    soffice_path: str | None = None
    office_timeout: int = 120
    temp_dir: Path | None = None
    """For programs that fail on the long paths below work_dir. The caller removes it, whatever happens."""


class ImageFile(BaseModel):
    """A picture on disk. ``path`` is relative to ``ctx.work_dir`` with forward slashes."""

    path: str
    mime_type: str
    width: int
    height: int


class AssetFile(ImageFile):
    """A picture used by an ``ImageElement``; ``id`` is a random uuid4 hex string."""

    id: str


class VisionRegion(BaseModel):
    """An embedded picture that probably contains text the file does not expose.

    The pipeline reads it with the AI model and, when it finds text, replaces the image element
    ``element_id`` with what it read.
    """

    element_id: str
    asset_id: str
    bbox: BBox


class PageProblem(BaseModel):
    """Why one page of an otherwise readable file could not be read. The user sees the message."""

    code: str
    message: str


class PageResult(BaseModel):
    layout: PageLayout
    """Complete for native pages. For ``needs_vision`` pages only the page geometry is set. ``text`` may
    be left empty; then it is derived from the elements."""
    total_pages: int
    needs_vision: bool = False
    vision_reason: str | None = None
    """Short reason code, e.g. 'scanned', 'broken_text_layer', 'complex_script', 'forced'."""
    image: ImageFile | None = None
    """Upright picture of the whole page: input for the AI model and the side-by-side view."""
    assets: list[AssetFile] = []
    regions: list[VisionRegion] = []
    error: PageProblem | None = None
    """Set when this page could not be read. The layout then only gives its number and size."""


Extractor = Callable[[ExtractContext], Iterator[PageResult]]
