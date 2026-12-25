"""Find out what an uploaded file really is.

The content decides; the file name only breaks ties between formats that look the same from the
inside (a comma-separated file and a plain note are both just text). Browsers, mail programs and
ERP systems mislabel files all the time, and a name proves nothing about an untrusted upload.
"""

import codecs
import re
import struct
import zipfile
import zlib
from collections.abc import Iterator, Mapping
from dataclasses import dataclass
from pathlib import Path
from typing import BinaryIO, Literal

from app.core.errors import ExtractionError, UnsupportedFileError
from app.extractors.textfile import bom_encoding, guess_legacy_encoding

FileKind = Literal["pdf", "image", "spreadsheet", "word", "presentation", "text"]


@dataclass(frozen=True)
class FileType:
    kind: FileKind
    extension: str
    """Canonical extension: lower case, with the dot."""
    mime_type: str
    label: str
    """Name for people, e.g. 'Excel workbook'."""


_OOXML = "application/vnd.openxmlformats-officedocument."
_ODF = "application/vnd.oasis.opendocument."

_TYPES: dict[str, FileType] = {
    extension: FileType(kind, extension, mime_type, label)
    for kind, extension, mime_type, label in (
        ("pdf", ".pdf", "application/pdf", "PDF document"),
        ("image", ".png", "image/png", "PNG image"),
        ("image", ".jpg", "image/jpeg", "JPEG image"),
        ("image", ".webp", "image/webp", "WebP image"),
        ("image", ".gif", "image/gif", "GIF image"),
        ("image", ".bmp", "image/bmp", "BMP image"),
        ("image", ".tiff", "image/tiff", "TIFF image"),
        ("image", ".heic", "image/heic", "HEIC image"),
        ("image", ".avif", "image/avif", "AVIF image"),
        ("image", ".jp2", "image/jp2", "JPEG 2000 image"),
        ("spreadsheet", ".xlsx", _OOXML + "spreadsheetml.sheet", "Excel workbook"),
        ("spreadsheet", ".xlsm", "application/vnd.ms-excel.sheet.macroEnabled.12", "Excel workbook"),
        ("spreadsheet", ".xltx", _OOXML + "spreadsheetml.template", "Excel template"),
        ("spreadsheet", ".xltm", "application/vnd.ms-excel.template.macroEnabled.12", "Excel template"),
        ("spreadsheet", ".xlsb", "application/vnd.ms-excel.sheet.binary.macroEnabled.12", "Excel workbook"),
        ("spreadsheet", ".xls", "application/vnd.ms-excel", "Excel workbook"),
        ("spreadsheet", ".ods", _ODF + "spreadsheet", "OpenDocument spreadsheet"),
        ("spreadsheet", ".csv", "text/csv", "CSV table"),
        ("spreadsheet", ".tsv", "text/tab-separated-values", "TSV table"),
        ("word", ".docx", _OOXML + "wordprocessingml.document", "Word document"),
        ("word", ".docm", "application/vnd.ms-word.document.macroEnabled.12", "Word document"),
        ("word", ".dotx", _OOXML + "wordprocessingml.template", "Word template"),
        ("word", ".dotm", "application/vnd.ms-word.template.macroEnabled.12", "Word template"),
        ("word", ".doc", "application/msword", "Word document"),
        ("word", ".odt", _ODF + "text", "OpenDocument text"),
        ("word", ".rtf", "application/rtf", "Rich text document"),
        ("presentation", ".pptx", _OOXML + "presentationml.presentation", "PowerPoint presentation"),
        (
            "presentation",
            ".pptm",
            "application/vnd.ms-powerpoint.presentation.macroEnabled.12",
            "PowerPoint presentation",
        ),
        ("presentation", ".ppsx", _OOXML + "presentationml.slideshow", "PowerPoint show"),
        (
            "presentation",
            ".ppsm",
            "application/vnd.ms-powerpoint.slideshow.macroEnabled.12",
            "PowerPoint show",
        ),
        ("presentation", ".potx", _OOXML + "presentationml.template", "PowerPoint template"),
        (
            "presentation",
            ".potm",
            "application/vnd.ms-powerpoint.template.macroEnabled.12",
            "PowerPoint template",
        ),
        ("presentation", ".ppt", "application/vnd.ms-powerpoint", "PowerPoint presentation"),
        ("presentation", ".pps", "application/vnd.ms-powerpoint", "PowerPoint show"),
        ("presentation", ".odp", _ODF + "presentation", "OpenDocument presentation"),
        ("text", ".txt", "text/plain", "Text file"),
        ("text", ".log", "text/plain", "Log file"),
        ("text", ".md", "text/markdown", "Markdown file"),
        ("text", ".json", "application/json", "JSON file"),
        ("text", ".xml", "application/xml", "XML file"),
        ("text", ".yaml", "application/yaml", "YAML file"),
    )
}

