"""Finds out what a file really is and reads it. The name of an upload says nothing."""

import re
from pathlib import Path
from zipfile import BadZipFile, ZipFile

from app.extractors.spreadsheet.delimited import read_delimited
from app.extractors.spreadsheet.encoding import decode
from app.extractors.spreadsheet.errors import damaged, empty_document, password_protected
from app.extractors.spreadsheet.markup import read_html, read_mhtml
from app.extractors.spreadsheet.model import Workbook
from app.extractors.spreadsheet.paging import MAX_PAGE_CELLS
from app.extractors.spreadsheet.spreadsheetml import read_spreadsheetml
from app.extractors.spreadsheet.xls import read_xls
from app.extractors.spreadsheet.xlsx import read_xlsx

_COMPOUND_FILE = b"\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1"
_BARE_BIFF = (
    b"\x09\x00\x04\x00",
    b"\x09\x02\x06\x00",
    b"\x09\x04\x06\x00",
    b"\x09\x08\x10\x00",
    b"\x09\x08\x08\x00",
)
"""First bytes of very old .xls files, which are not wrapped in a compound file."""
_MHTML = re.compile(r"^(?:[\w-]+:.*\r?\n(?:[ \t].*\r?\n)*)*?(?:mime-version|content-type):", re.IGNORECASE)
_HTML = re.compile(r"<(?:!doctype\s+html|html|head|body|table|meta|style|tr|td)\b", re.IGNORECASE)


def read_workbook(path: Path, max_pages: int) -> Workbook:
    """Read any supported spreadsheet, deciding by its content."""
    max_cells = max_pages * MAX_PAGE_CELLS
    with path.open("rb") as file:
        head = file.read(8192)
    if not head.strip(b"\x00 \t\r\n"):
        raise empty_document()
    if head.startswith(b"PK"):
        _check_office_file(path)
        return read_xlsx(path, max_cells, max_pages)
    if head.startswith(_COMPOUND_FILE):
        data = path.read_bytes()
        if _stream_name("EncryptedPackage") in data and _stream_name("Workbook") not in data:
            raise password_protected()
        return read_xls(path, max_cells, max_pages)
    if head.startswith(_BARE_BIFF):
        return read_xls(path, max_cells, max_pages)
    start = decode(head).lstrip("\ufeff \t\r\n")
    if "urn:schemas-microsoft-com:office:spreadsheet" in start and start.startswith("<?xml"):
        return read_spreadsheetml(path, max_cells, max_pages)
    if _MHTML.match(start) and "multipart/" in start.lower():
        return read_mhtml(path, max_cells, max_pages)
    if start.startswith("<") and _HTML.search(start):
        return read_html(path, max_cells, max_pages)
    return read_delimited(path, max_cells, max_pages)


def _stream_name(name: str) -> bytes:
    """How the directory of a compound file spells the name of one of its streams."""
    return name.encode("utf-16-le") + b"\x00\x00"


def _check_office_file(path: Path) -> None:
    """Name the ZIP files that are not .xlsx, so that the person knows what to do."""
    try:
        with ZipFile(path) as archive:
            names = set(archive.namelist())
    except (BadZipFile, OSError) as error:
        raise damaged() from error
    if "xl/workbook.bin" in names:
        raise damaged("Excel binary workbooks (.xlsb) are not supported. Save the file as .xlsx and retry.")
    if "content.xml" in names and "mimetype" in names:
        raise damaged("OpenDocument spreadsheets are not supported. Save the file as .xlsx and retry.")
