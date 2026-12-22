"""What counts as empty, and which strings convert to which type.

This is the single definition. `app/db/casting_sql.py` turns the same patterns into SQL so whole tables can be
checked at once, and tests/db/test_casting_sql.py proves the two agree. `[0-9]` is used rather than `\\d`,
which also matches non-Latin digits in Python.
"""
import re
from dataclasses import dataclass
from datetime import date

# Everything Python's str.strip() removes. PostgreSQL's btrim() removes only spaces unless told otherwise.
WHITESPACE = "".join(chr(c) for c in range(0x3001) if chr(c).isspace())

INTEGER = r"[+-]?[0-9]+"
DECIMAL = r"[+-]?([0-9]+([.][0-9]+)?|[.][0-9]+)"
LEADING_ZERO = r"[+-]?0[0-9].*"
TRUE_WORDS = ("y", "yes", "true", "t", "1")
FALSE_WORDS = ("n", "no", "false", "f", "0")
MONTHS = ("Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec")


@dataclass(frozen=True)
class DateFormat:
    pattern: str
    day: int            # 1-based position where each part starts
    month: int
    year: int
    named_month: bool = False
    swapped: str | None = None  # the format with day and month the other way round


DATE_FORMATS = {
    "DD/MM/YYYY": DateFormat("[0-9]{2}/[0-9]{2}/[0-9]{4}", 1, 4, 7, swapped="MM/DD/YYYY"),
    "MM/DD/YYYY": DateFormat("[0-9]{2}/[0-9]{2}/[0-9]{4}", 4, 1, 7, swapped="DD/MM/YYYY"),
    "DD-MM-YYYY": DateFormat("[0-9]{2}-[0-9]{2}-[0-9]{4}", 1, 4, 7, swapped="MM-DD-YYYY"),
    "MM-DD-YYYY": DateFormat("[0-9]{2}-[0-9]{2}-[0-9]{4}", 4, 1, 7, swapped="DD-MM-YYYY"),
    "YYYY-MM-DD": DateFormat("[0-9]{4}-[0-9]{2}-[0-9]{2}", 9, 6, 1),
    "DD-Mon-YYYY": DateFormat(f"[0-9]{{2}}-({'|'.join(MONTHS)})-[0-9]{{4}}", 1, 4, 8, named_month=True),
}


def clean(value: str | None, empty_values: tuple[str, ...] = ()) -> str | None:
    """Trim a raw value. Returns None when it counts as empty."""
    trimmed = (value or "").strip(WHITESPACE)
    return None if not trimmed or trimmed in {e.strip(WHITESPACE) for e in empty_values} else trimmed


def converts(value: str, type_: str, format_: str | None = None) -> bool:
    """Can this trimmed, non-empty value become the given type?"""
    if type_ == "integer":
        return re.fullmatch(INTEGER, value) is not None
    if type_ == "decimal":
        return re.fullmatch(DECIMAL, value) is not None
    if type_ == "boolean":
        return value.lower() in TRUE_WORDS + FALSE_WORDS
    if type_ == "date":
        return _is_date(value, DATE_FORMATS[format_])
    return True


def _is_date(value: str, f: DateFormat) -> bool:
    if not re.fullmatch(f.pattern, value):
        return False

    def part(start: int, length: int) -> str:
        return value[start - 1:start - 1 + length]

    month = MONTHS.index(part(f.month, 3)) + 1 if f.named_month else int(part(f.month, 2))
    try:
        date(int(part(f.year, 4)), month, int(part(f.day, 2)))
    except ValueError:
        return False
    return True


def has_leading_zero(value: str) -> bool:
    """True for 000123 and 07.5; false for 0 and 0.5."""
    return re.fullmatch(LEADING_ZERO, value, re.DOTALL) is not None
