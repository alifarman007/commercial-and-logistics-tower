"""Conditional formatting: which rules apply to which cells, and what they change."""

import math
from collections import Counter
from collections.abc import Callable, Iterator
from dataclasses import dataclass
from xml.etree import ElementTree as ET

from app.extractors.spreadsheet.colors import blend
from app.extractors.spreadsheet.formula import (
    FormulaError,
    Position,
    UnsupportedFormula,
    Value,
    compare,
    compile_formula,
    evaluate,
    text_of,
    truth,
)
from app.extractors.spreadsheet.model import Range, Sheet
from app.extractors.spreadsheet.package import is_on, to_float, to_int
from app.extractors.spreadsheet.xlsx_styles import STYLE_FIELDS, Overlay, StyleSheet

_MAX_CELLS = 200_000
"""Larger areas are only checked where the sheet has content."""
_NAMES = {"dataBar": "data bars", "iconSet": "icons", "timePeriod": "dates relative to today"}
_NEVER_CHANGED = frozenset({"font_name", "font_size"})
_COMPARISONS: dict[str, Callable[[int], bool]] = {
    "equal": lambda c: c == 0, "notEqual": lambda c: c != 0, "greaterThan": lambda c: c > 0,
    "lessThan": lambda c: c < 0, "greaterThanOrEqual": lambda c: c >= 0, "lessThanOrEqual": lambda c: c <= 0,
}  # fmt: skip

Test = Callable[[int, int, Value], bool]
"""Decides for the cell at (row, column) with this value."""


@dataclass(slots=True)
class Rule:
    kind: str
    areas: list[Range]
    element: ET.Element
    overlay: Overlay
    priority: int
    stop: bool

    @property
    def formulas(self) -> list[str]:
        return [item.text or "" for item in self.element.findall("formula")]


def read_rules(
    elements: list[ET.Element], extensions: list[ET.Element], styles: StyleSheet
) -> tuple[list[Rule], Counter[str]]:
    """Rules in order of priority, and the kinds this module cannot draw."""
    rules: list[Rule] = []
    skipped: Counter[str] = Counter()
    for element in elements:
        areas = [area for ref in element.get("sqref", "").split() if (area := Range.parse(ref))]
        for item in element.findall("cfRule"):
            kind = item.get("type", "")
            if kind in _NAMES:
                skipped[_NAMES[kind]] += 1
                continue
            index = to_int(item.get("dxfId"), -1)
            overlay = styles.overlays[index] if 0 <= index < len(styles.overlays) else {}
            overlay = {k: v for k, v in overlay.items() if k in STYLE_FIELDS - _NEVER_CHANGED}
            colors = map(styles.palette.resolve, item.findall("colorScale/color"))
            item.set("colors", " ".join(filter(None, colors)))
            if areas:
                priority = to_int(item.get("priority"), 0)
                rules.append(Rule(kind, areas, item, overlay, priority, is_on(item.get("stopIfTrue"))))
    for extension in extensions:
        for item in extension.iter("cfRule"):
            kind = item.get("type", "")
            if kind and kind != "dataBar":  # data bars are repeated from the list above
                skipped[_NAMES.get(kind, "rules that use other sheets")] += 1
    return sorted(rules, key=lambda rule: rule.priority), skipped


def apply_rules(sheet: Sheet, rules: list[Rule]) -> Counter[str]:
    """Restyle the cells. Returns the kinds of rules that turned out to be unsupported."""
    changes: dict[tuple[int, int], Overlay] = {}
    stopped: set[tuple[int, int]] = set()
    skipped: Counter[str] = Counter()
    for rule in rules:
        cells = [key for key in _cells(sheet, rule.areas) if key not in stopped]
        values = {key: cell.value for key in cells if (cell := sheet.cells.get(key)) and cell.kind != "error"}
        try:
            if rule.kind == "colorScale":
                for key, color in _scale_colors(sheet, rule, values):
                    changes.setdefault(key, {}).setdefault("fill", color)
                continue
            test = _test(sheet, rule, values)
        except (UnsupportedFormula, FormulaError):
            skipped["formulas that are too complex"] += 1
            continue
        for key in cells:
            try:
                applies = test(*key, values.get(key))
            except FormulaError:
                continue
            if applies:
                changes[key] = rule.overlay | changes.get(key, {})
                if rule.stop:
                    stopped.add(key)
    for key, overlay in changes.items():
        sheet.restyle(*key, overlay)
    return skipped


