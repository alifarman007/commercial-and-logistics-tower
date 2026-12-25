"""Conversion of written dates to the serial numbers spreadsheets calculate with."""

from datetime import date, datetime, time

_EPOCH_1900 = datetime(1899, 12, 30)
_EPOCH_1904 = datetime(1904, 1, 1)


def iso_to_serial(text: str, date1904: bool = False) -> float | None:
    """Serial for an ISO 8601 date, time or both; None when the text is something else."""
    text = text.strip().removesuffix("Z")
    epoch = _EPOCH_1904 if date1904 else _EPOCH_1900
    try:
        moment = datetime.fromisoformat(text)
    except ValueError:
        try:
            clock = time.fromisoformat(text)
        except ValueError:
            return None
        return (clock.hour * 3600 + clock.minute * 60 + clock.second + clock.microsecond / 1e6) / 86400
    serial = (moment.replace(tzinfo=None) - epoch).total_seconds() / 86400
    if not date1904 and moment.date() < date(1900, 3, 1):
        serial -= 1  # Excel counts a 29 February 1900 that never was
    return serial if serial >= 0 else None
