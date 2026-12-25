"""Plain text files, laid out on A4 pages the way a text editor would print them."""

import codecs
import re
from collections.abc import Iterator
from functools import lru_cache
from itertools import islice

from charset_normalizer import from_bytes

from app.core.errors import ExtractionError
from app.export.fonts import text_width
from app.extractors.base import ExtractContext, PageResult
from app.schemas.layout import BBox, PageLayout, TextElement, TextStyle, clean_text

_PAGE_WIDTH, _PAGE_HEIGHT = 595.28, 841.89
_MARGIN = 36.0
_FONT_SIZE = 9.0
_LINE_HEIGHT = 11.25
_COLUMN_WIDTH = 0.6 * _FONT_SIZE
_TAB_SIZE = 8
_COLUMNS = int((_PAGE_WIDTH - 2 * _MARGIN) / _COLUMN_WIDTH)
_ROWS = int((_PAGE_HEIGHT - 2 * _MARGIN) / _LINE_HEIGHT)

_BOMS = (
    (codecs.BOM_UTF8, "utf-8-sig"),
    (codecs.BOM_UTF32_LE, "utf-32"),  # before UTF-16, whose mark it begins with
    (codecs.BOM_UTF32_BE, "utf-32"),
    (codecs.BOM_UTF16_LE, "utf-16"),
    (codecs.BOM_UTF16_BE, "utf-16"),
)
_GUESS_SIZE = 32_768
_LINE_BREAKS = re.compile("[\v\x85\u2028\u2029]")
_LEGACY_ENCODINGS = (
    "gb18030",
    "big5",
    "cp932",
    "cp949",
    "cp1256",
    "cp1251",
    "cp1253",
    "cp1255",
    "cp874",
    "cp1250",
    "cp1252",
)


def extract(ctx: ExtractContext) -> Iterator[PageResult]:
    """Yield one page per sheet of text; form feeds start a new sheet, as on a printer."""
    pages = list(islice(_paginate(decode_text(ctx.source.read_bytes())), ctx.max_pages + 1))
    if len(pages) > ctx.max_pages:
        raise ExtractionError("too_many_pages", f"The file has more than {ctx.max_pages} pages.")
    for number, lines in enumerate(pages, start=1):
        yield PageResult(layout=_layout(number, lines), total_pages=len(pages))


def bom_encoding(start: bytes) -> str | None:
    """Encoding announced by a byte order mark at the start of a file."""
    return next((name for bom, name in _BOMS if start.startswith(bom)), None)


def guess_legacy_encoding(sample: bytes) -> str | None:
    """Most likely encoding of text that is not valid UTF-8, or None when it does not look like text.

    UTF-8 with a few broken bytes (a file cut off in the middle of a letter) is still UTF-8: other
    encodings hardly ever contain its byte sequences by chance.

    Statistics need more text than a typical file has: they read a lone euro sign as Cyrillic. So the
    pattern decides first. Western text has single accented letters and signs between plain letters,
    while other scripts have runs of bytes above 127.
    """
    sample = sample[:_GUESS_SIZE]
    if _is_simplified_chinese(re.findall(rb"[\x80-\xff]+", sample)):
        return "gb18030"
    unicode_letters = [char for char in sample.decode("utf-8", errors="replace") if char > "\x7f"]
    if unicode_letters.count("\ufffd") * 2 < len(unicode_letters):
        return "utf-8"
    lines = [line for line in sample.splitlines() if not line.isascii()]
    foreign = b"\n".join(lines)
    # Rows of non-breaking spaces, dashes or bullets say nothing about the script.
    runs = re.findall(rb"[\x80-\xff]+", re.sub(rb"([\x80-\xff])\1+", rb"\1", foreign.replace(b"\xa0", b" ")))
    singles = sum(len(run) == 1 for run in runs)
    if not runs or singles * 2 > sum(map(len, runs)):
        try:
            foreign.decode("cp1252")
        except UnicodeDecodeError:
            pass
        else:
            return "cp1252"
    best = from_bytes(foreign, cp_isolation=list(_LEGACY_ENCODINGS)).best()
    return best.encoding if best else None