# Excel 2003 can save a workbook as one XML file, which only its content tells from other XML.
EXCEL_XML = FileType("spreadsheet", ".xml", "application/xml", "Excel 2003 XML workbook")

_ALIASES = {
    ".jpeg": ".jpg",
    ".jpe": ".jpg",
    ".jfif": ".jpg",
    ".tif": ".tiff",
    ".heif": ".heic",
    ".j2k": ".jp2",
    ".jpx": ".jp2",
    ".tab": ".tsv",
    ".markdown": ".md",
    ".yml": ".yaml",
}

SUPPORTED_EXTENSIONS: Mapping[str, str] = {extension: t.label for extension, t in _TYPES.items()} | {
    alias: _TYPES[extension].label for alias, extension in _ALIASES.items()
}

_HEAD_SIZE = 4096
_CHUNK_SIZE = 1 << 20

_ZIP_MAGIC = (b"PK\x03\x04", b"PK\x05\x06")
_OLE_MAGIC = b"\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1"

# Checked only to give the right message: these are healthy files of a kind we do not read, not
# damaged documents.
_FOREIGN_MAGIC = (
    b"MZ",
    b"\x7fELF",
    b"\xcf\xfa\xed\xfe",
    b"Rar!",
    b"7z\xbc\xaf\x27\x1c",
    b"\x1f\x8b",
    b"BZh",
    b"\xfd7zXZ",
    b"\x28\xb5\x2f\xfd",
    b"ID3",
    b"\xff\xfb",
    b"OggS",
    b"fLaC",
    b"RIFF",
    b"\x1aE\xdf\xa3",
    b"\x00\x00\x01\xba",
    b"SQLite format 3",
    b"8BPS",
)

_MAX_ZIP_DIRECTORY = 8 << 20
_MAX_ZIP_ENTRIES = 20_000
_MAX_ZIP_TOTAL = 1 << 30
_LARGE_ZIP_ENTRY = 50 << 20
_MAX_ZIP_RATIO = 200


def detect(path: Path, filename: str) -> FileType:
    """Return the type of the file at ``path``, which the user called ``filename``.

    Raises UnsupportedFileError for a kind of file we do not read, and ExtractionError for one we
    would read if it were not empty, damaged, password protected or a decompression bomb.
    """
    hint = _name_hint(filename)
    size = path.stat().st_size
    if size == 0:
        raise ExtractionError("empty_file", "The file is empty.")
    with path.open("rb") as file:
        head = file.read(_HEAD_SIZE)
        if head.startswith(_ZIP_MAGIC):
            return _detect_zip(file, head, size, hint)
        if head.startswith(_OLE_MAGIC):
            return _detect_ole(file, size, hint)
        found = _detect_image(head) or _detect_other_binary(head) or _detect_pdf(head, hint)
        if found:
            return _TYPES[found]
        file.seek(0)
        if encoding := _text_encoding(file):
            return _detect_text(head.decode(encoding, errors="replace"), hint)
    if head.startswith(_FOREIGN_MAGIC) or head[4:8] == b"ftyp" or hint not in _TYPES:
        raise _unsupported()
    raise _damaged(hint)


def _name_hint(filename: str) -> str:
    """Canonical extension in the file name, or whatever follows its last dot."""
    _, dot, extension = filename.strip().rstrip(".").rpartition(".")
    extension = dot + extension.lower()
    return _ALIASES.get(extension, extension)


def _unsupported(what: str = "This type of file is not supported.") -> UnsupportedFileError:
    return UnsupportedFileError(
        "unsupported_file_type",
        f"{what} Supported are PDF, pictures (PNG, JPEG, WebP, GIF, BMP, TIFF, HEIC, AVIF, JPEG 2000), "
        "Excel and other spreadsheets (XLSX, XLS, XLSB, ODS, CSV, TSV), Word documents (DOCX, DOC, ODT, "
        "RTF), PowerPoint presentations (PPTX, PPT, ODP) and text files (TXT, LOG, MD, JSON, XML, YAML).",
    )


