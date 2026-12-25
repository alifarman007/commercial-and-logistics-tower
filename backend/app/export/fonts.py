"""Font knowledge shared by the extractors and exporters, independent of installed fonts."""

import re
import unicodedata

# Advance widths in 1/1000 em for U+0020..U+007E (Adobe core font metrics).
_HELVETICA = (
    278, 278, 355, 556, 556, 889, 667, 191, 333, 333, 389, 584, 278, 333, 278, 278, 556, 556, 556, 556, 556,
    556, 556, 556, 556, 556, 278, 278, 584, 584, 584, 556, 1015, 667, 667, 722, 722, 667, 611, 778, 722, 278,
    500, 667, 556, 833, 722, 778, 667, 778, 722, 667, 611, 722, 667, 944, 667, 667, 611, 278, 278, 278, 469,
    556, 333, 556, 556, 500, 556, 556, 278, 556, 556, 222, 222, 500, 222, 833, 556, 556, 556, 556, 333, 500,
    278, 556, 500, 722, 500, 500, 500, 334, 260, 334, 584,
)  # fmt: skip
_HELVETICA_BOLD = (
    278, 333, 474, 556, 556, 889, 722, 238, 333, 333, 389, 584, 278, 333, 278, 278, 556, 556, 556, 556, 556,
    556, 556, 556, 556, 556, 333, 333, 584, 584, 584, 611, 975, 722, 722, 722, 722, 667, 611, 778, 722, 278,
    556, 722, 611, 833, 722, 778, 667, 778, 722, 667, 611, 722, 667, 944, 667, 667, 611, 333, 278, 333, 584,
    556, 333, 556, 611, 556, 611, 556, 333, 611, 611, 278, 278, 556, 278, 889, 611, 611, 611, 611, 389, 556,
    333, 611, 556, 778, 556, 556, 500, 389, 280, 389, 584,
)  # fmt: skip
_TIMES = (
    250, 333, 408, 500, 500, 833, 778, 180, 333, 333, 500, 564, 250, 333, 250, 278, 500, 500, 500, 500, 500,
    500, 500, 500, 500, 500, 278, 278, 564, 564, 564, 444, 921, 722, 667, 667, 722, 611, 556, 722, 722, 333,
    389, 722, 611, 889, 722, 722, 556, 722, 667, 556, 611, 722, 722, 944, 722, 722, 611, 333, 278, 333, 469,
    500, 333, 444, 500, 444, 500, 444, 333, 500, 500, 278, 278, 500, 278, 778, 500, 500, 500, 500, 333, 389,
    278, 500, 500, 722, 500, 500, 444, 480, 200, 480, 541,
)  # fmt: skip
_TIMES_BOLD = (
    250, 333, 555, 500, 500, 1000, 833, 278, 333, 333, 500, 570, 250, 333, 250, 278, 500, 500, 500, 500, 500,
    500, 500, 500, 500, 500, 333, 333, 570, 570, 570, 500, 930, 722, 667, 722, 722, 667, 611, 778, 778, 389,
    500, 778, 667, 944, 722, 778, 611, 778, 722, 556, 667, 722, 722, 1000, 722, 722, 667, 333, 278, 333, 581,
    500, 333, 500, 556, 444, 556, 444, 333, 500, 556, 278, 333, 556, 278, 833, 556, 500, 556, 556, 444, 389,
    333, 556, 500, 722, 500, 500, 444, 394, 220, 394, 520,
)  # fmt: skip

