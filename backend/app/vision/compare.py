"""Whether two readings of the same page say the same."""

import unicodedata
from collections import Counter
from collections.abc import Iterable

from app.schemas.layout import PageLayout

_MISREAD = 0.03  # the share of the text that a good reader may get wrong


def same_text(layout: PageLayout, reading: PageLayout) -> bool:
    """Whether the AI read what the file itself says, apart from a few single characters.

    The order of the text does not count. Every line has to be there, because a faulty font can spoil
    a single heading, or only the digits, on a page that is right otherwise.
    """
    lines = [_pieces(text) for text in _texts(layout)]
    known, read = sum(lines, Counter()), sum(map(_pieces, _texts(reading)), Counter())
    if not known or not read:
        return False
    if any((line & read).total() < 0.5 * line.total() for line in lines):
        return False
    return 2 * (known & read).total() >= (1 - _MISREAD) * (known.total() + read.total())


def _texts(layout: PageLayout) -> Iterable[str]:
    return (element.text for element in layout.elements if element.type in ("text", "image") and element.text)


def _pieces(text: str) -> Counter[str]:
    """Every three neighbouring characters of every word, where a word begins and ends with a space."""
    words = (f" {word} " for word in unicodedata.normalize("NFKC", text).casefold().split())
    return Counter(word[i : i + 3] for word in words for i in range(len(word) - 2))