def _damaged(extension: str) -> ExtractionError:
    label = _TYPES[extension].label if extension in _TYPES else "document"
    return ExtractionError(
        "damaged_file", f"The file is damaged or incomplete: it cannot be opened as a {label}."
    )


def _password_protected() -> ExtractionError:
    return ExtractionError(
        "password_protected",
        "The file is protected with a password. Remove the password and upload it again.",
    )


# --- Pictures, PDF and other single-magic formats -------------------------------------------------


def _detect_image(head: bytes) -> str | None:
    for magic, extension in (
        (b"\x89PNG\r\n\x1a\n", ".png"),
        (b"\xff\xd8\xff", ".jpg"),
        (b"GIF87a", ".gif"),
        (b"GIF89a", ".gif"),
        (b"II*\x00", ".tiff"),
        (b"MM\x00*", ".tiff"),
        (b"II+\x00", ".tiff"),
        (b"MM\x00+", ".tiff"),
        (b"\x00\x00\x00\x0cjP  \r\n\x87\n", ".jp2"),
        (b"\xff\x4f\xff\x51", ".jp2"),
    ):
        if head.startswith(magic):
            return extension
    if head[:4] == b"RIFF" and head[8:12] == b"WEBP":
        return ".webp"
    # "BM" alone could begin a text, so the size of the header that follows is checked too.
    if head[:2] == b"BM" and head[14:18] in {n.to_bytes(4, "little") for n in (12, 40, 52, 56, 64, 108, 124)}:
        return ".bmp"
    if head[4:8] == b"ftyp":
        return _detect_heif(head)
    return None


def _detect_heif(head: bytes) -> str | None:
    """HEIC and AVIF share a container with MP4 video; the brands in the first box tell them apart."""
    box = head[8 : min(int.from_bytes(head[:4], "big"), len(head))]
    brands = {box[i : i + 4] for i in range(0, len(box), 4)}
    if brands & {b"avif", b"avis"}:
        return ".avif"
    if brands & {b"heic", b"heix", b"heim", b"heis", b"hevc", b"hevx", b"mif1", b"msf1"}:
        return ".heic"
    return None


def _detect_pdf(head: bytes, hint: str) -> str | None:
    """Printers and mail gateways may put junk before the header, so it is searched for.

    A text file may quote the header, so a named text file only counts when it starts with it.
    """
    position = head[:1024].find(b"%PDF-")
    is_named_text = hint in (".csv", ".tsv") or (hint in _TYPES and _TYPES[hint].kind == "text")
    return ".pdf" if position == 0 or (position > 0 and not is_named_text) else None


def _detect_other_binary(head: bytes) -> str | None:
    if head.startswith(b"{\\rtf"):
        return ".rtf"
    # Excel 2 to 5 wrote bare record streams: "beginning of file" record, then its length.
    if (
        head[0:1] == b"\x09"
        and head[1:2] in b"\x00\x02\x04\x08"
        and head[2:4] in (b"\x04\0", b"\x06\0", b"\x08\0", b"\x10\0")
    ):
        return ".xls"
    return None


# --- Zip containers: Office Open XML and OpenDocument ---------------------------------------------

_OOXML_MAIN_PARTS = {
    b"wordprocessingml.document.main+xml": ".docx",
    b"ms-word.document.macroenabled.main+xml": ".docm",
    b"wordprocessingml.template.main+xml": ".dotx",
    b"ms-word.template.macroenabledtemplate.main+xml": ".dotm",
    b"spreadsheetml.sheet.main+xml": ".xlsx",
    b"ms-excel.sheet.macroenabled.main+xml": ".xlsm",
    b"spreadsheetml.template.main+xml": ".xltx",
    b"ms-excel.template.macroenabled.main+xml": ".xltm",
    b"ms-excel.sheet.binary.macroenabled.main": ".xlsb",
    b"presentationml.presentation.main+xml": ".pptx",
    b"ms-powerpoint.presentation.macroenabled.main+xml": ".pptm",
    b"presentationml.slideshow.main+xml": ".ppsx",
    b"ms-powerpoint.slideshow.macroenabled.main+xml": ".ppsm",
    b"presentationml.template.main+xml": ".potx",
    b"ms-powerpoint.template.macroenabled.main+xml": ".potm",
}
_ODF_TYPES = {b"spreadsheet": ".ods", b"text": ".odt", b"presentation": ".odp"}


