"""Finds the encoding of text files. A wrong guess silently turns £ into Ł, so guesses are careful."""

import codecs
import re
from collections.abc import Callable

from charset_normalizer import from_bytes

from app.extractors.spreadsheet.errors import damaged

_BOMS = ((b"\xef\xbb\xbf", "utf-8"), (b"\xff\xfe\x00\x00", "utf-32-le"), (b"\x00\x00\xfe\xff", "utf-32-be"),
         (b"\xff\xfe", "utf-16-le"), (b"\xfe\xff", "utf-16-be"))  # fmt: skip
_CONTROLS = bytes({*range(32)} - {*b"\t\n\v\f\r"})
"""Bytes that never occur in text, apart from the odd one in exports of old systems."""
_SAMPLE_BYTES = 100_000
_HIGH = re.compile(rb"[\x80-\xff]+")
_UTF8_CHARACTER = re.compile(rb"[\xc2-\xdf][\x80-\xbf]|[\xe0-\xef][\x80-\xbf]{2}|[\xf0-\xf4][\x80-\xbf]{3}")
_WESTERN = frozenset(
    "ÀÁÂÃÄÅÆÇÈÉÊËÌÍÎÏÑÒÓÔÕÖØÙÚÛÜßàáâãäåæçèéêëìíîïñòóôõöøùúûüœŒ€£§©®°±²³´µ·º½¼¾×–—‘’“”„•…™«»¿¡\u00a0"
)
_NOT_WESTERN = re.compile(r"[šžŠŽ]|œæ|(?<=[^\W\d_])[¹³¿£¼¾¥¯ºªþðý](?=[^\W\d_])")
"""What Polish, Czech, Romanian or Turkish text looks like when it is read as Western European."""
_PAIR = re.compile(rb"[\x81-\xfe][\x40-\xfe]")


def decode(data: bytes, declared: str | None = None) -> str:
    """Decode text. Bytes that make no sense are replaced, never fatal.

    ``declared`` is what the file says about itself. It counts for less than text that is valid
    UTF-8, because templates often name the wrong encoding.
    """
    for mark, encoding in _BOMS:
        if data.startswith(mark):
            return data[len(mark) :].decode(encoding, "replace")
    if (encoding := _wide_encoding(data)) is not None:
        return data.decode(encoding, "replace")
    printable = data.translate(None, _CONTROLS)
    if len(printable) < 0.99 * len(data):
        raise damaged("This file is neither a spreadsheet nor readable text.")
    data = printable
    try:
        return data.decode("utf-8")
    except UnicodeDecodeError:
        if _is_damaged_utf8(data):
            return data.decode("utf-8", _MIXED)
    return data.decode(_known(declared) or _code_page(data[:_SAMPLE_BYTES]), "replace")


def _known(declared: str | None) -> str | None:
    """Python's name for a declared code page, or None when it says nothing useful."""
    try:
        name = codecs.lookup(declared or "").name
    except (LookupError, ValueError):
        return None
    # Browsers read these as their larger Windows relatives, and exports count on that.
    name = {"iso8859-1": "cp1252", "ascii": "cp1252", "gb2312": "gb18030", "gbk": "gb18030",
            "shift_jis": "cp932", "euc_kr": "cp949"}.get(name, name)  # fmt: skip
    return None if name.startswith("utf") else name


