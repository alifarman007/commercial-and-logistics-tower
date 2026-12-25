"""Excel number formats: turn a stored value and a format code into the text Excel shows.

The rules were checked against Excel itself. Arithmetic is decimal, on the 15 significant digits
Excel keeps, and rounds half away from zero.
"""

import re
from collections.abc import Iterator
from dataclasses import dataclass
from datetime import date as Date
from datetime import timedelta
from decimal import ROUND_HALF_UP, Context, Decimal
from functools import lru_cache

from app.extractors.spreadsheet.colors import INDEXED_COLORS
from app.extractors.spreadsheet.datenames import ENGLISH, DateNames, names_for

BUILTIN_FORMATS = {
    0: "General", 1: "0", 2: "0.00", 3: "#,##0", 4: "#,##0.00",
    5: '"$"#,##0_);\\("$"#,##0\\)', 6: '"$"#,##0_);[Red]\\("$"#,##0\\)',
    7: '"$"#,##0.00_);\\("$"#,##0.00\\)', 8: '"$"#,##0.00_);[Red]\\("$"#,##0.00\\)',
    9: "0%", 10: "0.00%", 11: "0.00E+00", 12: "# ?/?", 13: "# ??/??",
    14: "m/d/yyyy", 15: "d-mmm-yy", 16: "d-mmm", 17: "mmm-yy", 18: "h:mm AM/PM", 19: "h:mm:ss AM/PM",
    20: "h:mm", 21: "h:mm:ss", 22: "m/d/yyyy h:mm",
    27: 'yyyy"年"m"月"', 28: 'm"月"d"日"', 29: 'm"月"d"日"', 30: "m-d-yy", 31: 'yyyy"年"m"月"d"日"',
    32: 'h"时"mm"分"', 33: 'h"时"mm"分"ss"秒"', 34: '上午/下午h"时"mm"分"', 35: '上午/下午h"时"mm"分"ss"秒"',
    36: 'yyyy"年"m"月"',
    37: "#,##0_);\\(#,##0\\)", 38: "#,##0_);[Red]\\(#,##0\\)",
    39: "#,##0.00_);\\(#,##0.00\\)", 40: "#,##0.00_);[Red]\\(#,##0.00\\)",
    41: '_(* #,##0_);_(* \\(#,##0\\);_(* "-"_);_(@_)',
    42: '_("$"* #,##0_);_("$"* \\(#,##0\\);_("$"* "-"_);_(@_)',
    43: '_(* #,##0.00_);_(* \\(#,##0.00\\);_(* "-"??_);_(@_)',
    44: '_("$"* #,##0.00_);_("$"* \\(#,##0.00\\);_("$"* "-"??_);_(@_)',
    45: "mm:ss", 46: "[h]:mm:ss", 47: "mm:ss.0", 48: "##0.0E+0", 49: "@",
    50: 'yyyy"年"m"月"', 51: 'm"月"d"日"', 52: 'yyyy"年"m"月"', 53: 'm"月"d"日"', 54: 'm"月"d"日"',
    55: '上午/下午h"时"mm"分"', 56: '上午/下午h"时"mm"分"ss"秒"', 57: 'yyyy"年"m"月"', 58: 'm"月"d"日"',
}  # fmt: skip
"""Formats a file may name by number only. 14 and 22 follow the system locale in Excel; this is en-US."""

_LAST_DAY = 2958465  # 31 Dec 9999
_DAY_ZERO = Date(1899, 12, 31)
_EXACT = Context(prec=400, rounding=ROUND_HALF_UP)
_FIFTEEN = Context(prec=15, rounding=ROUND_HALF_UP)
_COLORS = {
    "black": "#000000", "blue": "#0000ff", "cyan": "#00ffff", "green": "#00ff00", "magenta": "#ff00ff",
    "red": "#ff0000", "white": "#ffffff", "yellow": "#ffff00",
}  # fmt: skip
_SYSTEM_FORMATS = {0xF800: "dddd, mmmm d, yyyy", 0xF400: "h:mm:ss AM/PM"}
# First digit of the number shapes a format can ask for with the top byte of its language code.
_DIGIT_SHAPES = {2: 0x660, 3: 0x6F0, 4: 0x966, 5: 0x9E6, 6: 0xA66, 7: 0xAE6, 8: 0xB66, 9: 0xBE6, 13: 0xE50}
_JAPANESE = 0x411
_ERAS = (
    (43586, 2018, "令和", "R"), (32516, 1988, "平成", "H"), (9856, 1925, "昭和", "S"),
    (4595, 1911, "大正", "T"), (0, 1867, "明治", "M"),
)  # fmt: skip
"""First day of each Japanese era, the year before its year 1, and its names; newest first."""
_BUDDHIST_CALENDAR, _BUDDHIST_OFFSET = 7, 543

