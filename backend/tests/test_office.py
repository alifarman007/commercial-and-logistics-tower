"""Word, PowerPoint and exotic spreadsheets, converted by an office program.

The conversions at the end need LibreOffice or Microsoft Office and are skipped without them.
"""

import contextlib
import subprocess
import sys
import threading
import zipfile
from pathlib import Path

import pytest

from app.core.errors import ExtractionError
from app.extractors import office
from app.extractors.base import ExtractContext
from app.extractors.detect import EXCEL_XML, FileType, detect
from app.extractors.office import find_soffice

_RELATIONSHIPS = "http://schemas.openxmlformats.org/package/2006/relationships"
_OFFICE = "http://schemas.openxmlformats.org/officeDocument/2006/relationships"
_WORD = "http://schemas.openxmlformats.org/wordprocessingml/2006/main"
_MAIN = "application/vnd.openxmlformats-officedocument.wordprocessingml.document.main+xml"


def _docx(path: Path, body: str = "<w:p><w:r><w:t>Invoice INV-1042</w:t></w:r></w:p>") -> Path:
    """A minimal Word file with one hyperlink and one picture from another server."""
    parts = {
        "[Content_Types].xml": (
            '<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">'
            '<Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/>'
            f'<Override PartName="/word/document.xml" ContentType="{_MAIN}"/></Types>'
        ),
        "_rels/.rels": (
            f'<Relationships xmlns="{_RELATIONSHIPS}"><Relationship Id="r1" '
            f'Type="{_OFFICE}/officeDocument" Target="word/document.xml"/></Relationships>'
        ),
        "word/document.xml": f'<w:document xmlns:w="{_WORD}"><w:body>{body}</w:body></w:document>',
        "word/_rels/document.xml.rels": (
            f'<Relationships xmlns="{_RELATIONSHIPS}">'
            f'<Relationship Id="a" Type="{_OFFICE}/hyperlink" Target="https://example.com/" TargetMode="External"/>'
            f'<Relationship Id="b" Type="{_OFFICE}/image" Target="http://10.0.0.1/x.png" TargetMode="External"/>'
            "</Relationships>"
        ),
    }
    with zipfile.ZipFile(path, "w", zipfile.ZIP_DEFLATED) as archive:
        for name, data in parts.items():
            archive.writestr(name, data)
    return path


def _convert(ctx: ExtractContext, target: office.Target = "pdf") -> bytes:
    with office._converted(ctx, target) as result:
        return result.read_bytes()


def test_remote_parts_are_disconnected(tmp_path):
    source = _docx(tmp_path / "source.docx")
    office._copy_without_remote_parts(source, tmp_path / "copy.docx")
    with zipfile.ZipFile(source) as before, zipfile.ZipFile(tmp_path / "copy.docx") as after:
        assert after.namelist() == before.namelist()
        assert after.read("word/document.xml") == before.read("word/document.xml")
        links = after.read("word/_rels/document.xml.rels").decode()
    assert "10.0.0.1" not in links
    assert "https://example.com/" in links
    assert detect(tmp_path / "copy.docx", "x").extension == ".docx"


def test_copy_of_damaged_and_old_files(tmp_path):
    source = _docx(tmp_path / "source.docx")
    data = bytearray(source.read_bytes())
    part = data.index(b"word/_rels/document.xml.rels") + len("word/_rels/document.xml.rels")
    data[part + 5 : part + 25] = b"\xff" * 20
    (tmp_path / "damaged.docx").write_bytes(data)
    with pytest.raises(ExtractionError) as error:
        office._copy_without_remote_parts(tmp_path / "damaged.docx", tmp_path / "copy")
    assert error.value.code == "damaged_file"

    old = b"\xd0\xcf\x11\xe0" + source.read_bytes()  # an old file with a new one embedded in it
    (tmp_path / "old.ppt").write_bytes(old)
    office._copy_without_remote_parts(tmp_path / "old.ppt", tmp_path / "copy.ppt")
    assert (tmp_path / "copy.ppt").read_bytes() == old


def test_missing_converter_is_explained(tmp_path, monkeypatch):
    monkeypatch.setattr(office, "find_soffice", lambda configured: None)
    monkeypatch.setattr(office, "_is_office_installed", lambda program: False)
    with pytest.raises(ExtractionError) as error:
        _convert(ExtractContext(source=_docx(tmp_path / "x.docx"), work_dir=tmp_path))
    assert error.value.code == "converter_missing"
    assert "LibreOffice" in error.value.message


