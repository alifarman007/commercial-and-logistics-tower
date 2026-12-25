"""Word, PowerPoint and exotic spreadsheets: let an office program convert them, then read the result.

Only an office program lays these documents out the way their author saw them. LibreOffice is
preferred because it is made to run without a screen; Microsoft Office is used when it is all there is.
"""

import logging
import os
import re
import shutil
import subprocess
import sys
import tempfile
import time
import zipfile
import zlib
from collections.abc import Callable, Iterator
from contextlib import contextmanager, suppress
from dataclasses import replace
from pathlib import Path
from typing import Literal
from xml.etree import ElementTree

from app.core.errors import ExtractionError
from app.extractors.base import ExtractContext, PageResult
from app.extractors.detect import FileType, detect

logger = logging.getLogger(__name__)

Target = Literal["pdf", "xlsx"]

TEMP_PREFIX = "ocr-reading-"
"""Start of the names of the temporary directories that belong to one reading of one file."""


def extract(ctx: ExtractContext) -> Iterator[PageResult]:
    """Yield the pages of a Word or PowerPoint file."""
    from app.extractors import pdf

    with _converted(ctx, "pdf") as result:
        yield from pdf.extract(replace(ctx, source=result))


def convert_to_xlsx(ctx: ExtractContext) -> Iterator[PageResult]:
    """Yield the pages of a spreadsheet that only an office program can read, such as .xlsb and .ods."""
    from app.extractors import spreadsheet

    with _converted(ctx, "xlsx") as result:
        yield from spreadsheet.extract(replace(ctx, source=result))


@contextmanager
def _converted(ctx: ExtractContext, target: Target) -> Iterator[Path]:
    """Convert the upload in a temporary directory that lives as long as the result is needed."""
    file_type = detect(ctx.source, ctx.source.name)
    with _temporary_folder(ctx.temp_dir) as folder:
        source = folder / f"source{file_type.extension}"
        _copy_without_remote_parts(ctx.source, source)
        yield _convert(ctx, file_type, source, target)


@contextmanager
def _temporary_folder(parent: Path | None) -> Iterator[Path]:
    """A folder that does not outlive the conversion, because it holds a copy of the document.

    It is not below work_dir: office programs fail on paths longer than 260 characters.
    """
    folder = Path(tempfile.mkdtemp(prefix="ocr-office-", dir=parent))
    try:
        yield folder
    finally:
        _remove(folder)


def _remove(folder: Path) -> None:
    for _ in range(20):
        shutil.rmtree(folder, ignore_errors=True)
        if not folder.exists():
            break
        time.sleep(0.25)  # Windows keeps the files of a stopped program locked for a moment


def clean_up(folder: Path) -> None:
    """Delete the temporary directory of a reading, and stop the program of a conversion cut off in it."""
    for before in folder.rglob("*.before"):
        with _office_lock():  # another conversion that starts now would look like ours
            _stop_office(before.stem, before)
    for note in folder.rglob("process-group"):
        import signal

        with suppress(ProcessLookupError, PermissionError):
            os.killpg(int(note.read_text()), signal.SIGKILL)
    _remove(folder)


def remove_leftovers() -> None:
    """Clean up after readings that were cut off together with the whole service."""
    for folder in Path(tempfile.gettempdir()).glob(f"{TEMP_PREFIX}*"):
        if time.time() - folder.stat().st_mtime > 3 * 3600:
            clean_up(folder)


def _convert(ctx: ExtractContext, file_type: FileType, source: Path, target: Target) -> Path:
    """Try the converters in order of preference."""
    converters: list[Callable[[], Path]] = []
    if soffice := find_soffice(ctx.soffice_path):
        converters.append(lambda: _convert_with_libreoffice(soffice, source, target, ctx.office_timeout))
    program = _OFFICE_PROGRAMS[file_type.kind]
    if _is_office_installed(program):
        converters.append(lambda: _convert_with_office(program, source, target, ctx.office_timeout))
    if not converters:
        raise ExtractionError(
            "converter_missing",
            f"{file_type.label} files need LibreOffice on the server. Ask the administrator to install it.",
        )
    for convert in converters[:-1]:
        try:
            return convert()
        except ExtractionError as error:
            if error.code != "conversion_failed":
                raise
            logger.warning("falling back to the next converter: %s", error.message)
    return converters[-1]()