_BRACKET = re.compile(r"\[([^\]]*)\]")
_CONDITION = re.compile(r"(<=|>=|<>|<|>|=)\s*(-?\d*\.?\d+(?:[eE][+-]?\d+)?)$")
_HALF_DAY = re.compile(r"am/pm|a/p|上午/下午", re.IGNORECASE)
_EXPONENT = re.compile(r"[eE]([+-])")
_DATE_KINDS = frozenset({"date", "elapsed", "half_day", "subsecond"})
_SECONDS = {"h": 3600, "m": 60, "s": 1}


@dataclass(frozen=True, slots=True)
class Token:
    kind: str
    """literal, pad, fill, digit, point, comma, percent, exponent, slash, text, general or a date kind."""
    value: str


@dataclass(frozen=True, slots=True)
class Section:
    tokens: tuple[Token, ...]
    condition: tuple[str, Decimal] | None = None
    color: str | None = None
    names: DateNames = ENGLISH
    digit_shape: int = 0
    eras: bool = False
    """Years are counted by Japanese era."""
    year_offset: int = 0

    def has(self, kind: str) -> bool:
        return any(token.kind == kind for token in self.tokens)


@dataclass(frozen=True, slots=True)
class Part:
    """A piece of text and the characters whose width is kept free on either side of it."""

    text: str
    lead: str = ""
    trail: str = ""


@dataclass(frozen=True, slots=True)
class Formatted:
    text: str
    """What Excel shows; reserved widths are spaces, a repeated fill character appears once."""
    parts: tuple[Part, ...]
    """One part, or two when a fill character pushes them to opposite edges of the cell."""
    fill: str = ""
    color: str | None = None


Runs = list[tuple[str, str]]
"""Output pieces: ('text', shown), ('pad', reserved) or ('fill', repeated)."""


def format_value(value: float | str, code: str, *, date1904: bool = False) -> Formatted:
    """Format a number or a string with an Excel format code."""
    if isinstance(value, str):
        return _format_text(value, code)
    if code == "General" or not code:
        text = general(value)
        return Formatted(text, (Part(text),))
    sections = parse_format(code)
    number = _EXACT.create_decimal(repr(value))
    section, signed = _choose(sections, number)
    magnitude = _FIFTEEN.plus(abs(number))
    clock = [token.kind for token in section.tokens if token.kind in _DATE_KINDS]
    if section.has("text") and not clock and not section.has("digit"):
        text = general(value)  # a text format leaves numbers alone, with none of its own words
        return Formatted(text, (Part(text),), color=section.color)
    if clock == ["elapsed"]:  # the only way to show a negative time
        runs = _elapsed_runs(section, number)
    elif clock:
        runs = _date_runs(section, number, date1904)
        if runs is None:  # Excel shows ##### here; the number is more use to the reader
            text = general(value)
            return Formatted(text, (Part(text),))
        signed = False
    else:
        runs, vanished = _number_runs(section, magnitude, abs(value))
        signed = signed and not vanished
    if number < 0 and signed:
        runs.insert(0, ("text", "-"))
    return _assemble(runs, section)


def is_date_format(code: str) -> bool:
    """Whether numbers in this format are dates or times."""
    return any(token.kind in _DATE_KINDS for token in parse_format(code)[0].tokens)


