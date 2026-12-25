"""Reading parts of an Office file (a ZIP of XML parts linked by relationships).

Element and attribute names lose their namespace, so files in the "strict" dialect, or written with
unusual prefixes, read the same as files from Excel.
"""

import posixpath
import zlib
from typing import IO, NamedTuple
from xml.etree import ElementTree as ET
from zipfile import BadZipFile, ZipFile

from app.extractors.spreadsheet.errors import damaged, password_protected

_MAX_PART_BYTES = 200 * 1024 * 1024
MAX_SHEET_BYTES = 1024 * 1024 * 1024
"""Sheets are streamed, so they may be larger than parts that are held in memory."""

READ_ERRORS = (BadZipFile, LookupError, zlib.error, EOFError, OSError, ET.ParseError, ValueError)
"""What a damaged part raises."""


class Relationship(NamedTuple):
    kind: str
    """Last word of the relationship type, e.g. 'worksheet'."""
    target: str
    external: bool


class Package:
    def __init__(self, archive: ZipFile) -> None:
        self._archive = archive
        # Some writers use backslashes or a different case than the relationships do.
        self._names = {name.replace("\\", "/").lower(): name for name in archive.namelist()}

    def __contains__(self, path: str) -> bool:
        return path.lower() in self._names

    def open(self, path: str, limit: int = _MAX_PART_BYTES) -> IO[bytes]:
        name = self._names[path.lower()]
        if self._archive.getinfo(name).file_size > limit:
            raise damaged("This spreadsheet unpacks to an unreasonable size and cannot be opened.")
        try:
            return self._archive.open(name)
        except RuntimeError as error:  # zipfile's way of asking for a password
            raise password_protected() from error

    def read(self, path: str) -> bytes:
        with self.open(path) as part:
            return part.read()

    def xml(self, path: str) -> ET.Element:
        return parse_xml(self.read(path))

    def optional_xml(self, path: str | None) -> ET.Element | None:
        """A part the document can do without: missing or broken gives None."""
        if path is None or path not in self:
            return None
        try:
            return self.xml(path)
        except READ_ERRORS:
            return None

    def relationships(self, path: str) -> dict[str, Relationship]:
        """Relationships of a part by id; ``""`` is the package itself."""
        folder, name = posixpath.split(path)
        root = self.optional_xml(posixpath.join(folder, "_rels", name + ".rels"))
        found = {}
        for item in root if root is not None else ():
            target = item.get("Target", "")
            external = item.get("TargetMode") == "External"
            if not external:
                target = posixpath.normpath(posixpath.join("/", folder, target)).lstrip("/")
            found[item.get("Id", "")] = Relationship(
                item.get("Type", "").rpartition("/")[2], target, external
            )
        return found


class _LocalNames(ET.TreeBuilder):
    def start(self, tag: str, attrs: dict[str, str]) -> ET.Element:
        return super().start(local_name(tag), {local_name(key): value for key, value in attrs.items()})

    def end(self, tag: str) -> ET.Element:
        return super().end(local_name(tag))


def local_name(tag: str) -> str:
    return tag.rpartition("}")[2]


def new_builder() -> ET.TreeBuilder:
    """A tree builder that drops namespaces."""
    return _LocalNames()


def parse_xml(data: bytes) -> ET.Element:
    parser = ET.XMLParser(target=_LocalNames())
    parser.feed(data)
    return parser.close()


def is_on(value: str | None, default: bool = False) -> bool:
    """An XML boolean attribute."""
    return default if value is None else value.strip().lower() in ("1", "true", "on")


def to_float(value: str | None, default: float = 0.0) -> float:
    try:
        number = float(value) if value is not None else default
    except ValueError:
        return default
    return number if abs(number) < 1e9 else default


def to_int(value: str | None, default: int = 0) -> int:
    return int(to_float(value, default))