def _finished(output: Path) -> Path:
    if not output.is_file() or output.stat().st_size == 0:
        raise _conversion_failed()
    return output


def _conversion_failed() -> ExtractionError:
    return ExtractionError(
        "conversion_failed", "The document could not be converted for reading. It may be damaged."
    )


def _conversion_timeout() -> ExtractionError:
    return ExtractionError("conversion_timeout", "Converting the document took too long and was stopped.")


# --- Untrusted content ----------------------------------------------------------------------------

_RELATIONSHIPS = "http://schemas.openxmlformats.org/package/2006/relationships"


def _copy_without_remote_parts(source: Path, copy: Path) -> None:
    """Copy the upload, pointing its links to outside templates, pictures and objects to nowhere.

    Office programs fetch those while opening a file, which would let an upload reach into the
    network of the server. Ordinary hyperlinks are only followed by people, so they stay.
    """
    with source.open("rb") as file:
        is_zip = file.read(2) == b"PK"  # zipfile.is_zipfile also accepts a .ppt with a file inside
    try:
        if is_zip and (replaced := _disconnected_relationships(source)):
            _copy_zip(source, copy, replaced)
        else:
            shutil.copyfile(source, copy)
    except (zipfile.BadZipFile, zlib.error, EOFError, ValueError, NotImplementedError, RuntimeError):
        raise ExtractionError("damaged_file", "The document is damaged or incomplete.") from None


def _disconnected_relationships(source: Path) -> dict[str, bytes]:
    """New content for every relationship part that points outside."""
    with zipfile.ZipFile(source) as archive:
        parts = [entry for entry in archive.infolist() if entry.filename.lower().endswith(".rels")]
        cleaned = {part.filename: _without_remote_targets(archive.read(part)) for part in parts}
    return {name: content for name, content in cleaned.items() if content}


def _copy_zip(source: Path, copy: Path, replaced: dict[str, bytes]) -> None:
    with (
        zipfile.ZipFile(source) as archive,
        zipfile.ZipFile(copy, "w", zipfile.ZIP_DEFLATED) as output,
    ):
        for entry in archive.infolist():
            if entry.filename in replaced:
                output.writestr(entry.filename, replaced[entry.filename])
            else:
                with archive.open(entry) as part, output.open(entry.filename, "w", force_zip64=True) as out:
                    shutil.copyfileobj(part, out)


def _without_remote_targets(rels: bytes) -> bytes | None:
    """The relationship part with outside targets removed, or None when it has none."""
    try:
        root = ElementTree.fromstring(rels)
    except ElementTree.ParseError:
        return None
    remote = [
        item
        for item in root
        if item.get("TargetMode", "").lower() == "external"
        and not item.get("Type", "").endswith("/hyperlink")
    ]
    for item in remote:
        item.set("Target", "file:///unavailable")
    ElementTree.register_namespace("", _RELATIONSHIPS)
    return ElementTree.tostring(root, encoding="UTF-8", xml_declaration=True) if remote else None


# --- LibreOffice ----------------------------------------------------------------------------------

# Settings for the throw-away profile: never run macros, never fetch anything a document links to.
_PROFILE_SETTINGS = """<?xml version="1.0" encoding="UTF-8"?>
<oor:items xmlns:oor="http://openoffice.org/2001/registry" xmlns:xs="http://www.w3.org/2001/XMLSchema" \
xmlns:xsi="http://www.w3.org/2001/XMLSchema-instance">
<item oor:path="/org.openoffice.Office.Common/Security/Scripting">\
<prop oor:name="DisableMacrosExecution" oor:op="fuse"><value>true</value></prop></item>
<item oor:path="/org.openoffice.Office.Common/Security/Scripting">\
<prop oor:name="MacroSecurityLevel" oor:op="fuse"><value>3</value></prop></item>
<item oor:path="/org.openoffice.Office.Common/Security/Scripting">\
<prop oor:name="BlockUntrustedRefererLinks" oor:op="fuse"><value>true</value></prop></item>
</oor:items>
"""