def general(value: float, max_characters: int = 11) -> str:
    """The General format: at most eleven characters, or scientific notation."""
    number = _FIFTEEN.plus(abs(_EXACT.create_decimal(repr(value))))
    if number == 0:
        return "0"
    sign = "-" if value < 0 else ""
    exponent = number.adjusted()
    if exponent <= 10:
        decimals = max(0, max_characters - 2 - max(exponent, 0))
        rounded = _round(number, decimals)
        if (exponent >= -4 or rounded == number) and rounded.adjusted() <= 10:
            return sign + _plain(rounded)
    mantissa = _round(number.scaleb(-exponent, _EXACT), 5)
    if mantissa >= 10:
        mantissa, exponent = Decimal(1), exponent + 1
    return f"{sign}{_plain(mantissa)}E{'-' if exponent < 0 else '+'}{abs(exponent):02d}"


def rounded_general(value: float, decimals: int) -> str:
    """The General format in a column that is too narrow for all decimals."""
    text = _plain(_round(abs(_EXACT.create_decimal(repr(value))), decimals))
    return f"-{text}" if value < 0 else text


@lru_cache(maxsize=2048)
def parse_format(code: str) -> tuple[Section, ...]:
    """Split a format code into its sections."""
    return tuple(_parse_section(text) for text in _split_sections(code))


def _format_text(value: str, code: str) -> Formatted:
    if code in ("General", "@", ""):
        return Formatted(value, (Part(value),))
    sections = parse_format(code)
    section = sections[3] if len(sections) >= 4 else sections[-1]
    if len(sections) < 4 and not section.has("text"):
        return Formatted(value, (Part(value),))
    runs: Runs = [
        ("text", value) if token.kind == "text" else (_run_kind(token), token.value)
        for token in section.tokens
    ]
    return _assemble(runs, section)


def _run_kind(token: Token) -> str:
    return token.kind if token.kind in ("pad", "fill") else "text"


def _round(number: Decimal, decimals: int) -> Decimal:
    return number.quantize(Decimal(1).scaleb(-decimals), context=_EXACT)


def _plain(number: Decimal) -> str:
    text = format(number, "f")
    return text.rstrip("0").rstrip(".") if "." in text else text


# --- parsing -------------------------------------------------------------------------------------


def _split_sections(code: str) -> list[str]:
    sections, start, position = [], 0, 0
    while position < len(code):
        char = code[position]
        if char == '"':
            end = code.find('"', position + 1)
            position = len(code) if end < 0 else end
        elif char in "\\_*":
            position += 1
        elif char == ";":
            sections.append(code[start:position])
            start = position + 1
        position += 1
    return [*sections, code[start:]]


def _parse_section(text: str) -> Section:
    tokens: list[Token] = []
    condition = color = None
    names, shape, position = ENGLISH, 0, 0
    eras, year_offset = False, 0

    def add(kind: str, value: str) -> None:
        tokens.append(Token(kind, value))

    while position < len(text):
        char = text[position]
        rest = text[position:]
        if char == '"':
            end = text.find('"', position + 1)
            end = len(text) if end < 0 else end
            add("literal", text[position + 1 : end])
            position = end + 1
        elif char in "\\_*":
            add({"\\": "literal", "_": "pad", "*": "fill"}[char], text[position + 1 : position + 2])
            position += 2
        elif bracket := _BRACKET.match(rest):
            position += bracket.end()
            content = bracket[1]
            if match := _CONDITION.match(content):
                condition = (match[1], Decimal(match[2]))
            elif content.startswith("$"):
                symbol, _, language = content[1:].partition("-")
                if symbol:
                    add("literal", symbol)
                code = _language_code(language)
                if code in _SYSTEM_FORMATS:
                    return _parse_section(_SYSTEM_FORMATS[code])
                names, shape = names_for(code), _DIGIT_SHAPES.get(code >> 24, 0)
                eras = code & 0xFFFF == _JAPANESE
                year_offset = _BUDDHIST_OFFSET if code >> 16 & 0xFF == _BUDDHIST_CALENDAR else 0
            elif content and set(content.lower()) in ({"h"}, {"m"}, {"s"}):
                add("elapsed", content.lower())
            else:
                color = _color(content) or color
        elif rest[:7].lower() == "general":
            add("general", "")
            position += 7
        elif match := _HALF_DAY.match(rest):
            add("half_day", match[0])
            position += match.end()
        elif (match := _EXPONENT.match(rest)) and any(t.kind == "digit" for t in tokens):
            add("exponent", match[1])
            position += 2
        elif char.lower() in "ymdhsegb" or rest[:3].lower() == "aaa":
            length = len(rest) - len(rest.lstrip(char.lower() + char.upper()))
            add("date", rest[:length])
            position += length
        elif char == "." and rest[1:2] == "0" and _after_seconds(tokens):
            length = len(rest[1:]) - len(rest[1:].lstrip("0"))
            add("subsecond", "0" * length)
            position += 1 + length
        else:
            kind = {".": "point", ",": "comma", "%": "percent", "/": "slash", "@": "text"}.get(char)
            add("digit" if char in "0#?" else kind or "literal", char)
            position += 1
    # Letters next to digit placeholders are an unquoted unit such as "0 PCS", not a date.
    is_number = any(t.kind == "digit" for t in tokens)
    tokens = [
        t if t.kind != "date" else Token("literal", t.value) if is_number else Token("date", t.value.lower())
        for t in tokens
    ]
    return Section(tuple(tokens), condition, color, names, shape, eras, year_offset)