def _cells(sheet: Sheet, areas: list[Range]) -> Iterator[tuple[int, int]]:
    """Cells of the areas, each once, as far down and right as the sheet has content."""
    if not sheet.cells:
        return
    last_row = max(row for row, _ in sheet.cells)
    last_column = max(column for _, column in sheet.cells)
    seen: set[tuple[int, int]] = set()
    for area in areas:
        area = Range(area.top, area.left, min(area.bottom, last_row), min(area.right, last_column))
        size = max(0, area.bottom - area.top + 1) * max(0, area.right - area.left + 1)
        keys = area.cells() if size <= _MAX_CELLS else [key for key in sheet.cells if area.contains(*key)]
        for key in keys:
            if len(areas) == 1 or key not in seen:
                seen.add(key)
                yield key


def _test(sheet: Sheet, rule: Rule, values: dict[tuple[int, int], Value]) -> Test:
    item = rule.element
    wanted = (item.get("text") or "").casefold()
    match rule.kind:
        case "cellIs":
            return _cell_is(sheet, rule)
        case "expression":
            return _expression(sheet, rule)
        case "containsText" if wanted:
            return lambda r, c, v: wanted in text_of(v).casefold()
        case "notContainsText" if wanted:
            return lambda r, c, v: wanted not in text_of(v).casefold()
        case "beginsWith" if wanted:
            return lambda r, c, v: text_of(v).casefold().startswith(wanted)
        case "endsWith" if wanted:
            return lambda r, c, v: text_of(v).casefold().endswith(wanted)
        case "containsText" | "notContainsText" | "beginsWith" | "endsWith" if rule.formulas:
            return _expression(sheet, rule)
        case "containsBlanks":
            return lambda r, c, v: not text_of(v).strip() and not _is_error(sheet, r, c)
        case "notContainsBlanks":
            return lambda r, c, v: bool(text_of(v).strip()) or _is_error(sheet, r, c)
        case "containsErrors":
            return lambda r, c, v: _is_error(sheet, r, c)
        case "notContainsErrors":
            return lambda r, c, v: not _is_error(sheet, r, c)
        case "duplicateValues" | "uniqueValues":
            counts = Counter(_comparable(v) for v in values.values())
            repeated = rule.kind == "duplicateValues"
            return lambda r, c, v: v is not None and (counts[_comparable(v)] > 1) == repeated
        case "top10":
            return _top(item, _numbers(values))
        case "aboveAverage":
            return _above_average(item, _numbers(values))
    raise UnsupportedFormula(rule.kind)


def _is_error(sheet: Sheet, row: int, column: int) -> bool:
    cell = sheet.cells.get((row, column))
    return cell is not None and cell.kind == "error"


def _comparable(value: Value) -> Value:
    return value.casefold() if isinstance(value, str) else value


def _numbers(values: dict[tuple[int, int], Value]) -> list[float]:
    return sorted(v for v in values.values() if isinstance(v, float))


def _operand(sheet: Sheet, rule: Rule, formula: str) -> Callable[[int, int], Value]:
    """A formula of a rule. Its references are written for the first cell of the first area."""
    node = compile_formula(formula)
    top, left = min(a.top for a in rule.areas), min(a.left for a in rule.areas)
    return lambda row, column: evaluate(node, Position(sheet, row, column, row - top, column - left))


