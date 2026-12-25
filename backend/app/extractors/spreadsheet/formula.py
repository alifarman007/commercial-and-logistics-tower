"""A small evaluator for the formulas that conditional formatting uses.

It knows the operators and the functions that are common in formatting rules. Anything else, and
anything that depends on the current date, raises ``UnsupportedFormula`` so the caller can say so.
"""

import math
import re
from collections.abc import Callable
from decimal import ROUND_HALF_UP, Decimal

from app.extractors.spreadsheet.model import MAX_COLUMN, MAX_ROW, Sheet

Value = float | str | bool | None
Node = Callable[["Position"], "Value | list[Value]"]


class UnsupportedFormula(Exception):
    """The formula uses something this evaluator does not know."""


class FormulaError(Exception):
    """The formula gives an Excel error such as #VALUE!; a rule with an error does not apply."""


class Position:
    """The cell a formula is evaluated for, and how far it is from the cell it was written for."""

    __slots__ = ("column", "down", "right", "row", "sheet")

    def __init__(self, sheet: Sheet, row: int, column: int, down: int, right: int) -> None:
        self.sheet, self.row, self.column, self.down, self.right = sheet, row, column, down, right


_TOKEN = re.compile(
    r"""\s*(?:
      (?P<text>"(?:[^"]|"")*")
    | (?P<area>\$?[A-Za-z]{1,3}\$?\d+:\$?[A-Za-z]{1,3}\$?\d+)
    | (?P<call>[A-Za-z][A-Za-z0-9_.]*)\(
    | (?P<cell>\$?[A-Za-z]{1,3}\$?\d+)(?![A-Za-z0-9_.(!])
    | (?P<number>\d+\.?\d*(?:[eE][+-]?\d+)?|\.\d+)
    | (?P<word>TRUE|FALSE)\b
    | (?P<operator><=|>=|<>|[-+*/^&=<>%(),;])
    )""",
    re.VERBOSE | re.IGNORECASE,
)
_CELL = re.compile(r"(\$?)([A-Za-z]{1,3})(\$?)(\d+)")
_MAX_AREA = 100_000
_MAX_DEPTH = 60


def compile_formula(text: str) -> Node:
    """Turn a formula, without its leading ``=``, into a function of the position."""
    return _Parser(text.removeprefix("=")).parse()


def evaluate(node: Node, position: Position) -> Value:
    value = node(position)
    if isinstance(value, list):
        raise FormulaError
    return value