def _is_simplified_chinese(runs: list[bytes]) -> bool:
    """Whether nearly all pairs of bytes are everyday characters or punctuation of GB 2312.

    Short labels such as "invoice number" are too little for statistics. Korean uses only a part of
    this range, so something beyond it is asked for.
    """
    if any(len(run) % 2 for run in runs):
        return False
    pairs = [run[i : i + 2] for run in runs for i in range(0, len(run), 2)]
    common = [p for p in pairs if (0xB0 <= p[0] <= 0xD7 or 0xA1 <= p[0] <= 0xA3) and p[1] >= 0xA1]
    return len(common) >= 0.9 * len(pairs) and any(p[0] > 0xC8 for p in common)


def decode_text(data: bytes) -> str:
    """Decode a text file. Bytes that make no sense become replacement characters, never an error."""
    if encoding := bom_encoding(data):
        return data.decode(encoding, errors="replace")
    try:
        return data.decode("utf-8")
    except UnicodeDecodeError as error:
        sample = data[max(error.start - 2000, 0) :]
        return data.decode(guess_legacy_encoding(sample) or "cp1252", errors="replace")


def _paginate(text: str) -> Iterator[list[str]]:
    """Split text into pages of lines that fit the paper.

    Reports written for a printer often begin or end with a form feed; that is not an empty page.
    """
    text = _LINE_BREAKS.sub("\n", text).rstrip(" \t\r\n\f\x1a")
    start, _, rest = text.partition("\f")
    for sheet in (text if start.strip() else rest).split("\f"):
        page: list[str] = []
        for source_line in clean_text(sheet).removesuffix("\n").split("\n"):
            for line in _wrap(_expand_tabs(source_line)):
                if len(page) == _ROWS:
                    yield page
                    page = []
                page.append(line)
        yield page


@lru_cache(maxsize=4096)
def _columns(char: str) -> int:
    """Cells a character takes on a terminal: 0 for combining marks, 2 for East Asian ones."""
    return round(text_width(char, 1, category="monospace") / 0.6)


def _expand_tabs(line: str) -> str:
    if "\t" not in line:
        return line
    expanded = ""
    column = 0
    for part in line.split("\t")[:-1]:
        column += sum(map(_columns, part))
        gap = _TAB_SIZE - column % _TAB_SIZE
        expanded += part + " " * gap
        column += gap
    return expanded + line.rpartition("\t")[2]


def _wrap(line: str) -> Iterator[str]:
    """Break a line that is wider than the page, after a space when there is one nearby."""
    if len(line) * 2 <= _COLUMNS:
        yield line
        return
    start = used = 0
    after_space = 0
    for index, char in enumerate(line):
        width = _columns(char)
        if width and used + width > _COLUMNS:
            cut = after_space if after_space - start > _COLUMNS // 2 else index
            yield line[start:cut]
            used = sum(map(_columns, line[cut:index]))
            start = cut
        used += width
        if char == " ":
            after_space = index + 1
    yield line[start:]


def _layout(number: int, lines: list[str]) -> PageLayout:
    elements = [
        _element(f"p{number}-t{row + 1}", row, line) for row, line in enumerate(lines) if line.strip()
    ]
    return PageLayout(
        page_number=number,
        width=_PAGE_WIDTH,
        height=_PAGE_HEIGHT,
        elements=elements,
        text="\n".join(line.rstrip() for line in lines),
    )


def _element(element_id: str, row: int, line: str) -> TextElement:
    """One line of text. Indentation moves the box, so that it survives any font."""
    text = line.strip()
    indent = sum(map(_columns, line[: line.index(text)]))
    return TextElement(
        id=element_id,
        bbox=BBox(
            x=_MARGIN + indent * _COLUMN_WIDTH,
            y=_MARGIN + row * _LINE_HEIGHT,
            width=sum(map(_columns, text)) * _COLUMN_WIDTH,
            height=_LINE_HEIGHT,
        ),
        text=text,
        baseline=_FONT_SIZE,
        style=TextStyle(font_family="Courier New", font_category="monospace", font_size=_FONT_SIZE),
    )
