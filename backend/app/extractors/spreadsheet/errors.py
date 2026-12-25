"""Failures of a whole file, in words for the person who uploaded it."""

from app.core.errors import ExtractionError


def damaged(message: str | None = None) -> ExtractionError:
    return ExtractionError(
        "damaged_file",
        message
        or "This spreadsheet is damaged and cannot be opened. Open it in Excel, save it again and retry.",
    )


def password_protected() -> ExtractionError:
    return ExtractionError(
        "password_protected",
        "This spreadsheet is protected with a password. Remove the password in Excel and upload it again.",
    )


def too_many_pages(max_pages: int) -> ExtractionError:
    return ExtractionError(
        "too_many_pages",
        f"This spreadsheet would need more than {max_pages} pages. "
        "Split it into smaller files, or delete the sheets and rows you do not need, and upload it again.",
    )


def empty_document() -> ExtractionError:
    return ExtractionError("empty_document", "This file is empty.")