class _Parser:
    def __init__(self, text: str) -> None:
        self._tokens: list[tuple[str, str]] = []
        self._position = 0
        self._depth = 0
        end = 0
        text = text.rstrip()
        while end < len(text):
            match = _TOKEN.match(text, end)
            if not match or match.lastgroup is None:
                raise UnsupportedFormula(text)
            self._tokens.append((match.lastgroup, match[match.lastgroup]))
            end = match.end()

    def parse(self) -> Node:
        node = self._binary(0)
        if self._position != len(self._tokens):
            raise UnsupportedFormula
        return node

    def _peek(self) -> str:
        if self._position < len(self._tokens):
            kind, value = self._tokens[self._position]
            return value if kind == "operator" else ""
        return ""

    def _accept(self, *operators: str) -> str:
        value = self._peek()
        if value and value in operators:
            self._position += 1
            return value
        return ""

    _LEVELS = (("=", "<>", "<=", ">=", "<", ">"), ("&",), ("+", "-"), ("*", "/"), ("^",))

    def _binary(self, level: int) -> Node:
        if level == len(self._LEVELS):
            return self._unary()
        left = self._binary(level + 1)
        while operator := self._accept(*self._LEVELS[level]):
            left = _operation(operator, left, self._binary(level + 1))
        return left

    def _unary(self) -> Node:
        self._depth += 1
        if self._depth > _MAX_DEPTH:
            raise UnsupportedFormula
        if self._accept("-"):
            inner = self._unary()
            node: Node = lambda p: -number(inner(p))  # noqa: E731
        elif self._accept("+"):
            node = self._unary()
        else:
            node = self._primary()
        while self._accept("%"):
            node = _operation("/", node, lambda p: 100.0)
        self._depth -= 1
        return node

    def _primary(self) -> Node:
        if self._accept("("):
            node = self._binary(0)
            self._expect(")")
            return node
        if self._position >= len(self._tokens):
            raise UnsupportedFormula
        kind, value = self._tokens[self._position]
        self._position += 1
        if kind == "number":
            constant: Value = float(value)
        elif kind == "text":
            constant = value[1:-1].replace('""', '"')
        elif kind == "word":
            constant = value.upper() == "TRUE"
        elif kind == "cell":
            return _cell(value)
        elif kind == "area":
            return _area(value)
        elif kind == "call":
            return self._call(value.upper().removeprefix("_XLFN."))
        else:
            raise UnsupportedFormula
        return lambda p: constant

    def _call(self, name: str) -> Node:
        arguments: list[Node] = []
        if not self._accept(")"):
            while True:
                arguments.append(self._binary(0))
                if not self._accept(",", ";"):
                    break
            self._expect(")")
        if name == "ROW" and not arguments:
            return lambda p: float(p.row)
        if name == "COLUMN" and not arguments:
            return lambda p: float(p.column)
        if name in ("IF", "IFERROR"):
            return _conditional(name, arguments)
        if name in ("ISERROR", "ISNA", "ISERR"):
            return _is_error(arguments)
        function = _FUNCTIONS.get(name)
        if function is None:
            raise UnsupportedFormula(name)

        def call(position: Position) -> Value:
            try:
                return function(*(argument(position) for argument in arguments))
            except (TypeError, IndexError, ArithmeticError, ValueError) as error:
                raise FormulaError from error

        return call

    def _expect(self, operator: str) -> None:
        if not self._accept(operator):
            raise UnsupportedFormula


def _reference(text: str) -> Callable[[Position], tuple[int, int]]:
    match = _CELL.fullmatch(text)
    if not match:
        raise UnsupportedFormula
    column = 0
    for letter in match[2].upper():
        column = column * 26 + ord(letter) - 64
    row = int(match[4])
    fixed_column, fixed_row = bool(match[1]), bool(match[3])

    def locate(position: Position) -> tuple[int, int]:
        # References that run off one edge of the sheet come back in at the other.
        return (
            row if fixed_row else (row + position.down - 1) % MAX_ROW + 1,
            column if fixed_column else (column + position.right - 1) % MAX_COLUMN + 1,
        )

    return locate


def _value_at(sheet: Sheet, row: int, column: int) -> Value:
    cell = sheet.cells.get((row, column))
    if cell is None:
        return None
    if cell.kind == "error":
        raise FormulaError
    return cell.value


def _cell(text: str) -> Node:
    locate = _reference(text)
    return lambda p: _value_at(p.sheet, *locate(p))


def _area(text: str) -> Node:
    first, _, last = text.partition(":")
    start, end = _reference(first), _reference(last)

    def values(position: Position) -> list[Value]:
        (top, left), (bottom, right) = start(position), end(position)
        cells = position.sheet.cells
        if (bottom - top + 1) * (right - left + 1) > _MAX_AREA:
            keys = [key for key in cells if top <= key[0] <= bottom and left <= key[1] <= right]
        else:
            keys = [(r, c) for r in range(top, bottom + 1) for c in range(left, right + 1)]
        return [_value_at(position.sheet, *key) for key in keys]

    return values


# --- values --------------------------------------------------------------------------------------


def number(value: "Value | list[Value]") -> float:
    if value is None:
        return 0.0
    if isinstance(value, int | float):
        return float(value)
    try:
        return float(value)
    except (TypeError, ValueError) as error:
        raise FormulaError from error


def text_of(value: "Value | list[Value]") -> str:
    if value is None:
        return ""
    if isinstance(value, bool):
        return str(value).upper()
    if isinstance(value, float | int):
        return f"{value:.15g}"
    if isinstance(value, list):
        raise FormulaError
    return value