# Empty room left and right of the ink in 1/1000 em, for the same characters.
_SIDE_ROOM = {
    "sans-serif": (
        (
            0, 86, 46, 10, 36, 58, 43, 44, 61, 61, 31, 56, 83, 32, 91, 0, 42, 109, 30, 42, 13, 42, 38, 47,
            41, 42, 90, 83, 55, 56, 55, 44, 54, -1, 73, 50, 77, 79, 82, 53, 80, 93, 29, 73, 73, 74, 76, 48,
            77, 43, 79, 45, 23, 79, 5, 12, 5, 3, 20, 68, 0, 19, 27, -15, 44, 36, 65, 39, 34, 37, 9, 32, 66,
            66, -46, 66, 64, 66, 66, 33, 66, 35, 65, 31, 18, 64, 13, 3, 8, 16, 20, 28, 92, 23, 42,
        ),
        (
            0, 83, 47, 13, 47, 61, 23, 47, 36, 36, 35, 56, 89, 31, 87, 0, 48, 183, 53, 45, 48, 40, 46, 45,
            44, 44, 88, 89, 55, 56, 55, 50, 36, -1, 53, 40, 53, 54, 46, 63, 80, 90, 78, 2, 35, 76, 82, 45,
            43, 37, 13, 52, 20, 80, 8, 12, 7, 8, 25, 16, 0, 65, 26, -11, 106, 43, 41, 9, 72, 41, -34, 67,
            68, 68, 69, 4, 70, 64, 69, 37, 40, 72, -14, 39, 8, 72, 12, 8, 8, 9, 21, 23, 92, 28, 42,
        ),
    ),
    "serif": (
        (
            0, 111, 65, 18, 53, 35, 37, 40, 41, 22, 71, 18, 54, 41, 71, 2, 36, 118, 21, 41, 16, 48, 43, 37,
            61, 40, 86, 69, 18, 18, 18, 45, 47, 8, 17, 36, 17, 21, 16, 35, 17, 25, 21, 17, 20, 17, -13, 35,
            17, 35, 17, 63, 30, 5, 9, 13, 7, 9, 13, 82, 2, 37, 18, -8, 58, 36, -2, 34, 33, 37, 39, 30, 7,
            30, -77, 8, 30, 9, 6, 34, -3, 33, 7, 49, 10, 1, 8, 6, 13, 6, 20, 138, 79, 86, 10,
        ),
        (
            0, 111, 66, 18, 50, 35, 31, 42, 22, 41, 70, 20, 51, 40, 71, -2, 36, 122, 42, 83, 35, 66, 39, 44,
            58, 43, 83, 63, 21, 19, 21, 40, 25, 11, 55, 35, 38, 23, 41, 14, 20, 24, 6, -8, 22, 21, 14, 38,
            35, 38, -9, 54, 25, 11, 12, 8, 12, 14, 28, 36, -2, 82, 19, -9, 115, 2, 35, 33, -2, 28, -102, 18,
            6, 25, 83, -6, 21, 5, 4, 35, 34, 0, -6, 35, -1, 2, 9, 9, 12, 6, 16, 69, 81, 121, 10,
        ),
    ),
    "monospace": (
        (
            0, 240, 130, 91, 111, 91, 124, 235, 295, 147, 110, 70, 146, 91, 225, 112, 112, 111, 83, 95, 104,
            96, 134, 103, 113, 134, 225, 152, 48, 49, 72, 134, 105, 8, 42, 62, 77, 43, 78, 62, 52, 112, 83,
            43, 63, 12, 22, 51, 87, 51, 43, 90, 70, 41, 8, 18, 39, 48, 104, 280, 111, 154, 111, 0, 217, 70,
            22, 84, 62, 63, 105, 61, 42, 92, 88, 93, 91, 10, 53, 71, 22, 63, 84, 101, 71, 44, 29, 27, 49,
            73, 116, 198, 279, 197, 91,
        ),
        (
            0, 240, 131, 92, 112, 90, 101, 235, 140, 288, 114, 70, 248, 91, 225, 111, 112, 112, 120, 100,
            120, 100, 87, 120, 112, 89, 225, 225, 72, 49, 48, 110, 120, 7, 57, 63, 42, 77, 43, 35, 46, 111,
            15, 25, 57, 6, 37, 49, 56, 49, 7, 90, 71, 39, 7, 20, 38, 49, 101, 152, 112, 278, 111, 0, 216,
            58, 58, 63, 17, 77, 56, 38, 47, 89, 198, 28, 90, 7, 58, 71, 58, 17, 56, 101, 71, 57, 29, 28, 48,
            26, 109, 197, 279, 197, 91,
        ),
    ),
}  # fmt: skip