def _after_seconds(tokens: list[Token]) -> bool:
    last = next((t for t in reversed(tokens) if t.kind in ("date", "elapsed", "digit")), None)
    return last is not None and last.kind != "digit" and last.value[0] == "s"


def _language_code(text: str) -> int:
    try:
        return int(text.split(",")[0], 16)
    except ValueError:
        return 0


def _color(name: str) -> str | None:
    key = name.lower().replace(" ", "")
    if key in _COLORS:
        return _COLORS[key]
    if key.startswith("color") and key[5:].isdigit() and 1 <= int(key[5:]) <= 56:
        return INDEXED_COLORS[int(key[5:]) + 7]
    return None


# --- choosing a section --------------------------------------------------------------------------


def _choose(sections: tuple[Section, ...], number: Decimal) -> tuple[Section, bool]:
    """The section for a number, and whether a minus sign must be added in front of it."""
    if len(sections) > 3 or (len(sections) > 1 and sections[-1].has("text")):
        sections = sections[:3] if len(sections) > 3 else sections[:-1]
    count = len(sections)
    if count == 1:
        return sections[0], True
    if not any(section.condition for section in sections):
        if number < 0:
            return sections[1], False
        return sections[2 if count == 3 and number == 0 else 0], False
    for section in sections[:-1]:
        operator, bound = section.condition or (">", Decimal(0))
        if _holds(number, operator, bound):
            only_negative = (bound < 0 and operator in ("<", "<=", "=")) or (bound == 0 and operator == "<")
            return section, not only_negative
    if count == 2:  # "[>=0]0;(0)": what is left are the negative numbers, which the code marks itself
        operator, bound = sections[0].condition or (">", Decimal(0))
        return sections[1], bound > 0 or operator in ("=", "<>")
    last = sections[-1]
    only_negative = last.condition and last.condition[0] in ("<", "<=") and last.condition[1] <= 0
    return last, not only_negative


def _holds(number: Decimal, operator: str, bound: Decimal) -> bool:
    return {
        "<": number < bound,
        "<=": number <= bound,
        ">": number > bound,
        ">=": number >= bound,
        "=": number == bound,
        "<>": number != bound,
    }[operator]


# --- numbers -------------------------------------------------------------------------------------