def truth(value: "Value | list[Value]") -> bool:
    if isinstance(value, str):
        if value.upper() in ("TRUE", "FALSE"):
            return value.upper() == "TRUE"
        raise FormulaError
    return bool(number(value))


def compare(left: Value, right: Value) -> int:
    """-1, 0 or 1. Numbers sort before text, text before booleans; text ignores case."""
    if left is None:
        left = _blank_like(right)
    if right is None:
        right = _blank_like(left)
    ranks = [2 if isinstance(v, bool) else 1 if isinstance(v, str) else 0 for v in (left, right)]
    if ranks[0] != ranks[1]:
        return -1 if ranks[0] < ranks[1] else 1
    if isinstance(left, str) and isinstance(right, str):
        left, right = left.casefold(), right.casefold()
    return (left > right) - (left < right)


def _blank_like(other: Value) -> Value:
    """What an empty cell counts as next to another value."""
    return "" if isinstance(other, str) else False if isinstance(other, bool) else 0.0


def _operation(operator: str, left: Node, right: Node) -> Node:
    comparisons: dict[str, Callable[[int], bool]] = {
        "=": lambda c: c == 0, "<>": lambda c: c != 0, "<": lambda c: c < 0,
        ">": lambda c: c > 0, "<=": lambda c: c <= 0, ">=": lambda c: c >= 0,
    }  # fmt: skip
    if test := comparisons.get(operator):

        def compared(position: Position) -> bool:
            first, second = left(position), right(position)
            if isinstance(first, list) or isinstance(second, list):
                raise FormulaError
            return test(compare(first, second))

        return compared
    if operator == "&":
        return lambda p: text_of(left(p)) + text_of(right(p))

    def calculated(position: Position) -> float:
        first, second = number(left(position)), number(right(position))
        try:
            match operator:
                case "+":
                    return first + second
                case "-":
                    return first - second
                case "*":
                    return first * second
                case "/":
                    return first / second
            result = first**second
        except ArithmeticError as error:
            raise FormulaError from error
        if isinstance(result, complex):
            raise FormulaError
        return result

    return calculated


def _conditional(name: str, arguments: list[Node]) -> Node:
    if name == "IFERROR" and len(arguments) == 2:

        def guarded(position: Position):
            try:
                return arguments[0](position)
            except FormulaError:
                return arguments[1](position)

        return guarded
    if name == "IF" and 2 <= len(arguments) <= 3:
        otherwise: Node = arguments[2] if len(arguments) == 3 else lambda p: False
        return lambda p: arguments[1](p) if truth(arguments[0](p)) else otherwise(p)
    raise UnsupportedFormula


def _is_error(arguments: list[Node]) -> Node:
    if len(arguments) != 1:
        raise UnsupportedFormula

    def test(position: Position) -> bool:
        try:
            arguments[0](position)
        except FormulaError:
            return True
        return False

    return test


def _flat(values: "tuple[Value | list[Value], ...]") -> list[Value]:
    return [item for value in values for item in (value if isinstance(value, list) else [value])]


def _numbers(values: "tuple[Value | list[Value], ...]") -> list[float]:
    """Numbers among the arguments; text and booleans in ranges do not count."""
    return [float(v) for v in _flat(values) if isinstance(v, int | float) and not isinstance(v, bool)]


def _search(needle: Value, text: Value, start: Value = 1.0) -> float:
    pattern = _wildcards(text_of(needle).casefold())
    begin = int(number(start)) - 1
    match = re.compile(pattern, re.DOTALL).search(text_of(text).casefold(), begin)
    if not match:
        raise FormulaError
    return match.start() + 1.0


def _wildcards(pattern: str) -> str:
    """``*`` and ``?`` as a regular expression; ``~`` takes away their meaning."""
    parts = re.split(r"(~[*?~]|[*?])", pattern)
    special = {"*": ".*", "?": "."}
    return "".join(special.get(p) or re.escape(p[1:] if p[:1] == "~" and len(p) == 2 else p) for p in parts)