# Characters outside ASCII that are not about as wide as a letter: their width in Arial and in Times New
# Roman (Bengali and Hindi: Nirmala UI), then the empty room left and right of the ink, in 1/1000 em.
_SPECIAL = {
    "\u00a0": (278, 250, 0, 0), "·": (333, 333, 116, 117), "•": (350, 350, 53, 50), "–": (556, 500, 0, 0),
    "—": (1000, 1000, 0, 0), "\u2010": (333, 333, 41, 40), "\u2011": (333, 333, 41, 40),
    "\u2212": (584, 564, 56, 56), "…": (1000, 1000, 117, 116), "\u2018": (222, 333, 63, 58),
    "\u2019": (222, 333, 53, 67), "\u201a": (222, 333, 53, 67), "“": (333, 444, 41, 39),
    "”": (333, 444, 35, 45), "„": (333, 444, 35, 45), "‹": (333, 333, 45, 62), "›": (333, 333, 45, 67),
    "°": (400, 400, 63, 67), "©": (737, 760, 1, 0), "®": (737, 760, 1, 0), "™": (1000, 980, 110, 129),
    "¹": (333, 300, 52, 101), "²": (333, 300, 12, 17), "³": (333, 300, 16, 18), "¼": (834, 750, 52, 15),
    "½": (834, 750, 52, 18), "¾": (834, 750, 16, 15), "‰": (1000, 1000, 18, 18), "æ": (889, 667, 33, 40),
    "Æ": (1000, 889, 1, 55), "œ": (944, 722, 40, 37), "Œ": (1000, 889, 63, 32), "ı": (278, 278, 97, 93),
    "ł": (222, 278, 1, 4), "→": (1000, 1000, 39, 39), "←": (1000, 1000, 39, 39), "●": (604, 604, 87, 87),
    "○": (604, 604, 87, 87), "■": (604, 604, 71, 72), "□": (604, 604, 71, 72), "☐": (861, 861, 81, 80),
    "☑": (861, 861, 81, 80), "☒": (861, 861, 81, 80), "✓": (749, 749, 46, 46), "✔": (801, 801, 46, 46),
    "।": (432, 432, 230, 121), "০": (651, 651, 73, 73), "১": (515, 515, 49, 74), "২": (668, 668, 59, 39),
    "৩": (756, 756, 64, 63), "৪": (639, 639, 68, 68), "৫": (747, 747, 73, 59), "৬": (829, 829, 49, 59),
    "৭": (637, 637, 66, 59), "৮": (764, 764, 59, 10), "৯": (688, 688, 73, 34), "०": (519, 519, 58, 58),
    "१": (461, 461, 67, 59), "२": (547, 547, 53, 79), "३": (524, 524, 58, 70), "४": (588, 588, 53, 53),
    "५": (610, 610, 74, 0), "६": (613, 613, 70, 13), "७": (656, 656, 58, 57), "८": (580, 580, 63, 50),
    "९": (566, 566, 58, 49),
}  # fmt: skip


def text_width(text: str, font_size: float, *, category: str = "sans-serif", bold: bool = False) -> float:
    """Estimated advance width of one line of text, in the unit of ``font_size``."""
    if category == "monospace":
        table = None
    elif category == "serif":
        table = _TIMES_BOLD if bold else _TIMES
    else:
        table = _HELVETICA_BOLD if bold else _HELVETICA
    total = 0
    for char in text:
        code = ord(char)
        if unicodedata.combining(char) or unicodedata.category(char) in ("Mn", "Me", "Cf"):
            continue
        if unicodedata.east_asian_width(char) in ("W", "F"):
            total += 1000
        elif table is None:
            total += 600
        elif 32 <= code <= 126:
            total += table[code - 32]
        elif char in _SPECIAL:
            total += _SPECIAL[char][category == "serif"]
        else:
            base = _base_letter(char)
            total += table[base - 32] if 32 <= base <= 126 else 560
    return total * font_size / 1000


