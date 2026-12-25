"""Spreadsheets: Excel workbooks old and new, delimited text, and the files that only pretend to be.

Every format is read into one sheet model, which is then paged and laid out in one place.
"""

from collections.abc import Iterator

from app.extractors.base import ExtractContext, PageResult
from app.extractors.spreadsheet.detect import read_workbook
from app.extractors.spreadsheet.paging import plan_pages
from app.extractors.spreadsheet.render import empty_page, render_page

__all__ = ["extract"]


def extract(ctx: ExtractContext) -> Iterator[PageResult]:
    """Yield one page per visible sheet with content; long sheets take several."""
    workbook = read_workbook(ctx.source, ctx.max_pages)
    warnings = list(workbook.warnings)
    if workbook.hidden_sheets:
        warnings.append(f"Hidden sheets that are not shown: {', '.join(workbook.hidden_sheets)}.")
    plans = plan_pages(workbook, ctx.max_pages)
    if not plans:
        first = workbook.sheets[0] if workbook.sheets else None
        yield empty_page(first.name if first else None, warnings + (first.warnings if first else []))
        return
    plans[0].warnings[:0] = warnings
    for number, plan in enumerate(plans, 1):
        yield render_page(plan, number, len(plans), ctx)
