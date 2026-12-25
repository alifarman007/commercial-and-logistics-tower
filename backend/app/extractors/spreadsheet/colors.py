"""Spreadsheet colours: the indexed palette, theme colours, tints and blends. All are ``#rrggbb``."""

import re

from openpyxl.styles.colors import COLOR_INDEX

INDEXED_COLORS = tuple("#" + color[-6:].lower() for color in COLOR_INDEX[:64])
"""The default palette. 0-7 repeat 8-15; the palette of a workbook can replace it."""

OFFICE_THEME = (
    "#ffffff", "#000000", "#eeece1", "#1f497d", "#4f81bd", "#c0504d",
    "#9bbb59", "#8064a2", "#4bacc6", "#f79646", "#0000ff", "#800080",
)  # fmt: skip
"""Colours a cell gets by theme index when the workbook has no theme part."""

_HLS = 240
_HEX = re.compile(r"[0-9a-fA-F]{6}$")


def from_hex(value: str | None) -> str | None:
    """Accept ``RRGGBB`` or ``AARRGGBB``. Excel ignores the alpha byte in cells."""
    if not value or not (match := _HEX.search(value)) or len(value.lstrip("#")) not in (6, 8):
        return None
    return "#" + match[0].lower()


def channels(color: str) -> tuple[int, int, int]:
    return int(color[1:3], 16), int(color[3:5], 16), int(color[5:7], 16)


def from_channels(red: float, green: float, blue: float) -> str:
    return "#" + "".join(f"{min(255, max(0, round(c))):02x}" for c in (red, green, blue))


def tinted(color: str, tint: float) -> str:
    """Lighten (positive) or darken (negative) a colour, to the same shade Excel shows.

    Excel works in whole numbers on Windows' 0-240 hue, lightness and saturation scale; ordinary
    HLS arithmetic is off by one or two steps.
    """
    if not tint:
        return color
    hue, light, saturation = _to_hls(*channels(color))
    # Files store 0.34998... for 35 %; the small addition makes up for that before rounding down.
    light = int((light * (1 + tint) if tint < 0 else light * (1 - tint) + _HLS * tint) + 0.01)
    return _from_hls(hue, light, saturation)


def _to_hls(red: int, green: int, blue: int) -> tuple[int, int, int]:
    high, low = max(red, green, blue), min(red, green, blue)
    light = ((high + low) * _HLS + 255) // 510
    if high == low:
        return 0, light, 0
    spread = high - low
    total = high + low if light <= _HLS // 2 else 510 - high - low
    saturation = (spread * _HLS + total // 2) // total
    red_gap, green_gap, blue_gap = (
        ((high - channel) * (_HLS // 6) + spread // 2) // spread for channel in (red, green, blue)
    )
    if red == high:
        hue = blue_gap - green_gap
    elif green == high:
        hue = _HLS // 3 + red_gap - blue_gap
    else:
        hue = 2 * _HLS // 3 + green_gap - red_gap
    return hue % _HLS, light, saturation


def _from_hls(hue: int, light: int, saturation: int) -> str:
    if not saturation:
        return from_channels(*[(light * 255 + _HLS // 2) // _HLS] * 3)
    if light <= _HLS // 2:
        upper = (light * (_HLS + saturation) + _HLS // 2) // _HLS
    else:
        upper = light + saturation - (light * saturation + _HLS // 2) // _HLS
    lower = 2 * light - upper

    def channel(position: int) -> int:
        position %= _HLS
        if position < _HLS // 6:
            part = lower + ((upper - lower) * position + _HLS // 12) // (_HLS // 6)
        elif position < _HLS // 2:
            part = upper
        elif position < 2 * _HLS // 3:
            part = lower + ((upper - lower) * (2 * _HLS // 3 - position) + _HLS // 12) // (_HLS // 6)
        else:
            part = lower
        return (part * 255 + _HLS // 2) // _HLS

    return from_channels(channel(hue + _HLS // 3), channel(hue), channel(hue - _HLS // 3))


def blend(first: str, second: str, share: float) -> str:
    """Mix two colours; ``share`` is the part of the first one."""
    pairs = zip(channels(first), channels(second), strict=True)
    return from_channels(*(a * share + b * (1 - share) for a, b in pairs))


def blend_light(first: str, second: str, share: float) -> str:
    """Mix two colours as light, the way drawings define their shades and tints."""
    pairs = zip(channels(first), channels(second), strict=True)
    return from_channels(*(255 * _encoded(_light(a) * share + _light(b) * (1 - share)) for a, b in pairs))


def _light(channel: int) -> float:
    part = channel / 255
    return part / 12.92 if part <= 0.04045 else ((part + 0.055) / 1.055) ** 2.4


def _encoded(light: float) -> float:
    return light * 12.92 if light <= 0.0031308 else 1.055 * light ** (1 / 2.4) - 0.055