def test_second_converter_is_tried_after_a_failure_but_not_after_a_timeout(tmp_path, monkeypatch):
    calls = []

    def fail(code):
        def convert(*args):
            calls.append(code)
            raise ExtractionError(code, "no")

        return convert

    def succeed(program, source, target, timeout):
        calls.append(program)
        output = source.parent / "out.pdf"
        output.write_bytes(b"%PDF-1.7")
        return output

    monkeypatch.setattr(office, "find_soffice", lambda configured: Path("soffice"))
    monkeypatch.setattr(office, "_is_office_installed", lambda program: True)
    monkeypatch.setattr(office, "_convert_with_office", succeed)
    ctx = ExtractContext(source=_docx(tmp_path / "x.docx"), work_dir=tmp_path)

    monkeypatch.setattr(office, "_convert_with_libreoffice", fail("conversion_failed"))
    assert _convert(ctx) == b"%PDF-1.7"
    monkeypatch.setattr(office, "_convert_with_libreoffice", fail("conversion_timeout"))
    with pytest.raises(ExtractionError):
        _convert(ctx)
    assert calls == ["conversion_failed", "Word", "conversion_timeout"]


def test_slow_libreoffice_is_stopped(tmp_path, monkeypatch):
    started = []
    real_popen = subprocess.Popen

    def popen(command, **options):
        if command[0] == "soffice":
            process = real_popen([sys.executable, "-c", "import time; time.sleep(60)"], **options)
            started.append(process)
            return process
        return real_popen(command, **options)

    monkeypatch.setattr(office.subprocess, "Popen", popen)
    with pytest.raises(ExtractionError) as error:
        office._convert_with_libreoffice(Path("soffice"), tmp_path / "source.docx", "pdf", 1)
    assert error.value.code == "conversion_timeout"
    assert started[0].poll() is not None


@pytest.mark.parametrize("noted", [True, False])
def test_office_that_hangs_is_stopped_even_before_its_id_is_known(tmp_path, monkeypatch, noted):
    scripts = []

    def powershell(script, timeout, **variables):
        scripts.append(script)
        if len(scripts) == 1:
            Path(variables["OCR_BEFORE"]).write_text("1\n")
            if noted:
                Path(variables["OCR_PROCESS_ID"]).write_text("2\n")
            raise subprocess.TimeoutExpired("powershell", timeout)
        return ""

    monkeypatch.setattr(office, "_powershell", powershell)
    monkeypatch.setattr(office, "_office_lock", contextlib.nullcontext)
    with pytest.raises(ExtractionError) as error:
        office._convert_with_office("Word", tmp_path / "source.docx", "pdf", 1)
    assert error.value.code == "conversion_timeout"
    assert "Stop-Process" in scripts[1] and "WINWORD.EXE" in scripts[1]


def test_copy_is_removed_although_it_is_still_locked_for_a_moment():
    with office._temporary_folder(None) as folder:
        locked = (folder / "source.docx").open("wb")
        threading.Timer(0.6, locked.close).start()
    assert not folder.exists()


def test_configured_libreoffice_wins(tmp_path):
    program = tmp_path / "soffice"
    program.touch()
    assert find_soffice(str(program)) == program
    assert find_soffice(str(tmp_path / "missing")) != tmp_path / "missing"


def test_registry_routes_by_type():
    from app.extractors import image, spreadsheet, textfile
    from app.extractors.registry import get_extractor

    def route(kind, extension):
        return get_extractor(FileType(kind, extension, "", ""))

    assert route("word", ".docx") is route("presentation", ".ppt") is office.extract
    assert route("spreadsheet", ".xlsb") is route("spreadsheet", ".ods") is office.convert_to_xlsx
    assert get_extractor(EXCEL_XML) is route("spreadsheet", ".xls") is spreadsheet.extract
    assert route("image", ".tiff") is image.extract
    assert route("text", ".xml") is textfile.extract


@pytest.mark.skipif(not office._is_office_installed("Word"), reason="Microsoft Word is not installed")
def test_word_converts_a_document(tmp_path, monkeypatch):
    monkeypatch.setattr(office, "find_soffice", lambda configured: None)
    ctx = ExtractContext(source=_docx(tmp_path / "x.docx"), work_dir=tmp_path)
    assert _convert(ctx).startswith(b"%PDF-")


@pytest.mark.skipif(find_soffice(None) is None, reason="LibreOffice is not installed")
def test_libreoffice_converts_a_document(tmp_path, monkeypatch):
    monkeypatch.setattr(office, "_is_office_installed", lambda program: False)
    ctx = ExtractContext(source=_docx(tmp_path / "x.docx"), work_dir=tmp_path)
    assert _convert(ctx).startswith(b"%PDF-")