def side_room(text: str, category: str = "sans-serif") -> tuple[float, float]:
    """Empty room at the left and right end of a line in font sizes: its ink is narrower than its width.

    That is little for a line, but half of the width of a lone "1".
    """
    text = text.strip()
    return (_room(text[0], category, 0), _room(text[-1], category, 1)) if text else (0.0, 0.0)


def _room(char: str, category: str, side: int) -> float:
    if char in _SPECIAL:
        width, _, *rooms = _SPECIAL[char]
        return (max(0, 600 - width + sum(rooms)) / 2 if category == "monospace" else rooms[side]) / 1000
    tables, base = _SIDE_ROOM.get(category), _base_letter(char)
    return tables[side][base - 32] / 1000 if tables and 32 <= base <= 126 else 0.0


def _base_letter(char: str) -> int:
    """Code of a letter without its accent. Accented Latin letters are as wide as their base letter."""
    return ord(unicodedata.normalize("NFD", char)[0])


_SERIF = (
    "times", "serif", "georgia", "garamond", "cambria", "roman", "nimbusrom", "bookman", "bookantiqua",
    "schoolbook", "palatino", "minion", "song", "simsun", "ming", "mincho", "batang", "caslon", "didot",
    "bodoni", "baskerville", "century", "antiqua", "tinos", "constantia", "perpetua", "goudy", "sabon",
    "charter", "caladea", "rockwell", "clarendon", "sylfaen", "cmr",
)  # fmt: skip
_MONO = (
    "courier", "mono", "consol", "nimbusmon", "typewriter", "lettergothic", "ocrb", "ocra", "menlo",
    "cousine", "fixed", "cmtt", "sourcecode", "cascadia",
)  # fmt: skip
_CURSIVE = (
    "script", "handwriting", "cursive", "brush", "comic", "calligraph", "chancery", "corsiva", "zapfino",
    "signature",
)  # fmt: skip
# "Avenir Book" and "Helvetica Neue Roman" are weights of sans-serif fonts, not book typefaces.
_WEIGHTS = re.compile(r"(book|roman|regular|medium|light|italic|oblique|bold|mt|ps|std|pro)+$")


def font_category(name: str | None) -> str:
    """Closest CSS generic family for a font name."""
    key = re.sub(r"[^\w]|_", "", (name or "").lower()).replace("monotype", "")
    if any(word in key for word in _MONO):
        return "monospace"
    if any(word in key for word in _CURSIVE):
        return "cursive"
    key = _WEIGHTS.sub("", key) or key
    if "sans" not in key and "centurygothic" not in key and any(word in key for word in _SERIF):
        return "serif"
    return "sans-serif"


# Fonts with the same metrics, for machines that do not have the original.
_SUBSTITUTES = {
    "arial": "'Liberation Sans', Arimo, Helvetica",
    "helvetica": "Arial, 'Liberation Sans', Arimo",
    "calibri": "Carlito",
    "cambria": "Caladea",
    "timesnewroman": "'Liberation Serif', Tinos, Times",
    "times": "'Times New Roman', 'Liberation Serif', Tinos",
    "couriernew": "'Liberation Mono', Cousine, Courier",
    "courier": "'Courier New', 'Liberation Mono', Cousine",
}
_GENERIC = {
    "sans-serif": "Arial, 'Liberation Sans', Helvetica, sans-serif",
    "serif": "'Times New Roman', 'Liberation Serif', serif",
    "monospace": "'Courier New', 'Liberation Mono', monospace",
    "cursive": "'Segoe Script', 'Bradley Hand', cursive",
}


def css_font_stack(family: str | None, category: str) -> str:
    """A safe CSS ``font-family`` value: source font, metric twin, then a generic family."""
    parts = []
    safe = "".join(c for c in family or "" if c.isalnum() or c in " -_").strip()
    if safe:
        parts.append(f"'{safe}'")
        twin = _SUBSTITUTES.get(safe.lower().replace(" ", "").replace("-", ""))
        if twin:
            parts.append(twin)
    parts.append(_GENERIC[category])
    return ", ".join(parts)