def _find(needle: Value, text: Value, start: Value = 1.0) -> float:
    found = text_of(text).find(text_of(needle), int(number(start)) - 1)
    if found < 0:
        raise FormulaError
    return found + 1.0


def _count_if(values: "Value | list[Value]", condition: Value) -> float:
    items = values if isinstance(values, list) else [values]
    operator, operand = "=", condition
    if isinstance(condition, str) and (match := re.match(r"(<=|>=|<>|<|>|=)(.*)", condition, re.DOTALL)):
        operator, operand = match[1], match[2]
    if isinstance(operand, str):
        try:
            operand = float(operand)
        except ValueError:
            pattern = re.compile(_wildcards(operand.casefold()), re.DOTALL)
            hits = sum(isinstance(v, str) and bool(pattern.fullmatch(v.casefold())) for v in items)
            return float(len(items) - hits if operator == "<>" else hits)
    if operator == "<>":
        return float(sum(compare(v, operand) != 0 for v in items))
    test = {"=": (0,), "<": (-1,), ">": (1,), "<=": (-1, 0), ">=": (0, 1)}[operator]
    return float(sum(type(v) is float and compare(v, operand) in test for v in items))


def _rounded(value: Value, digits: Value = 0.0) -> float:
    step = Decimal(1).scaleb(-int(number(digits)))
    return float(Decimal(repr(number(value))).quantize(step, ROUND_HALF_UP))


def _extreme(pick: Callable[[list[float]], float]) -> Callable[..., float]:
    return lambda *values: pick(_numbers(values) or [0.0])


def _average(*values: "Value | list[Value]") -> float:
    numbers = _numbers(values)
    return math.fsum(numbers) / len(numbers)


_FUNCTIONS: dict[str, Callable[..., Value]] = {
    "AND": lambda *v: all(truth(x) for x in _flat(v) if x is not None),
    "OR": lambda *v: any(truth(x) for x in _flat(v) if x is not None),
    "NOT": lambda v: not truth(v),
    "ISBLANK": lambda v: v is None,
    "ISNUMBER": lambda v: isinstance(v, int | float) and not isinstance(v, bool),
    "ISTEXT": lambda v: isinstance(v, str),
    "ISNONTEXT": lambda v: not isinstance(v, str),
    "ISEVEN": lambda v: int(number(v)) % 2 == 0,
    "ISODD": lambda v: int(number(v)) % 2 == 1,
    "LEN": lambda v: float(len(text_of(v))),
    "LEFT": lambda v, n=1.0: text_of(v)[: int(number(n))],
    "RIGHT": lambda v, n=1.0: text_of(v)[-int(number(n)) :] if number(n) >= 1 else "",
    "MID": lambda v, start, n: text_of(v)[int(number(start)) - 1 :][: int(number(n))],
    "UPPER": lambda v: text_of(v).upper(),
    "LOWER": lambda v: text_of(v).lower(),
    "TRIM": lambda v: " ".join(text_of(v).split(" ")).strip(),
    "EXACT": lambda a, b: text_of(a) == text_of(b),
    "SEARCH": _search,
    "FIND": _find,
    "VALUE": number,
    "ABS": lambda v: abs(number(v)),
    "INT": lambda v: float(math.floor(number(v))),
    "MOD": lambda a, b: number(a) - number(b) * math.floor(number(a) / number(b)),
    "ROUND": _rounded,
    "SUM": lambda *v: math.fsum(_numbers(v)),
    "MIN": _extreme(min),
    "MAX": _extreme(max),
    "AVERAGE": _average,
    "COUNT": lambda *v: float(len(_numbers(v))),
    "COUNTA": lambda *v: float(sum(x is not None for x in _flat(v))),
    "COUNTBLANK": lambda *v: float(sum(x is None or x == "" for x in _flat(v))),
    "COUNTIF": _count_if,
}