def _detect_zip(file: BinaryIO, head: bytes, size: int, hint: str) -> FileType:
    is_document = (
        _is_office_zip(hint) or b"[Content_Types].xml" in head or b"mimetypeapplication/vnd.oasis" in head
    )
    try:
        _check_zip_directory(file, size)
        with zipfile.ZipFile(file) as archive:
            _check_zip_bomb(archive)
            extension = _detect_ooxml(archive) or _detect_odf(archive)
    except (zipfile.BadZipFile, zlib.error, struct.error, EOFError, ValueError, NotImplementedError, OSError):
        if is_document:
            raise _damaged(hint) from None
        raise _unsupported("Archives are not supported.") from None
    except RuntimeError:  # zipfile's way of saying that an entry is encrypted
        raise _password_protected() from None
    if extension is None:
        raise _unsupported("Archives are not supported.")
    return _TYPES[extension]


def _is_office_zip(extension: str) -> bool:
    mime_type = _TYPES[extension].mime_type if extension in _TYPES else ""
    return mime_type.startswith((_OOXML, _ODF)) or mime_type.endswith(".12")


def _check_zip_directory(file: BinaryIO, size: int) -> None:
    """Refuse an oversized table of contents before zipfile reads all of it into memory."""
    tail_size = min(size, 65_557 + 76)
    file.seek(size - tail_size)
    tail = file.read(tail_size)
    end = tail.rfind(b"PK\x05\x06")
    if end < 0 or end + 16 > len(tail):
        raise zipfile.BadZipFile
    directory_size = int.from_bytes(tail[end + 12 : end + 16], "little")
    # zipfile believes the ZIP64 record in front whenever there is one, so its size counts.
    zip64_record = tail[max(end - 76, 0) : end]
    if zip64_record.startswith(b"PK\x06\x06") and zip64_record[56:60] == b"PK\x06\x07":
        directory_size = int.from_bytes(zip64_record[40:48], "little")
    if directory_size > _MAX_ZIP_DIRECTORY:
        raise _too_complex()
    file.seek(0)


def _check_zip_bomb(archive: zipfile.ZipFile) -> None:
    entries = archive.infolist()
    if len(entries) > _MAX_ZIP_ENTRIES or sum(e.file_size for e in entries) > _MAX_ZIP_TOTAL:
        raise _too_complex()
    for entry in entries:
        if entry.file_size > _LARGE_ZIP_ENTRY and entry.file_size > _MAX_ZIP_RATIO * entry.compress_size:
            raise _too_complex()


def _too_complex() -> ExtractionError:
    return ExtractionError("file_too_complex", "The file unpacks to far more data than can be processed.")


def _read_entry(archive: zipfile.ZipFile, name: str) -> bytes:
    """Start of an entry, or nothing when it is absent. Names are compared as Office does: any case."""
    for entry in archive.infolist():
        if entry.filename.replace("\\", "/").lstrip("/").lower() == name:
            with archive.open(entry) as stream:
                return stream.read(_CHUNK_SIZE)
    return b""


def _detect_ooxml(archive: zipfile.ZipFile) -> str | None:
    content_types = _read_entry(archive, "[content_types].xml").replace(b"\0", b"").lower()
    return next((ext for part, ext in _OOXML_MAIN_PARTS.items() if part in content_types), None)


def _detect_odf(archive: zipfile.ZipFile) -> str | None:
    manifest = _read_entry(archive, "meta-inf/manifest.xml")
    # Templates ("...text-template") are read like the documents they produce.
    match = re.search(
        rb"application/vnd\.oasis\.opendocument\.(\w+)", _read_entry(archive, "mimetype") or manifest
    )
    extension = _ODF_TYPES.get(match[1]) if match else None
    if extension and b"encryption-data" in manifest:
        raise _password_protected()
    return extension


# --- OLE2 compound files: Office 97-2003 ----------------------------------------------------------