def _expression(sheet: Sheet, rule: Rule) -> Test:
    formula = _operand(sheet, rule, next(iter(rule.formulas), ""))
    return lambda row, column, value: truth(formula(row, column))


def _cell_is(sheet: Sheet, rule: Rule) -> Test:
    operator = rule.element.get("operator", "equal")
    operands = [_operand(sheet, rule, text) for text in rule.formulas]
    if operator in ("between", "notBetween") and len(operands) == 2:

        def between(row: int, column: int, value: Value) -> bool:
            first, second = (operand(row, column) for operand in operands)
            low, high = (first, second) if compare(first, second) <= 0 else (second, first)
            return (compare(value, low) >= 0 and compare(value, high) <= 0) == (operator == "between")

        return between
    comparison = _COMPARISONS.get(operator)
    if comparison is None or not operands:
        raise UnsupportedFormula(operator)

    def test(row: int, column: int, value: Value) -> bool:
        if _is_error(sheet, row, column):
            return False
        return comparison(compare(value, operands[0](row, column)))

    return test


def _top(item: ET.Element, numbers: list[float]) -> Test:
    rank = max(1, to_int(item.get("rank"), 10))
    if is_on(item.get("percent")):
        rank = max(1, len(numbers) * rank // 100)
    if not numbers:
        return lambda r, c, v: False
    if is_on(item.get("bottom")):
        limit = numbers[min(rank, len(numbers)) - 1]
        return lambda r, c, v: isinstance(v, float) and v <= limit
    limit = numbers[-min(rank, len(numbers))]
    return lambda r, c, v: isinstance(v, float) and v >= limit


def _above_average(item: ET.Element, numbers: list[float]) -> Test:
    if not numbers:
        return lambda r, c, v: False
    average = math.fsum(numbers) / len(numbers)
    above, inclusive = is_on(item.get("aboveAverage"), True), is_on(item.get("equalAverage"))
    if (deviations := to_int(item.get("stdDev"))) and len(numbers) > 1:
        variance = math.fsum((n - average) ** 2 for n in numbers) / (len(numbers) - 1)
        average += (1 if above else -1) * deviations * math.sqrt(variance)

    def test(row: int, column: int, value: Value) -> bool:
        if not isinstance(value, float):
            return False
        return (inclusive and value == average) or (value > average if above else value < average)

    return test


def _scale_colors(
    sheet: Sheet, rule: Rule, values: dict[tuple[int, int], Value]
) -> Iterator[tuple[tuple[int, int], str]]:
    numbers = _numbers(values)
    colors = rule.element.get("colors", "").split()
    points = [_threshold(sheet, rule, item, numbers) for item in rule.element.findall("colorScale/cfvo")]
    if not numbers or len(points) != len(colors) or len(points) < 2:
        return
    for key, value in values.items():
        if not isinstance(value, float):
            continue
        if value <= points[0]:
            yield key, colors[0]
            continue
        color = colors[-1]
        for low, high, start, end in zip(points, points[1:], colors, colors[1:], strict=False):
            if value <= high:
                color = blend(end, start, (value - low) / (high - low)) if high > low else end
                break
        yield key, color


def _threshold(sheet: Sheet, rule: Rule, item: ET.Element, numbers: list[float]) -> float:
    kind, text = item.get("type", "num"), item.get("val")
    if not numbers:
        return 0.0
    if kind == "min":
        return numbers[0]
    if kind == "max":
        return numbers[-1]
    try:
        value = float(text or "0")
    except ValueError:
        result = _operand(sheet, rule, text or "")(rule.areas[0].top, rule.areas[0].left)
        value = to_float(text_of(result))
    share = min(100.0, max(0.0, value)) / 100
    if kind == "percent":
        return numbers[0] + (numbers[-1] - numbers[0]) * share
    if kind == "percentile":
        position = share * (len(numbers) - 1)
        low = math.floor(position)
        high = min(low + 1, len(numbers) - 1)
        return numbers[low] + (numbers[high] - numbers[low]) * (position - low)
    return value
