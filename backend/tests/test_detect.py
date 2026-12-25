"""Recognising uploads by their content."""

import io
import struct
import zipfile
from pathlib import Path

import pytest
import xlwt
from PIL import Image

from app.core.errors import ExtractionError, UnsupportedFileError
from app.extractors import detect as detect_module
from app.extractors.detect import EXCEL_XML, SUPPORTED_EXTENSIONS, FileType, detect

_ODF = "application/vnd.oasis.opendocument."


def _detect(tmp_path: Path, data: bytes, name: str) -> FileType:
    path = tmp_path / "upload"
    path.write_bytes(data)
    return detect(path, name)


def _zip(parts: dict[str, bytes | str]) -> bytes:
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w", zipfile.ZIP_DEFLATED) as archive:
        for name, data in parts.items():
            archive.writestr(name, data)
    return buffer.getvalue()


def _ooxml(content_type: str) -> bytes:
    override = f'<Types><Override PartName="/main.xml" ContentType="application/{content_type}"/></Types>'
    return _zip({"[Content_Types].xml": override, "main.xml": "<x/>"})


def _ole(streams: dict[str, bytes], nested: tuple[str, ...] = ()) -> bytes:
    """A compound file: sector 0 is the allocation table, then the directory, then the streams."""

    def entry(name: str, kind: int, right: int, child: int, start: int, size: int) -> bytes:
        raw = name.encode("utf-16-le")
        head = raw.ljust(64, b"\0") + struct.pack("<HBB", len(raw) + 2 if name else 0, kind, 1)
        return (
            head + struct.pack("<3I", 0xFFFFFFFF, right, child) + bytes(36) + struct.pack("<IQ", start, size)
        )

    none = 0xFFFFFFFF
    names = list(streams)
    count = 1 + len(names) + len(nested)
    directory_sectors = (count + 3) // 4
    entries = [entry("Root Entry", 5, none, 1, 0xFFFFFFFE, 0)]
    body, start = b"", 1 + directory_sectors
    for index, name in enumerate(names, start=1):
        data = streams[name].ljust(4096, b"\0")
        right = index + 1 if index < len(names) else none
        child = len(names) + 1 if nested and index == 1 else none
        entries.append(entry(name, 2, right, child, start + len(body) // 512, len(data)))
        body += data
    entries += [entry(name, 2, none, none, 0, 0) for name in nested]
    entries += [entry("", 0, none, none, 0, 0)] * (directory_sectors * 4 - count)
    chain = [0xFFFFFFFD, *range(2, directory_sectors + 1), 0xFFFFFFFE]
    table = struct.pack("<128I", *chain, *[none] * (128 - len(chain)))
    header = b"\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1" + bytes(16) + struct.pack("<HHHHH", 0x3E, 3, 0xFFFE, 9, 6)
    header = header.ljust(44, b"\0") + struct.pack("<IIIIIIII", 1, 1, 0, 4096, 0xFFFFFFFE, 0, 0xFFFFFFFE, 0)
    header += struct.pack("<109I", 0, *[none] * 108)
    return header + table + b"".join(entries) + body


@pytest.mark.parametrize(
    ("format_name", "extension"),
    [
        ("PNG", ".png"),
        ("JPEG", ".jpg"),
        ("WEBP", ".webp"),
        ("GIF", ".gif"),
        ("BMP", ".bmp"),
        ("TIFF", ".tiff"),
        ("AVIF", ".avif"),
        ("JPEG2000", ".jp2"),
        ("HEIF", ".heic"),
    ],
)
def test_pictures_are_recognised_whatever_their_name(tmp_path, format_name, extension):
    import app.extractors.image  # noqa: F401 - registers the HEIF writer

    buffer = io.BytesIO()
    Image.new("RGB", (64, 64), "red").save(buffer, format_name)
    found = _detect(tmp_path, buffer.getvalue(), "invoice.pdf")
    assert (found.kind, found.extension) == ("image", extension)


def test_pdf_header_may_follow_junk(tmp_path):
    assert _detect(tmp_path, b"\x1b%-12345X@PJL\r\n" * 5 + b"%PDF-1.7\n", "scan").kind == "pdf"
    assert _detect(tmp_path, b"How to spot a PDF: it starts with %PDF-1.7", "note.txt").extension == ".txt"
    assert _detect(tmp_path, b"file,head\na.pdf,%PDF-1.4\n", "list.csv").extension == ".csv"
    assert _detect(tmp_path, b"{\\rtf1 %PDF-1.4}", "note.rtf").extension == ".rtf"


@pytest.mark.parametrize(
    ("content_type", "kind", "extension"),
    [
        (
            "vnd.openxmlformats-officedocument.spreadsheetml.sheet.main+xml",
            "spreadsheet",
            ".xlsx",
        ),
        ("vnd.ms-excel.sheet.macroEnabled.main+xml", "spreadsheet", ".xlsm"),
        ("vnd.ms-excel.sheet.binary.macroEnabled.main", "spreadsheet", ".xlsb"),
        ("vnd.openxmlformats-officedocument.wordprocessingml.document.main+xml", "word", ".docx"),
        ("vnd.ms-word.template.macroEnabledTemplate.main+xml", "word", ".dotm"),
        ("vnd.openxmlformats-officedocument.presentationml.slideshow.main+xml", "presentation", ".ppsx"),
    ],
)
def test_office_files_are_told_apart_by_content(tmp_path, content_type, kind, extension):
    found = _detect(tmp_path, _ooxml(content_type), "wrong.zip")
    assert (found.kind, found.extension) == (kind, extension)


def test_open_document_files(tmp_path):
    for subtype, extension in (("spreadsheet", ".ods"), ("text", ".odt"), ("presentation", ".odp")):
        assert _detect(tmp_path, _zip({"mimetype": _ODF + subtype}), "x").extension == extension
    protected = {"mimetype": _ODF + "text", "META-INF/manifest.xml": "<manifest:encryption-data/>"}
    with pytest.raises(ExtractionError) as error:
        _detect(tmp_path, _zip(protected), "x.odt")
    assert error.value.code == "password_protected"


def test_old_office_files_are_told_apart_by_their_streams(tmp_path):
    assert _detect(tmp_path, _ole({"Workbook": b""}), "x.doc").extension == ".xls"
    assert _detect(tmp_path, _ole({"WORKBOOK": b""}), "x.xls").extension == ".xls"  # case does not count
    assert _detect(tmp_path, _ole({"PowerPoint Document": b""}), "x").extension == ".ppt"
    # A Word file with an embedded sheet has a "Workbook" too, but not at the top level.
    assert _detect(tmp_path, _ole({"WordDocument": b""}, nested=("Workbook",)), "x").extension == ".doc"
    with pytest.raises(UnsupportedFileError):
        _detect(tmp_path, _ole({"__properties_version1.0": b""}), "mail.msg")

    workbook = xlwt.Workbook()
    workbook.add_sheet("Rates").write(0, 0, "Port")
    buffer = io.BytesIO()
    workbook.save(buffer)
    assert _detect(tmp_path, buffer.getvalue(), "x").extension == ".xls"


@pytest.mark.parametrize(
    "streams",
    [
        {"EncryptedPackage": b"", "EncryptionInfo": b""},
        {"WordDocument": bytes(11) + b"\x01"},
        {"PowerPoint Document": b"", "Current User": bytes(12) + b"\xdf\xc4\xd1\xf3"},
    ],
)
def test_password_protected_office_files(tmp_path, streams):
    with pytest.raises(ExtractionError) as error:
        _detect(tmp_path, _ole(streams), "x.docx")
    assert error.value.code == "password_protected"


_HTML_TABLE = b"<html><body><table><tr><td>Port</td></tr></table></body></html>"
_MHTML = b"MIME-Version: 1.0\r\nContent-Type: multipart/related; boundary=x\r\n\r\n--x\r\n"


@pytest.mark.parametrize(
    ("data", "name", "extension"),
    [
        (_HTML_TABLE, "export.xls", ".xls"),
        (b"\xef\xbb\xbf  <!-- made by ERP --><table><tr><td>1", "export.XLS", ".xls"),
        (b"<center><b>Rates</b></center><table><tr><td>1", "export.xls", ".xls"),
        (_MHTML, "export.xls", ".xls"),
        (b"Port\tRate\nDhaka\t12\n", "export.xls", ".tsv"),
        (b"Port,Rate\nDhaka,12\n", "rates.csv", ".csv"),
        ("Port\tRate\n".encode("utf-16"), "rates.tsv", ".tsv"),
        (b"Port,Rate\nM\xfcnchen,12\n", "rates.csv", ".csv"),
    ],
)
def test_tables_written_as_text(tmp_path, data, name, extension):
    found = _detect(tmp_path, data, name)
    assert (found.kind, found.extension) == ("spreadsheet", extension)


def test_excel_2003_xml(tmp_path):
    data = b'<?xml version="1.0"?><?mso-application progid="Excel.Sheet"?>\n<Workbook xmlns="urn:schemas-microsoft-com:office:spreadsheet"/>'
    assert _detect(tmp_path, data, "sap.xls") == EXCEL_XML


@pytest.mark.parametrize(
    ("data", "name", "extension"),
    [
        ("চালান নম্বর ১০৪২".encode(), "note.txt", ".txt"),
        ("চালান নম্বর ১০৪২".encode()[:-1], "note.txt", ".txt"),
        ("চালান".encode() + b"\xff" + "নম্বর".encode(), "note.txt", ".txt"),
        ("Total: 45 €".encode("cp1252"), "note.txt", ".txt"),
        (b'<div align="center">Logo</div>\n# Title', "readme.md", ".md"),
        (b"a: 1\n", "config.yml", ".yaml"),
        (b"<?xml version='1.0'?><order/>", "order", ".xml"),
        (b"UNB+UNOA:1'", "message.edi", ".txt"),
        (b"MZ-2024 container list", "list", ".txt"),
        (b"{\\rtf1 hello}", "x.doc", ".rtf"),
    ],
)
def test_text_files(tmp_path, data, name, extension):
    assert _detect(tmp_path, data, name).extension == extension


@pytest.mark.parametrize(
    ("data", "name"),
    [
        (_HTML_TABLE, "page.html"),
        (_MHTML, "mail.eml"),
        (b'<?xml version="1.0"?><svg xmlns="http://www.w3.org/2000/svg"/>', "logo.svg"),
        (b"MZ\x90\x00\x03\x00\x00\x00", "invoice.pdf"),
        (b"\x00\x00\x00\x20ftypisom" + bytes(100), "clip.mp4"),
        (b"ID3\x04\x00\x00" + bytes(100), "song.mp3"),
        (b"%!PS-Adobe-3.0\n", "drawing.eps"),
        (_zip({"a.txt": "a"}), "files.zip"),
        (bytes(range(256)) * 4, "unknown.bin"),
    ],
)
def test_other_files_are_refused_with_a_helpful_message(tmp_path, data, name):
    with pytest.raises(UnsupportedFileError) as error:
        _detect(tmp_path, data, name)
    assert error.value.code == "unsupported_file_type"
    assert "PDF" in error.value.message


def test_empty_and_damaged_files(tmp_path):
    docx = _ooxml("vnd.openxmlformats-officedocument.wordprocessingml.document.main+xml")
    for data, name, code in (
        (b"", "x.pdf", "empty_file"),
        (docx[: len(docx) // 2], "x.docx", "damaged_file"),
        (_ole({"Workbook": b""})[:700], "x.xls", "damaged_file"),
        (bytes(5000), "x.pdf", "damaged_file"),
    ):
        with pytest.raises(ExtractionError) as error:
            _detect(tmp_path, data, name)
        assert error.value.code == code, name


def test_zip_bombs_are_refused(tmp_path, monkeypatch):
    ratio_bomb = _zip({"[Content_Types].xml": "x", "sheet.xml": bytes(51 << 20)})
    with pytest.raises(ExtractionError) as error:
        _detect(tmp_path, ratio_bomb, "x.xlsx")
    assert error.value.code == "file_too_complex"

    many_entries = _zip({f"{n}.xml": b"" for n in range(50)})
    for limit, value in (("_MAX_ZIP_ENTRIES", 49), ("_MAX_ZIP_DIRECTORY", 1000)):
        with monkeypatch.context() as patch, pytest.raises(ExtractionError) as error:
            patch.setattr(detect_module, limit, value)
            _detect(tmp_path, many_entries, "x.xlsx")
        assert error.value.code == "file_too_complex"


def test_zip64_directory_size_cannot_be_hidden(tmp_path, monkeypatch):
    """zipfile believes the ZIP64 record, so a harmless size in the ordinary record proves nothing."""
    monkeypatch.setattr(zipfile, "ZIP_FILECOUNT_LIMIT", 10)
    data = bytearray(_zip({f"{n}.xml": b"" for n in range(50)}))
    end = data.rindex(b"PK\x05\x06")
    assert data[end - 20 : end - 16] == b"PK\x06\x07"
    data[end + 12 : end + 16] = struct.pack("<I", 10)
    monkeypatch.setattr(detect_module, "_MAX_ZIP_DIRECTORY", 1000)
    monkeypatch.setattr(detect_module.zipfile, "ZipFile", None)  # must not be reached
    with pytest.raises(ExtractionError) as error:
        _detect(tmp_path, bytes(data), "x.xlsx")
    assert error.value.code == "file_too_complex"


def test_supported_extensions_are_complete():
    assert SUPPORTED_EXTENSIONS[".jpeg"] == SUPPORTED_EXTENSIONS[".jpg"] == "JPEG image"
    assert {".pdf", ".heif", ".tif", ".xlsb", ".doc", ".odp", ".yml"} <= SUPPORTED_EXTENSIONS.keys()