def find_soffice(configured: str | None) -> Path | None:
    """Locate LibreOffice: the configured path, PATH, the usual folders, then the Windows registry."""
    candidates = [configured, shutil.which("soffice"), shutil.which("libreoffice")]
    if sys.platform == "win32":
        candidates += [
            os.path.join(os.environ[variable], "LibreOffice", "program", "soffice.exe")
            for variable in ("ProgramFiles", "ProgramFiles(x86)")
            if variable in os.environ
        ]
        candidates.append(_soffice_from_registry())
    else:
        candidates.append("/Applications/LibreOffice.app/Contents/MacOS/soffice")
        candidates += [
            str(path) for path in sorted(Path("/opt").glob("libreoffice*/program/soffice"), reverse=True)
        ]
    return next((Path(path) for path in candidates if path and Path(path).is_file()), None)


def _soffice_from_registry() -> str | None:
    import winreg

    for key in (r"SOFTWARE\LibreOffice\UNO\InstallPath", r"SOFTWARE\WOW6432Node\LibreOffice\UNO\InstallPath"):
        try:
            return os.path.join(winreg.QueryValue(winreg.HKEY_LOCAL_MACHINE, key), "soffice.exe")
        except OSError:
            continue
    return None


def _convert_with_libreoffice(soffice: Path, source: Path, target: Target, timeout: int) -> Path:
    """Run LibreOffice with a profile of its own, so that conversions can run side by side."""
    folder = source.parent
    settings = folder / "profile" / "user" / "registrymodifications.xcu"
    settings.parent.mkdir(parents=True)
    settings.write_text(_PROFILE_SETTINGS, encoding="utf-8")
    output = folder / "libreoffice" / f"source.{target}"
    command = [
        str(soffice),
        f"-env:UserInstallation={(folder / 'profile').as_uri()}",
        "--headless",
        "--norestore",
        "--nolockcheck",
        "--convert-to",
        target if target == "pdf" else "xlsx:Calc MS Excel 2007 XML",
        "--outdir",
        str(output.parent),
        str(source),
    ]
    process = subprocess.Popen(
        command,
        stdin=subprocess.DEVNULL,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
        creationflags=_NO_WINDOW,
        start_new_session=True,
    )
    if sys.platform != "win32":  # Windows stops it together with us
        (folder / "process-group").write_text(str(process.pid))
    try:
        process.wait(timeout)
    except subprocess.TimeoutExpired:
        raise _conversion_timeout() from None
    finally:
        if process.poll() is None:
            _kill_tree(process)
    return _finished(output)


def _kill_tree(process: subprocess.Popen[bytes]) -> None:
    """Stop a program and its children; soffice is only a launcher for the real one."""
    if sys.platform == "win32":
        subprocess.run(
            ["taskkill", "/F", "/T", "/PID", str(process.pid)],
            capture_output=True,
            creationflags=_NO_WINDOW,
            check=False,
        )
    else:
        import signal

        os.killpg(process.pid, signal.SIGKILL)
    process.wait(10)


# --- Microsoft Office -----------------------------------------------------------------------------

_NO_WINDOW = getattr(subprocess, "CREATE_NO_WINDOW", 0)
_OFFICE_PROGRAMS = {"word": "Word", "presentation": "PowerPoint", "spreadsheet": "Excel"}
_LOCK_WAIT_SECONDS = 600

# The scripts take their paths from environment variables, so that no path can become code. They
# contain no double quotes, which would not survive the Windows command line.
#
# A wrong password makes a protected file fail at once instead of asking a person who is not there.
# Unprotected files ignore it. Excel refuses passwords of more than 15 characters.
_OPEN_AND_SAVE = {
    "Word": """
$app.DisplayAlerts = 0
$document = $app.Documents.Open($env:OCR_SOURCE, $false, $true, $false, $wrong, $wrong, $false, $wrong, $wrong, 0, 0, $false)
$document.ExportAsFixedFormat($env:OCR_OUTPUT, 17, $false, 0, 0, 1, 1, 0, $true, $true, 0, $true, $true, $false)
""",
    "PowerPoint": """
$app.DisplayAlerts = 1
$document = $app.Presentations.Open($env:OCR_SOURCE, -1, 0, 0)
$document.SaveCopyAs($env:OCR_OUTPUT, 32)
""",
    "Excel": """
$app.DisplayAlerts = $false
$app.EnableEvents = $false
$document = $app.Workbooks.Open($env:OCR_SOURCE, 0, $true, $missing, $wrong, $wrong, $true, $missing, $missing, $false, $false, $missing, $false)
$document.SaveAs($env:OCR_OUTPUT, 51)
""",
}
_CLOSE = {
    "Word": "$document.Close(0)",
    "PowerPoint": "$document.Saved = -1; $document.Close()",
    "Excel": "$document.Close($false)",
}
_DOCUMENTS = {"Word": "Documents", "PowerPoint": "Presentations", "Excel": "Workbooks"}
_PROCESSES = {"Word": "WINWORD", "PowerPoint": "POWERPNT", "Excel": "EXCEL"}

