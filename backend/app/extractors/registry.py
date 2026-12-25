"""Which extractor reads which type of file.

Extractors are imported when they are needed: they pull in large libraries, and every document is
read in a fresh process that should start quickly.
"""

from app.extractors.base import Extractor
from app.extractors.detect import FileType

# Spreadsheets that our own reader does not understand; an office program turns them into .xlsx.
_CONVERTED_SPREADSHEETS = {".xlsb", ".ods"}


def get_extractor(file_type: FileType) -> Extractor:
    """Return the function that reads this type of file."""
    if file_type.kind == "pdf":
        from app.extractors.pdf import extract
    elif file_type.kind == "image":
        from app.extractors.image import extract
    elif file_type.kind == "text":
        from app.extractors.textfile import extract
    elif file_type.kind in ("word", "presentation"):
        from app.extractors.office import extract
    elif file_type.extension in _CONVERTED_SPREADSHEETS:
        from app.extractors.office import convert_to_xlsx as extract
    else:
        from app.extractors.spreadsheet import extract
    return extract
