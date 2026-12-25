"""Errors whose code and message are safe to show to the person who uploaded the document."""


def one_line(error: BaseException) -> str:
    """An error for the log. Some errors have no text of their own, so the type is always named."""
    return f"{type(error).__name__}: {error}".splitlines()[0]


class AppError(Exception):
    """An expected failure. ``code`` is stable for clients; ``message`` is for people."""

    status_code = 400

    def __init__(self, code: str, message: str, status_code: int | None = None) -> None:
        super().__init__(message)
        self.code = code
        self.message = message
        if status_code is not None:
            self.status_code = status_code

    def __reduce__(self):  # keeps code and message when crossing a process boundary
        return (type(self), (self.code, self.message, self.status_code))


class NotFoundError(AppError):
    status_code = 404


class ConflictError(AppError):
    status_code = 409


class UnsupportedFileError(AppError):
    status_code = 415


class ExtractionError(AppError):
    """The file was accepted but cannot be read (encrypted, damaged, too many pages, ...)."""

    status_code = 422


class VisionError(AppError):
    """The AI model could not read a page."""

    status_code = 502