# COM starts Office through a system service, so it is not our child process. The one new process that
# is driven by COM ("-Embedding") is ours.
_LIST_AUTOMATED = """
function Get-Automated {
    @(Get-CimInstance Win32_Process -Filter 'Name=''%s.EXE''' |
        Where-Object { $_.CommandLine -like '*-Embedding*' } | ForEach-Object { $_.ProcessId })
}
"""

# The processes that ran before, and then ours, are noted for the case that ours has to be stopped.
#
# Word and Excel start a process per automation object. PowerPoint only ever has one, which may be
# the user's own: then its settings are put back and it stays open. No program is closed while it
# shows a document, because a file that the user opened meanwhile may have landed in our process.
_OFFICE_SCRIPT = """
$ErrorActionPreference = 'Stop'
[Console]::OutputEncoding = [Text.Encoding]::UTF8
$wrong = 'wrong-password'
$missing = [Type]::Missing
$app = $null; $document = $null; $shared = $false
try {
    $before = Get-Automated
    Set-Content -LiteralPath $env:OCR_BEFORE -Value ($before -join [Environment]::NewLine)
    $app = New-Object -ComObject '%(program)s.Application'
    $started = @(Get-Automated | Where-Object { $before -notcontains $_ })
    if ($started.Count -eq 1) { Set-Content -LiteralPath $env:OCR_PROCESS_ID -Value $started[0] }
    $shared = '%(program)s' -eq 'PowerPoint' -and $started.Count -ne 1
    $security = $app.AutomationSecurity; $alerts = $app.DisplayAlerts
    $app.AutomationSecurity = 3
    %(open_and_save)s
    'OK'
} catch {
    $problem = $_.Exception
    while ($problem.InnerException) { $problem = $problem.InnerException }
    'ERROR {0:X8} {1}' -f $problem.HResult, $problem.Message
} finally {
    try { if ($document) { %(close)s } } catch { }
    try {
        if ($shared) {
            $app.AutomationSecurity = $security; $app.DisplayAlerts = $alerts
        } elseif ($app.%(documents)s.Count -eq 0) {
            $app.Quit()
        } else {
            $app.Visible = -1
            $started = @()
        }
    } catch { }
    foreach ($object in $document, $app) {
        if ($object) { [void][Runtime.InteropServices.Marshal]::ReleaseComObject($object) }
    }
    $object = $null; $document = $null; $app = $null
    [GC]::Collect(); [GC]::WaitForPendingFinalizers()
    if ($started.Count -eq 1) { Wait-Process -Id $started[0] -Timeout 15 -ErrorAction SilentlyContinue }
}
"""

# Office may hang while it starts, before its id is noted, or appear only after we gave up. Waits for
# the end of the process, because our temporary files stay locked until then.
#
# Windows gives process ids out again. The one we noted is only ours if it ran when the note was written.
_STOP_SCRIPT = """
$id = $null
if (Test-Path -LiteralPath $env:OCR_PROCESS_ID) {
    $noted = (Get-Item -LiteralPath $env:OCR_PROCESS_ID).LastWriteTime
    $id = Get-CimInstance Win32_Process -Filter ('ProcessId=' + (Get-Content -LiteralPath $env:OCR_PROCESS_ID)) |
        Where-Object { $_.CreationDate -le $noted } | ForEach-Object { $_.ProcessId }
} elseif (((Get-Date) - (Get-Item -LiteralPath $env:OCR_BEFORE).LastWriteTime).TotalMinutes -lt 5) {
    $before = @(Get-Content -LiteralPath $env:OCR_BEFORE)
    for ($try = 0; $try -lt 10 -and -not $id; $try++) {
        if ($try) { Start-Sleep -Milliseconds 500 }
        $started = @(Get-Automated | Where-Object { $before -notcontains $_ })
        if ($started.Count -eq 1) { $id = $started[0] }
    }
}
if ($id) {
    Stop-Process -Id $id -Force
    Wait-Process -Id $id -Timeout 15
}
"""