def _number_runs(section: Section, number: Decimal, stored: float) -> tuple[Runs, bool]:
    """Runs for a non-negative number, and whether rounding left nothing but zeros.

    ``stored`` is the same number before rounding to 15 digits: Excel looks for fractions in binary
    floating point, which decides between neighbours such as 28 8/9 and 29.
    """
    tokens = section.tokens
    kinds = [token.kind for token in tokens]
    if "digit" not in kinds:
        return [
            ("text", general(float(number))) if t.kind in ("general", "text") else (_run_kind(t), t.value)
            for t in tokens
        ], False
    number = number.scaleb(2 * kinds.count("percent"), _EXACT)
    if slash := _fraction_slash(tokens):
        return _fraction_runs(tokens, stored * 100 ** kinds.count("percent"), slash)
    exponent_at = kinds.index("exponent") if "exponent" in kinds else len(tokens)
    point_at = kinds.index("point") if "point" in kinds[:exponent_at] else exponent_at
    whole = [i for i in range(point_at) if kinds[i] == "digit"]
    decimals = [i for i in range(point_at, exponent_at) if kinds[i] == "digit"]
    last_digit = (decimals or whole or [0])[-1]
    scaling = [i for i in range(last_digit, exponent_at) if kinds[i] == "comma"]
    grouping = [i for i in range(point_at) if kinds[i] == "comma" and whole and whole[0] < i < whole[-1]]
    number = number.scaleb(-3 * len(scaling), _EXACT)

    exponent = 0
    if exponent_at < len(tokens):
        number, exponent = _normalise(number, max(len(whole), 1), len(decimals))
    rounded = _round(number, len(decimals))
    digits, _, fraction = format(rounded, "f").partition(".")
    digits = digits.lstrip("0")
    if exponent_at < len(tokens) and rounded == 0:
        digits = "0" * max(len(whole), 1)

    placed = _place_whole(tokens, whole, digits, bool(grouping))
    placed |= _place_decimals(tokens, decimals, fraction)
    if exponent_at < len(tokens):
        placed |= _place_whole(
            tokens,
            [i for i in range(exponent_at, len(tokens)) if kinds[i] == "digit"],
            str(abs(exponent)),
            False,
        )
    runs: Runs = []
    for index, token in enumerate(tokens):
        if index in placed:
            runs += placed[index]
        elif token.kind == "exponent":
            runs.append(("text", "E" + ("-" if exponent < 0 else "+" if token.value == "+" else "")))
        elif token.kind == "comma" and (index in scaling or index in grouping):
            continue
        elif token.kind == "point" and index == point_at and not whole and digits:
            runs.append(("text", digits + "."))
        else:
            runs.append((_run_kind(token), token.value))
    return runs, rounded == 0


def _normalise(number: Decimal, whole: int, decimals: int) -> tuple[Decimal, int]:
    """Mantissa and exponent, where the exponent is a multiple of the number of whole digits."""
    if number == 0:
        return number, 0
    exponent = number.adjusted() // whole * whole
    mantissa = number.scaleb(-exponent, _EXACT)
    if _round(mantissa, decimals) >= 10**whole:
        exponent += whole
        mantissa = number.scaleb(-exponent, _EXACT)
    return mantissa, exponent


def _place_whole(tokens: tuple[Token, ...], slots: list[int], digits: str, grouped: bool) -> dict[int, Runs]:
    """Fill digit placeholders from the right; the first one takes all the digits that are left."""
    placed: dict[int, Runs] = {}
    remaining = digits
    position = 0
    for index in reversed(slots):
        take = remaining if index == slots[0] else remaining[-1:]
        remaining = remaining[: len(remaining) - len(take)]
        symbols: list[tuple[str, str]] = [("text", digit) for digit in reversed(take)]
        if not symbols:
            symbols = {"0": [("text", "0")], "?": [("pad", "0")], "#": []}[tokens[index].value]
        out: Runs = []
        for symbol in symbols:
            if grouped and position and position % 3 == 0:
                out.append((symbol[0], ","))
            out.append(symbol)
            position += 1
        placed[index] = out[::-1]
    return placed


def _place_decimals(tokens: tuple[Token, ...], slots: list[int], digits: str) -> dict[int, Runs]:
    needed = len(digits.rstrip("0"))
    for position, index in enumerate(slots):
        if tokens[index].value == "0":
            needed = max(needed, position + 1)
    placed: dict[int, Runs] = {}
    for position, index in enumerate(slots):
        if position < needed:
            placed[index] = [("text", digits[position])]
        else:
            placed[index] = [("pad", "0")] if tokens[index].value == "?" else []
    return placed


def _fraction_slash(tokens: tuple[Token, ...]) -> int:
    """Index of the slash of a fraction such as ``# ?/?`` or ``# ?/8``; 0 when there is none."""
    for index, token in enumerate(tokens[1:-1], 1):
        if token.kind == "slash" and tokens[index - 1].kind == "digit" and _is_denominator(tokens[index + 1]):
            return index
    return 0


def _is_denominator(token: Token) -> bool:
    return token.kind == "digit" or (token.kind == "literal" and token.value.isdecimal())