_END_OF_CHAIN = 0xFFFFFFFA  # this value and those above it are markers, not sector numbers
_MAX_DIRECTORY_ENTRIES = 100_000
_ENCRYPTED_PRESENTATION = b"\xdf\xc4\xd1\xf3"


@dataclass(frozen=True)
class _OleEntry:
    name: str
    left: int
    right: int
    child: int
    start_sector: int
    size: int


class _OleReader:
    """Just enough of the compound file format to list the streams at its top level."""

    def __init__(self, file: BinaryIO, size: int) -> None:
        self._file = file
        self._size = size
        header = self._read(0, 512)
        self._shift = int.from_bytes(header[30:32], "little")
        if self._shift not in (9, 12):
            raise ValueError("bad sector size")
        self._directory_start = int.from_bytes(header[48:52], "little")
        self._fat_sectors = self._list_fat_sectors(header)

    def top_level(self) -> dict[str, _OleEntry]:
        """Streams and storages directly below the root.

        Deeper ones are left out: a Word file with an embedded sheet also contains a "Workbook".
        Names are in lower case, because the format does not distinguish case.
        """
        entries = list(self._entries())
        self._root = entries[0]
        found: dict[str, _OleEntry] = {}
        seen: set[int] = set()
        pending = [entries[0].child]
        while pending:
            index = pending.pop()
            if index in seen or index >= len(entries):
                continue
            seen.add(index)
            entry = entries[index]
            found[entry.name.lower()] = entry
            pending += [entry.left, entry.right]
        return found

    def read_start(self, entry: _OleEntry, length: int) -> bytes:
        """First bytes of a stream. Streams below 4 KB are packed together in the root's own stream."""
        if entry.size >= 4096:
            return self._read((entry.start_sector + 1) << self._shift, length)
        position = entry.start_sector * 64
        sector = self._root.start_sector
        for _ in range(position >> self._shift):
            sector = self._next_sector(sector)
        return self._read(((sector + 1) << self._shift) + position % (1 << self._shift), length)

    def _read(self, offset: int, length: int) -> bytes:
        if offset + length > self._size:
            raise ValueError("truncated")
        self._file.seek(offset)
        return self._file.read(length)

    def _list_fat_sectors(self, header: bytes) -> list[int]:
        """Sectors holding the allocation table: 109 in the header, the rest in a linked list."""
        sectors = list(struct.unpack("<109I", header[76:512]))
        following = int.from_bytes(header[68:72], "little")
        per_sector = (1 << self._shift) // 4
        for _ in range(self._size >> self._shift):
            if following >= _END_OF_CHAIN:
                break
            *more, following = struct.unpack(
                f"<{per_sector}I", self._read((following + 1) << self._shift, 1 << self._shift)
            )
            sectors += more
        return sectors

    def _entries(self) -> Iterator[_OleEntry]:
        sector, count = self._directory_start, 0
        while sector < _END_OF_CHAIN and count < _MAX_DIRECTORY_ENTRIES:
            data = self._read((sector + 1) << self._shift, 1 << self._shift)
            for offset in range(0, len(data), 128):
                raw = data[offset : offset + 128]
                name_length = max(0, min(int.from_bytes(raw[64:66], "little"), 64) - 2)
                yield _OleEntry(
                    raw[:name_length].decode("utf-16-le", errors="replace"),
                    *struct.unpack("<III", raw[68:80]),
                    start_sector=int.from_bytes(raw[116:120], "little"),
                    size=int.from_bytes(raw[120:124], "little"),
                )
                count += 1
            sector = self._next_sector(sector)

    def _next_sector(self, sector: int) -> int:
        """Follow the allocation table one step."""
        table, index = divmod(sector, (1 << self._shift) // 4)
        position = ((self._fat_sectors[table] + 1) << self._shift) + 4 * index
        return int.from_bytes(self._read(position, 4), "little")


def _detect_ole(file: BinaryIO, size: int, hint: str) -> FileType:
    try:
        reader = _OleReader(file, size)
        streams = reader.top_level()
        if "encryptedpackage" in streams:
            raise _password_protected()
        if "worddocument" in streams:
            # Bit 8 of the flags in the Word header says that the text is encrypted.
            if reader.read_start(streams["worddocument"], 12)[11] & 0x01:
                raise _password_protected()
            return _TYPES[".doc"]
        if "powerpoint document" in streams:
            user = streams.get("current user")
            if user and reader.read_start(user, 16)[12:] == _ENCRYPTED_PRESENTATION:
                raise _password_protected()
            return _TYPES[".pps" if hint == ".pps" else ".ppt"]
    except (ValueError, IndexError, struct.error):
        raise _damaged(hint) from None
    if "workbook" in streams or "book" in streams:
        return _TYPES[".xls"]
    raise _unsupported()


# --- Text -----------------------------------------------------------------------------------------

_MAX_CONTROL_SHARE = 0.05
_CONTROL_BYTES = bytes(set(range(32)) - set(b"\t\n\v\f\r\x1a\x1b"))


def _text_encoding(file: BinaryIO) -> str | None:
    """Encoding of the file if all of it is text, read piece by piece; None when it is not text."""
    encoding = bom_encoding(file.read(4)) or "utf-8"
    file.seek(0)
    is_wide = encoding in ("utf-16", "utf-32")
    decoder: codecs.IncrementalDecoder | None = codecs.getincrementaldecoder(encoding)()
    size = controls = 0
    while True:
        chunk = file.read(_CHUNK_SIZE)
        if not is_wide:
            if b"\0" in chunk:
                return None
            size += len(chunk)
            controls += len(chunk) - len(chunk.translate(None, _CONTROL_BYTES))
        if decoder:
            try:
                decoder.decode(chunk, final=not chunk)
            except UnicodeDecodeError as error:
                if is_wide:
                    return None
                encoding = guess_legacy_encoding(chunk[max(error.start - 2000, 0) :])
                if encoding is None:
                    return None
                decoder = None
        if not chunk:
            return encoding if controls <= size * _MAX_CONTROL_SHARE else None


def _detect_text(head: str, hint: str) -> FileType:
    """Tell apart the formats that are written as text."""
    start = _skip_xml_prolog(head.lstrip("\ufeff \t\r\n").lower())
    named = _TYPES.get(hint)
    is_named_text = named is not None and named.kind == "text"
    is_named_spreadsheet = named is not None and named.kind == "spreadsheet"
    if "urn:schemas-microsoft-com:office:spreadsheet" in start and re.match(r"<(\w+:)?workbook\b", start):
        return EXCEL_XML
    is_web_page = re.match(r"<(!doctype html|html|head)\b", start) or (
        # Fragments also begin ordinary Markdown and XML files.
        not is_named_text and re.match(r"<(meta|title|body|style|table|tr|td|div|font)\b", start)
    )
    # Before its table an export may start with any tag, such as a centred title.
    is_table_page = is_named_spreadsheet and start.startswith("<") and "<table" in start
    if is_web_page or is_table_page or (not is_named_text and _is_mime_message(start)):
        # Many ERP systems export an HTML table and call it .xls; Excel opens it without a word.
        if is_named_spreadsheet or "office:excel" in start:
            return _TYPES[".xls"]
        raise _unsupported("Web pages and e-mail messages are not supported.")
    if start.startswith(("<svg", "<!doctype svg", "%!ps")):
        raise _unsupported("SVG and PostScript drawings are not supported.")
    if is_named_text or hint in (".csv", ".tsv"):
        return _TYPES[hint]
    if is_named_spreadsheet:
        sample = head[:2000]
        return _TYPES[".tsv" if sample.count("\t") >= max(sample.count(","), 1) else ".csv"]
    return _TYPES[".xml" if head.lstrip("\ufeff \t\r\n").startswith("<?xml") else ".txt"]


def _skip_xml_prolog(text: str) -> str:
    """Drop the XML declaration, processing instructions and comments in front of the first tag."""
    while text.startswith(("<?", "<!--")):
        text = text.partition("-->" if text.startswith("<!--") else "?>")[2].lstrip()
    return text


def _is_mime_message(start: str) -> bool:
    """An e-mail or a web archive (MHTML): both begin with mail headers."""
    headers = start.partition("\n\n")[0] if "\n\n" in start else start.partition("\r\n\r\n")[0]
    names = set(re.findall(r"^([a-z][a-z0-9-]+):", headers, re.M))
    return (
        "mime-version" in names or len(names & {"received", "return-path", "message-id", "delivered-to"}) >= 2
    )