_WRONG_PASSWORD = "800A1520"


def _is_office_installed(program: str) -> bool:
    if sys.platform != "win32":
        return False
    import winreg

    try:
        winreg.CloseKey(winreg.OpenKey(winreg.HKEY_CLASSES_ROOT, rf"{program}.Application\CLSID"))
    except OSError:
        return False
    return True


def _convert_with_office(program: str, source: Path, target: Target, timeout: int) -> Path:
    """Drive Word, PowerPoint or Excel through COM, one conversion at a time on the whole machine."""
    output = source.parent / f"office.{target}"
    script = _LIST_AUTOMATED % _PROCESSES[program] + _OFFICE_SCRIPT % {
        "program": program,
        "documents": _DOCUMENTS[program],
        "open_and_save": _OPEN_AND_SAVE[program],
        "close": _CLOSE[program],
    }
    before = source.parent / f"{_PROCESSES[program]}.before"
    with _office_lock():
        try:
            result = _powershell(
                script,
                timeout,
                OCR_SOURCE=str(source),
                OCR_OUTPUT=str(output),
                OCR_BEFORE=str(before),
                OCR_PROCESS_ID=str(before.with_suffix(".id")),
            )
        except subprocess.TimeoutExpired:
            if before.is_file():
                _stop_office(_PROCESSES[program], before)
            raise _conversion_timeout() from None
    if error := re.search(r"^ERROR ([0-9A-F]{8}) (.*)", result, re.M):
        if error[1] == _WRONG_PASSWORD:
            raise ExtractionError(
                "password_protected",
                "The file is protected with a password. Remove the password and upload it again.",
            )
        logger.warning("%s could not convert the document: %s %s", program, error[1], error[2])
        raise _conversion_failed()
    return _finished(output)


def _stop_office(process: str, before: Path) -> None:
    """Stop the Office process of a conversion, from the notes that its script left beside the document."""
    script = _LIST_AUTOMATED % process + _STOP_SCRIPT
    with suppress(subprocess.TimeoutExpired):
        _powershell(script, 60, OCR_BEFORE=str(before), OCR_PROCESS_ID=str(before.with_suffix(".id")))


def _powershell(script: str, timeout: int, **variables: str) -> str:
    root = os.environ.get("SYSTEMROOT", r"C:\Windows")
    completed = subprocess.run(
        [
            os.path.join(root, "System32", "WindowsPowerShell", "v1.0", "powershell.exe"),
            "-NoProfile",
            "-NonInteractive",
            "-Command",
            script,
        ],
        stdin=subprocess.DEVNULL,
        capture_output=True,
        timeout=timeout,
        env=os.environ | variables,
        creationflags=_NO_WINDOW,
        check=False,
    )
    return completed.stdout.decode("utf-8", errors="replace")


@contextmanager
def _office_lock() -> Iterator[None]:
    """Let one conversion at a time use Office. The system frees the lock even if we are killed."""
    import msvcrt

    deadline = time.monotonic() + _LOCK_WAIT_SECONDS
    with open(Path(tempfile.gettempdir()) / "ocr-agent-office.lock", "a+b") as file:
        while True:
            file.seek(0)
            try:
                msvcrt.locking(file.fileno(), msvcrt.LK_NBLCK, 1)
                break
            except OSError:
                if time.monotonic() > deadline:
                    raise _conversion_timeout() from None
                time.sleep(0.2)
        try:
            yield
        finally:
            file.seek(0)
            msvcrt.locking(file.fileno(), msvcrt.LK_UNLCK, 1)