def _fraction_runs(tokens: tuple[Token, ...], number: float, slash: int) -> tuple[Runs, bool]:
    first = slash
    while first and tokens[first - 1].kind == "digit":
        first -= 1
    end = slash + 1
    while end < len(tokens) and _is_denominator(tokens[end]):
        end += 1
    top, bottom = list(range(first, slash)), list(range(slash + 1, end))
    whole_slots = [i for i in range(first) if tokens[i].kind == "digit"]
    fixed = "".join(tokens[i].value for i in bottom)
    whole = int(number) if whole_slots else 0
    rest = number - whole
    if any(tokens[i].kind == "literal" for i in bottom) and fixed.isdecimal() and int(fixed):
        denominator = int(fixed)
        numerator = int(rest * denominator + 0.5)
    else:
        fixed = ""
        numerator, denominator = _approximate(rest, 10 ** len(bottom) - 1)
    if whole_slots and numerator == denominator:
        whole, numerator = whole + 1, 0

    runs: Runs = []
    hidden = whole_slots and numerator == 0 and not any(tokens[i].value == "0" for i in top)
    placed = _place_whole(tokens, whole_slots, str(whole) if whole or hidden else "", False)
    if hidden:
        placed |= {i: [("pad", "0")] for i in (*top, slash, *bottom)}
    else:
        placed |= _place_whole(tokens, top, str(numerator), False)
        shown = fixed or str(denominator)
        placed |= {i: [] for i in bottom}
        placed[bottom[0]] = [("text", shown), *[("pad", "0")] * (len(bottom) - len(shown))]
    for index, token in enumerate(tokens):
        runs += placed.get(index, [(_run_kind(token), token.value)])
    return runs, not whole_slots and numerator == 0


def _approximate(number: float, limit: int) -> tuple[int, int]:
    """Last convergent of the continued fraction whose denominator fits, as Excel picks it."""
    before, current = (0, 1), (1, 0)
    rest = number
    for _ in range(40):
        step = int(rest)
        following = (step * current[0] + before[0], step * current[1] + before[1])
        if following[1] > limit:
            break
        before, current = current, following
        rest -= step
        if rest == 0:
            break
        rest = 1 / rest
    return current


# --- dates and times -----------------------------------------------------------------------------


