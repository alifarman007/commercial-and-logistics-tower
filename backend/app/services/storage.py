"""Files on disk. Each document owns one directory: the upload, page pictures and cut-out pictures.

Only paths relative to that directory are stored in the database, so the storage directory can be
moved, and names supplied by users are never used as file names.
"""

import logging
import shutil
import time
import uuid
from contextlib import suppress
from pathlib import Path

from app.core.config import get_settings

logger = logging.getLogger(__name__)

# Marks the directory of a deleted document that could not be removed yet. Only marked directories are
# ever cleaned up: one without a database row may simply belong to another database.
_DELETED = "deleted"


def document_dir(document_id: uuid.UUID) -> Path:
    return get_settings().storage_dir / "documents" / str(document_id)


def source_path(document_id: uuid.UUID, extension: str) -> Path:
    return document_dir(document_id) / f"original{extension}"


def resolve(document_id: uuid.UUID, relative: str) -> Path:
    """Absolute path of a stored file; refuses anything outside the document's directory."""
    base = document_dir(document_id).resolve()
    path = (base / relative).resolve()
    if not path.is_relative_to(base):
        raise ValueError(f"path escapes the document directory: {relative!r}")
    return path


def new_upload_path() -> Path:
    """Where an upload is received before it is known to be acceptable."""
    folder = get_settings().storage_dir / "incoming"
    folder.mkdir(parents=True, exist_ok=True)
    return folder / uuid.uuid4().hex


def remove_abandoned_uploads() -> None:
    """Delete uploads that were cut off because the service was killed."""
    folder = get_settings().storage_dir / "incoming"
    for path in folder.iterdir() if folder.exists() else ():
        if time.time() - path.stat().st_mtime > 24 * 3600:
            path.unlink(missing_ok=True)


def delete_document_files(document_id: uuid.UUID) -> None:
    """Delete everything that belongs to a document.

    Windows refuses to delete a file that is open, for example while it is being downloaded. The rest
    is then removed by ``finish_deletions``.
    """
    folder = document_dir(document_id)
    shutil.rmtree(folder, ignore_errors=True)
    if folder.exists():
        logger.warning("files of deleted document %s are in use; they will be removed later", document_id)
        with suppress(OSError):  # the folder went away in this moment after all
            (folder / _DELETED).touch()


def finish_deletions() -> None:
    """Remove what was still in use when its document was deleted."""
    for mark in (get_settings().storage_dir / "documents").glob(f"*/{_DELETED}"):
        shutil.rmtree(mark.parent, ignore_errors=True)
        if mark.parent.exists():
            with suppress(OSError):
                mark.touch()
        else:
            logger.info("removed the remaining files of deleted document %s", mark.parent.name)


def delete_results(document_id: uuid.UUID) -> None:
    """Remove everything that was produced from the upload, but keep the upload."""
    base = document_dir(document_id)
    for child in base.iterdir() if base.exists() else ():
        if child.is_dir():
            shutil.rmtree(child, ignore_errors=True)
        elif not child.name.startswith("original."):
            child.unlink(missing_ok=True)
