"""Reader for comma, semicolon, tab and pipe separated text."""

import csv
import io
import re
from collections import Counter
from dataclasses import replace
from pathlib import Path

from app.extractors.spreadsheet.encoding import decode
from app.extractors.spreadsheet.errors import empty_document, too_many_pages
from app.extractors.spreadsheet.model import Axis, Cell, Sheet, Style, Workbook, plain
from app.extractors.spreadsheet.spill import text_width

_DELIMITERS = ("\t", ";", "|", ",")
"""From the least to the most likely one to be part of a value, such as 1,50."""
_NUMBER = re.compile(r"[-+(]?\s*\d[\d,. '\u00a0\u202f]*(?:[eE][-+]?\d+)?\s*[%)]?$")
_SAMPLE_ROWS = 200
_MIN_WIDTH, _MAX_WIDTH = 48.0, 300.0
_STYLE, _WRAPPED = Style(), Style(wrap=True)


def read_delimited(path: Path, max_cells: int, max_pages: int) -> Workbook:
    text = decode(path.read_bytes())
    if not text.strip():
        raise empty_document()
    return Workbook([_sheet(parse_rows(text), path.stem, max_cells, max_pages)])


def parse_rows(text: str) -> list[list[str]]:
    """Split text into rows of fields, exactly as written."""
    lines = text.lstrip("\ufeff")
    delimiter = None
    if match := re.match(r"sep=(.)\r?\n", lines):  # Excel's own way to name the delimiter
        delimiter = match[1]
        lines = lines[match.end() :]
    delimiter = delimiter or find_delimiter(lines)
    csv.field_size_limit(10_000_000)
    try:
        rows = list(csv.reader(io.StringIO(lines, newline=""), delimiter=delimiter))
    except csv.Error:
        rows = None
    if rows is None or (lines.count('"') % 2 and any("\n" in field for field in rows[-1])):
        # A quote that is never closed swallows all rows after it, so quotes lose their meaning.
        return [[_unquoted(field) for field in line.split(delimiter)] for line in lines.splitlines()]
    return rows


def _unquoted(field: str) -> str:
    return field[1:-1].replace('""', '"') if len(field) > 1 and field[0] == field[-1] == '"' else field


def find_delimiter(text: str) -> str:
    """The delimiter that splits the most rows into the same number of fields."""
    best, best_score = ",", 0.0
    for delimiter in _DELIMITERS:
        counts: Counter[int] = Counter()
        try:
            for row in csv.reader(io.StringIO(text, newline=""), delimiter=delimiter):
                if row and any(row):
                    counts[len(row)] += 1
                if counts.total() >= _SAMPLE_ROWS:
                    break
        except csv.Error:
            continue
        split = {fields: rows for fields, rows in counts.items() if fields > 1}
        if not split:
            continue
        # Rows with the same number of fields matter most.
        score = (max(split.values()) + 0.3 * sum(split.values())) / counts.total()
        if score > best_score:
            best, best_score = delimiter, score
    return best


def _sheet(rows: list[list[str]], name: str, max_cells: int, max_pages: int) -> Sheet:
    sheet = Sheet(name, Axis(15.0), Axis(_MIN_WIDTH), fit_rows=True)
    widths: dict[int, float] = {}
    last_column = max(map(len, rows), default=0)
    for row, fields in enumerate(rows, 1):
        for column, value in enumerate(fields, 1):
            if not value:
                continue
            value = value.replace("\r\n", "\n").replace("\r", "\n")
            cell = sheet.cells[row, column] = text_as_cell(value, _STYLE)
            if column < last_column and not any(fields[column : column + 1]) and not cell.style.wrap:
                continue  # titles and notes run over the empty fields beside them
            width = max(text_width(line, _STYLE) + 9 for line in value.split("\n"))
            widths[column] = max(widths.get(column, 0.0), width)
            if width > _MAX_WIDTH and cell.kind == "text":
                cell.style = _WRAPPED
        if len(sheet.cells) > max_cells:
            raise too_many_pages(max_pages)
    for column, width in widths.items():
        sheet.columns.sizes[column] = min(_MAX_WIDTH, max(_MIN_WIDTH, width))
    return sheet


def text_as_cell(value: str, style: Style) -> Cell:
    """A cell that shows the text as written, set to the right when it is a number."""
    if style.horizontal == "general" and _NUMBER.match(value.strip()) and not _is_code(value.strip()):
        return Cell("number", value, plain(value), style)
    if "\n" in value and not style.wrap:
        style = replace(style, wrap=True)
    return Cell("text", value, plain(value), style)


def _is_code(value: str) -> bool:
    """Article numbers and the like: leading zeros or more digits than a number would have."""
    digits = re.sub(r"\D", "", value)
    return (len(value) > 1 and value[0] == "0" and value[1].isdigit()) or len(digits) > 15