def _elapsed_runs(section: Section, number: Decimal) -> Runs:
    """Runs for a format such as ``[h]" hours"``, which has no calendar and so no limits."""
    seconds = int(_round(_EXACT.multiply(abs(number), Decimal(86400)), 0))
    return [
        ("text", str(seconds // _SECONDS[t.value[0]]).zfill(len(t.value)))
        if t.kind == "elapsed"
        else (_run_kind(t), t.value)
        for t in section.tokens
    ]


def _date_runs(section: Section, number: Decimal, date1904: bool) -> Runs | None:
    """Runs for a date serial, or None when it lies outside Excel's calendar."""
    tokens = section.tokens
    precision = max((len(t.value) for t in tokens if t.kind == "subsecond"), default=0)
    ticks_per_second = 10**precision
    ticks = int(_round(_EXACT.multiply(number, Decimal(86400 * ticks_per_second)), 0))
    day, clock = divmod(ticks, 86400 * ticks_per_second)
    if number < 0 or day > _LAST_DAY - (1462 if date1904 else 0):
        return None
    seconds, subsecond = divmod(clock, ticks_per_second)
    hour, minute, second = seconds // 3600, seconds // 60 % 60, seconds % 60
    day_1900 = day + (1462 if date1904 else 0)
    year, month, month_day = _calendar_day(day_1900)
    weekday = (day_1900 - 1) % 7
    _, era_base, era_name, era_letter = next(era for era in _ERAS if day_1900 >= era[0])
    twelve_hour = section.has("half_day")
    names = section.names
    minutes_at = _minute_tokens(tokens)

    runs: Runs = []
    for index, token in enumerate(tokens):
        value, length = token.value, len(token.value)
        if token.kind == "elapsed":
            text = str((day * 86400 + seconds) // _SECONDS[value[0]]).zfill(length)
        elif token.kind == "subsecond":
            text = "." + str(subsecond // 10 ** (precision - length)).zfill(length)
        elif token.kind == "half_day":
            text = ((value[0], value[2]) if length == 3 else names.halves)[hour >= 12]
            if "上" in value:
                text = "下午" if hour >= 12 else "上午"
        elif token.kind != "date":
            runs.append((_run_kind(token), value))
            continue
        elif value[0] == "y":
            shown = year + section.year_offset
            text = f"{shown % 100:02d}" if length <= 2 else str(shown)
        elif value[0] == "e":
            text = str(year - era_base).zfill(min(length, 2)) if section.eras else str(year)
        elif value[0] == "b":
            text = str(year + 543) if length > 2 else f"{(year + 543) % 100:02d}"
        elif value[0] == "g":
            text = (era_letter if length == 1 else era_name[: length - 1]) if section.eras else ""
        elif value[0] == "a":
            text = (names.days_short if length == 3 else names.days)[weekday]
        elif index in minutes_at:
            text = str(minute).zfill(min(length, 2))
        elif value[0] == "m":
            text = _month_text(month, length, names)
        elif value[0] == "d":
            text = str(month_day).zfill(length) if length <= 2 else ""
            if length > 2:
                text = (names.days_short if length == 3 else names.days)[weekday]
        elif value[0] == "h":
            text = str((hour % 12 or 12) if twelve_hour else hour).zfill(min(length, 2))
        else:
            text = str(second).zfill(min(length, 2))
        runs.append(("text", text))
    return runs


def _calendar_day(serial: int) -> tuple[int, int, int]:
    """Year, month and day of a 1900-system serial, with Excel's day 0 and its 29 Feb 1900."""
    if serial == 0:
        return 1900, 1, 0
    if serial == 60:
        return 1900, 2, 29
    date = _DAY_ZERO + timedelta(days=serial - (serial > 60))
    return date.year, date.month, date.day


def _month_text(month: int, length: int, names: DateNames) -> str:
    if length <= 2:
        return str(month).zfill(length)
    if length == 3:
        return names.months_short[month - 1]
    return names.months[month - 1][:1] if length == 5 else names.months[month - 1]


def _minute_tokens(tokens: tuple[Token, ...]) -> set[int]:
    """``m`` and ``mm`` mean minutes when they are the first after hours or seconds, or right before seconds."""
    clock = [(i, t) for i, t in enumerate(tokens) if t.kind in ("date", "elapsed")]
    minutes: set[int] = set()
    waiting = False
    for place, (index, token) in enumerate(clock):
        unit = token.value[0]
        if unit == "h":
            waiting = True
        elif unit == "s":
            waiting = waiting or not minutes
        elif token.kind == "date" and token.value in ("m", "mm"):
            after = clock[place + 1][1].value[0] if place + 1 < len(clock) else ""
            if waiting or after == "s":
                minutes.add(index)
                waiting = False
    return minutes


# --- output --------------------------------------------------------------------------------------


def _assemble(runs: Runs, section: Section) -> Formatted:
    text = "".join(value if kind == "text" else "" if kind == "fill" else " " for kind, value in runs)
    sides: list[Runs] = [[]]
    fill = ""
    for kind, value in runs:
        if kind == "fill" and len(sides) == 1:
            fill = value
            sides.append([])
        else:
            sides[-1].append((kind, value))
    parts = tuple(_part(side) for side in sides)
    if section.digit_shape:
        shapes = {48 + digit: section.digit_shape + digit for digit in range(10)}
        text = text.translate(shapes)
        parts = tuple(Part(p.text.translate(shapes), p.lead, p.trail) for p in parts)
    return Formatted(text, parts, fill, section.color)


def _part(runs: Runs) -> Part:
    lead = "".join(_edge_padding(runs))
    if len(lead) == sum(len(value) for _, value in runs):
        return Part("", lead)
    trail = "".join(_edge_padding(reversed(runs)))
    text = "".join(value if kind == "text" else " " for kind, value in runs)
    return Part(text[len(lead) : len(text) - len(trail)], lead, trail[::-1])


def _edge_padding(runs: Iterator[tuple[str, str]] | Runs) -> Iterator[str]:
    """Reserved characters and plain spaces at one end."""
    for kind, value in runs:
        if value and kind == "text" and value.strip(" "):
            return
        yield value