def _wide_encoding(data: bytes) -> str | None:
    """UTF-16 without a byte order mark: in ordinary text every other byte is often zero."""
    sample = data[:4096]
    half = max(1, len(sample) // 2)
    if sample[1::2].count(0) > 0.3 * half and sample[::2].count(0) < 0.05 * half:
        return "utf-16-le"
    if sample[::2].count(0) > 0.3 * half and sample[1::2].count(0) < 0.05 * half:
        return "utf-16-be"
    return None


def _is_damaged_utf8(data: bytes) -> bool:
    """Whether a few bad bytes stand among many good characters: a cut-off file or a pasted line."""
    good = [len(character) for character in _UTF8_CHARACTER.findall(data)]
    return len(good) > 4 * (sum(map(len, _HIGH.findall(data))) - sum(good))


def _decode_stray(error: UnicodeError) -> tuple[str, int]:
    """A single bad byte is a letter from a Western file; several are the rest of a cut character."""
    stray = error.object[error.start : error.end]
    return stray.decode("cp1252", "replace") if len(stray) == 1 else "\ufffd", error.end


_MIXED = "utf-8-with-strays"
codecs.register_error(_MIXED, _decode_stray)


def _code_page(sample: bytes) -> str:
    """The most likely one of the encodings that were in use before Unicode."""
    sample = re.sub(rb"([\x80-\xff])\1{2,}", rb"\1", sample)  # rulers made of dashes say nothing
    runs = _HIGH.findall(sample)
    western = [char for char in sample.decode("cp1252", "replace") if ord(char) > 127]
    share = sum(char in _WESTERN for char in western) / max(1, len(western))
    # In Latin text the special letters stand alone among plain ones; other scripts are all special.
    run_length = sum(map(len, runs)) / max(1, len(runs))
    if share < 0.9 or run_length >= 2:
        scripts = _SCRIPTS if run_length >= 2.5 else _EAST_ASIAN
        scores = {encoding: score(sample, encoding) for encoding, score in scripts.items()}
        best = max(scores, key=scores.__getitem__)
        if scores[best] >= 0.6:
            return best
    return _latin_code_page(sample)


def _latin_code_page(sample: bytes) -> str:
    matches = from_bytes(sample, cp_isolation=["cp1252", "cp1250", "cp1254"], preemptive_behaviour=False)
    others = [match for match in matches if match.encoding != "cp1252"]
    text = sample.decode("cp1252", "replace")
    if not others or not (
        "\ufffd" in text
        or _NOT_WESTERN.search(text)
        or any(m.encoding == "cp1252" and m.chaos > others[0].chaos for m in matches)
    ):
        return "cp1252"
    return others[0].encoding


Score = Callable[[bytes, str], float]
"""Share of the special characters that are common ones when a sample is read in this encoding."""


def _letters(common: str) -> Score:
    wanted = frozenset(common)

    def score(sample: bytes, encoding: str) -> float:
        found = [char for char in sample.decode(encoding, "replace") if ord(char) > 127]
        return sum(char in wanted for char in found) / max(1, len(found))

    return score


def _pairs(common: bytes, minimum: int = 1) -> Score:
    """For encodings with two bytes per character, which keep their common characters together."""
    wanted = re.compile(common)

    def score(sample: bytes, encoding: str) -> float:
        try:
            # A sample can end in the middle of a character.
            codecs.getincrementaldecoder(encoding)().decode(sample)
        except UnicodeDecodeError:
            return 0.0
        pairs = _PAIR.findall(sample)
        if len(pairs) < minimum:
            return 0.0
        return sum(wanted.match(pair) is not None for pair in pairs) / len(pairs)

    return score


_EAST_ASIAN: dict[str, Score] = {
    # Korean syllables lie where Chinese has its first half, so only longer texts can tell.
    "cp949": _pairs(rb"[\xa1-\xa3\xb0-\xc8][\xa1-\xfe]", minimum=8),
    "gb18030": _pairs(rb"[\xa1-\xa3\xb0-\xd7][\xa1-\xfe]"),
    "big5": _pairs(rb"[\xa1-\xc6]"),
    "cp932": _pairs(rb"[\x81-\x83\x88-\x97]"),
}
_SCRIPTS = _EAST_ASIAN | {
    "cp1251": _letters("оеаинтсрвлкмдпуяыьбгзчйОЕАИНТСРВЛКМДП№"),
    "cp1256": _letters("اليونمرتبةدعفسقكحجأشطصخإهى"),
    "cp1253": _letters("αοιεητσνυρπκλμςάόίέήύγδΑΕΤΠΣΚ"),
    "cp1255": _letters("יולהאמרבתשנםדקעחפכצגטןך"),
    "cp874": _letters("านรกเงอมย่้ลวดทสตะปบคีิัแใไหชุู็์ขพผจถโ"),
}
"""Encodings of other scripts; of equal ones the first wins."""
