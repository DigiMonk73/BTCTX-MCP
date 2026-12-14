"""
Reading an exchange's file cell by cell (B5b): its rows, its header, and the
numbers and moments exchanges write ("-$1,234.56", "(1.50)", "0.01 BTC",
"Jan 15 2025 06:37:33", "2025-12-30 23:22:22 PST", "2024-11-16
17:39:46+00"). What a cell can't say for sure is refused, never guessed.
"""

from __future__ import annotations

import csv
import re
from collections.abc import Iterable
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from decimal import ROUND_HALF_EVEN, Decimal, InvalidOperation
from zoneinfo import ZoneInfo

from backend.schemas.csv_import import CSVParseError
from backend.services.calculation import CENT, SAT, btc_text
from backend.services.csv_import import (
    cell_over_lines,
    decoded,
    named_twice,
    rows_said,
    strict_rows,
    unreadable_csv,
)
from backend.services.river_import import FileRow

# The header is looked for among a file's first rows: an exchange may write
# its name and address above it (Swan, Coinbase)
HEADER_SEARCH = 30
# A mapping's zone for a file whose every date carries its own
ZONE_IN_DATES = "dates"

Records = list[tuple[int, list[str]]]


@dataclass
class FileRead:
    """What a mapping read from a file: its events, its errors and
    warnings, and how many rows of data the file has."""
    rows: list[FileRow] = field(default_factory=list)
    errors: list[CSVParseError] = field(default_factory=list)
    warnings: list[CSVParseError] = field(default_factory=list)
    total_rows: int = 0


def records(content: bytes) -> Records | CSVParseError:
    """The file's rows, each with its number as a spreadsheet shows it (the
    first row is 1), blank rows left out; or what stops it being read.
    UTF-8, with or without a byte-order mark, else Latin-1, as the CSV
    import reads a file (decoded)."""
    try:
        numbered = list(enumerate(strict_rows(decoded(content)), start=1))  # a stray quote refuses the file (#952)
    except csv.Error as exc:
        return unreadable_csv(exc)
    # The header, among the first rows, isn't known yet: a column is named by its letter
    over_lines = cell_over_lines(numbered)
    if over_lines:
        return over_lines
    return [(number, cells) for number, cells in numbered if any(c.strip() for c in cells)]


class Header:
    """A file's header row: its number, and each column's place by its name (any case)."""

    def __init__(self, number: int, cells: list[str]):
        self.number = number
        self.names = [c.strip() for c in cells]
        self.places: dict[str, int] = {}
        for place, name in enumerate(self.names):
            self.places.setdefault(name.lower(), place)

    def place(self, names: Iterable[str]) -> int | None:
        """The place of the first of `names` the header has."""
        return next((self.places[n.lower()] for n in names if n.lower() in self.places), None)

    def twice(self, reads: Iterable[Iterable[str]]) -> list[CSVParseError]:
        """An error for each column read that the header names more than
        once, in the header's order (#1033): `place` takes the first, so
        the other would be left unread without a word. Each of `reads` is
        one thing read, by its names; only the name it is read from counts,
        and a column nothing reads may repeat."""
        errors = {}
        for names in reads:
            place = self.place(names)
            if place is None:
                continue
            places = [at for at, name in enumerate(self.names) if name.lower() == self.names[place].lower()]
            if len(places) > 1:
                errors[place] = named_twice(self.names[place], places)
        return [errors[place] for place in sorted(errors)]

    def repeated_by(self, cells: list[str]) -> bool:
        """Whether a row is this header again (files joined, each with its
        own), a byte-order mark or empty cells at its end aside."""
        return _names(cells) == _names(self.names)

    def other_than(self, cells: list[str], needed: dict[str, tuple[str, ...]]) -> bool:
        """Whether a row is another header: one naming a column for each of
        `needed`'s roles, but not this header's columns (a file joined to
        this one with its columns left out or in another order)."""
        if self.repeated_by(cells):
            return False
        other = Header(0, [c.replace("\ufeff", "") for c in cells])
        return all(other.place(names) is not None for names in needed.values())

    def name(self, names: Iterable[str]) -> str | None:
        """That column's name as the file writes it."""
        place = self.place(names)
        return self.names[place] if place is not None else None


def find_header(rows: Records, needed: dict[str, tuple[str, ...]], name: str) -> Header | CSVParseError:
    """The first of the file's first rows naming a column for each of
    `needed`'s roles (any of its names); else an error naming those the
    likeliest row lacks."""
    missing = list(needed)
    for number, cells in rows[:HEADER_SEARCH]:
        header = Header(number, cells)
        lacking = [role for role, names in needed.items() if header.place(names) is None]
        if not lacking:
            return header
        if len(lacking) < len(missing):
            missing = lacking
    said = ", ".join(needed[role][0] for role in missing)
    # The file's, never a row's (no "Row 1:"), as River's says it (#357)
    return CSVParseError(row_number=0, column=None, severity="error",
                         message=f"This does not look like a file for “{name}”. Missing columns: {said}")


class Cells:
    """One row's cells, by its header; a merged row (Strike's pieces of one
    order) keeps each piece's."""

    def __init__(self, number: int, header: Header, cells: list[str], pieces: list[Cells] | None = None):
        self.number = number
        self.header = header
        self.cells = cells
        self.pieces = pieces or [self]

    def get(self, names: Iterable[str]) -> str:
        """The cell of the first of `names` the header has; "" when none."""
        place = self.header.place(names)
        return self.cells[place].strip() if place is not None and place < len(self.cells) else ""


class RowError(ValueError):
    """A row that can't be read: its error, and the column it's in."""

    def __init__(self, message: str, column: str | None = None):
        super().__init__(message)
        self.column = column

    def problem(self, row_number: int) -> CSVParseError:
        return CSVParseError(row_number=row_number, column=self.column, severity="error", message=str(self))


@dataclass(frozen=True)
class Reason:
    """Why rows are left out, said of many rows and of one ("Rows 12 and 13
    move coins …", "Row 9 is …", #357)."""
    many: str
    one: str


HEADER_AGAIN = Reason("repeat the file's header (files joined)", "repeats the file's header (files joined)")


def another_header(number: int) -> CSVParseError:
    """The error for a header with other columns than the file's: the rows
    under it would be read by the wrong columns, so none of them is."""
    return CSVParseError(row_number=0, column=None, severity="error", message=(
        f"Row {number} names other columns than the file's header (files joined?): it and the rows after it "
        "aren't read. Import each file on its own."))


def _names(cells: list[str]) -> list[str]:
    names = [c.replace("\ufeff", "").strip().lower() for c in cells]
    while names and not names[-1]:
        names.pop()
    return names


class LeftOut:
    """The rows not read, by reason: one warning for each reason, naming its
    rows, so a long file's other assets don't give a warning a row."""

    def __init__(self):
        self.reasons: dict[Reason, list[int]] = {}

    def add(self, reason: Reason, number: int) -> None:
        self.reasons.setdefault(reason, []).append(number)

    def warnings(self) -> list[CSVParseError]:
        return [CSVParseError(row_number=0, column=None, severity="warning",
                              message=f"{rows_said(numbers)} {reason.one if len(numbers) == 1 else reason.many}: "
                                      "left out.")
                for reason, numbers in self.reasons.items()]


# A number as exchanges write it. A thousands group never starts with a
# zero, and a bitcoin amount has no thousands separator at all: read as one,
# a decimal comma would make "0,005" BTC 5
# (#452). Digits are ASCII: Python's \d would take "٠.٥" too.
_POINT = re.compile(r"([1-9]\d{0,2}(,\d{3})+|\d+)(\.\d+)?|\.\d+", re.ASCII)
_COMMA = re.compile(r"([1-9]\d{0,2}(\.\d{3})+|\d+)(,\d+)?|,\d+", re.ASCII)
_POINT_ONLY = re.compile(r"\d+(\.\d+)?|\.\d+", re.ASCII)
_COMMA_ONLY = re.compile(r"\d+(,\d+)?|,\d+", re.ASCII)
# The currency a cell may write beside its number, by how it writes it
_UNITS = {"US$": "USD", "USD": "USD", "$": "USD", "BTC": "BTC", "XBT": "BTC", "₿": "BTC"}


def read_number(text: str, decimal_comma: bool = False, column: str | None = None,
                bitcoin: bool = False, unit: str | None = None) -> Decimal | None:
    """The number a cell holds (read_amount's, as strictly as a bitcoin
    amount's when `unit` is BTC); a RowError when the cell writes another
    currency than `unit`: "$5.00" is never 5 BTC."""
    value, written = read_amount(text, decimal_comma, column, bitcoin or unit == "BTC")
    if unit and written and written != unit:
        raise RowError(f"{column or 'A number'} '{text.strip()}' isn't {'bitcoin' if unit == 'BTC' else 'dollars'}.",
                       column)
    return value


def read_amount(text: str, decimal_comma: bool = False, column: str | None = None,
                bitcoin: bool = False) -> tuple[Decimal | None, str | None]:
    """
    (the number a cell holds, with its sign; the currency it writes beside
    it, "USD" or "BTC", or None). Blank or a dash: (None, None). Takes what
    exchanges write around a number: a currency sign or code before or
    after it, a minus before or after the sign ("-$100.00", "$-100.00"),
    parentheses for a negative, thousands separators ("1,234.56", or
    "1.234,56" when the file writes a decimal comma; never in a `bitcoin`
    amount). Anything else is a RowError, never read as another number.
    """
    said = text.strip()
    if not said or said in ("-", "—"):
        return None, None
    unreadable = RowError(f"{column or 'A number'} '{said}' isn't a number BitcoinTX can read.", column)
    negative = said.startswith("(") and said.endswith(")")
    rest, units = _without_units(said[1:-1] if negative else said)
    if rest[:1] in ("+", "-"):
        negative = negative or rest[0] == "-"
        rest, more = _without_units(rest[1:])
        units |= more
    if bitcoin:
        pattern = _COMMA_ONLY if decimal_comma else _POINT_ONLY
    else:
        pattern = _COMMA if decimal_comma else _POINT
    if len(units) > 1 or not pattern.fullmatch(rest):
        raise unreadable
    point, thousands = (",", ".") if decimal_comma else (".", ",")
    try:
        value = Decimal(rest.replace(thousands, "").replace(point, "."))
    except InvalidOperation:
        raise unreadable from None
    return (-value if negative else value), next(iter(units), None)


# How a column's numbers or dates are written, as far as its cells say
POINT, COMMA, MONTH_FIRST, DAY_FIRST, UNCLEAR = "point", "comma", "month", "day", "unclear"


def number_format(cells: Iterable[str]) -> str | None:
    """
    How a column writes its numbers, by its cells alone (#1131): POINT
    ("1,234.56") or COMMA ("1.234,56") when a cell can be read that way
    only and none the other way only; UNCLEAR when cells disagree, or one
    is two different numbers ("1,234": 1234 or 1.234) and none settles it;
    None when no cell's number depends on it, so either reading gives the
    same figures. Read as a dollar amount is (read_amount): a format that
    reads a cell as dollars is the only one that may read it as bitcoin.
    """
    point = comma = either = False
    for text in cells:
        if "," not in text and "." not in text:
            continue
        as_point, as_comma = _number_if_read(text, False), _number_if_read(text, True)
        point = point or (as_point is not None and as_comma is None)
        comma = comma or (as_comma is not None and as_point is None)
        either = either or (as_point is not None and as_comma is not None and as_point != as_comma)
    return _settled(point, comma, either, (POINT, COMMA))


def _number_if_read(text: str, decimal_comma: bool) -> Decimal | None:
    try:
        return read_amount(text, decimal_comma)[0]
    except RowError:
        return None


def _settled(first: bool, second: bool, either: bool, names: tuple[str, str]) -> str | None:
    """What a column's cells say of two ways to read them: the one some
    cell needs when none needs the other; UNCLEAR when cells need both, or
    one reads differently each way and none needs either; None when no
    cell depends on it."""
    if first != second:
        return names[0] if first else names[1]
    return UNCLEAR if first or either else None


def _without_units(text: str) -> tuple[str, set[str]]:
    """The text without a currency sign or code at either end, and the currencies they write."""
    text, found = text.strip(), set()
    for unit, currency in _UNITS.items():
        if text.upper().startswith(unit):
            text, found = text[len(unit):].strip(), found | {currency}
        if text.upper().endswith(unit):
            text, found = text[:-len(unit)].strip(), found | {currency}
    return text, found


def to_sats(value: Decimal, number: int, column: str | None, warnings: list[CSVParseError]) -> Decimal:
    """A bitcoin amount to the satoshi: a finer one (Kraken writes ten
    places) is rounded, and the warning says so; one too large to hold is
    the row's error."""
    rounded = _quantized(value, SAT, column)
    if rounded != value:
        warnings.append(CSVParseError(
            row_number=number, column=column, severity="warning",
            message=f"{value.normalize():f} BTC is rounded to {btc_text(rounded)} BTC: BitcoinTX counts whole satoshis."))
    return rounded


def to_cents(value: Decimal, column: str | None = None) -> Decimal:
    """A dollar amount to the cent, an exact half cent to the even one, as a
    value worked out from a price is (#556): Kraken writes four places. One
    too large to hold is the row's error."""
    return _quantized(value, CENT, column)


def _quantized(value: Decimal, places: Decimal, column: str | None) -> Decimal:
    try:
        return value.quantize(places, rounding=ROUND_HALF_EVEN)
    except InvalidOperation:
        raise RowError(f"{column or 'An amount'} '{value}' is too large to be one.", column) from None


# A moment as exchanges write it

# US zone abbreviations (Cash App writes the account's), each one fixed offset
ZONE_ABBREVIATIONS = {
    "UTC": 0, "GMT": 0, "EST": -5, "EDT": -4, "CST": -6, "CDT": -5, "MST": -7, "MDT": -6,
    "PST": -8, "PDT": -7, "AKST": -9, "AKDT": -8, "HST": -10,
}
_OFFSET = re.compile(r"\s?([+-])(\d{2}):?(\d{2})?$", re.ASCII)
_ENDS_WITH_TIME = re.compile(r"\d:\d{2}(:\d{2}(\.\d+)?)?$", re.ASCII)
_ISO_DAY = re.compile(r"\d{4}-\d{2}-\d{2}T", re.ASCII)
_FRACTION = re.compile(r"(:\d{2})\.\d+", re.ASCII)
# Python's strptime allows a leading space before a one-digit day (%d) or
# hour (%H, %I), letting "4/ 1/2025 10:00" read month-first only and
# "2025-04-01T 9:00:00Z" read after T becomes a space (#1147). Checked in
# _naive after _zone_of strips any trailing offset (" -05:00").
_SPACE_BY_SEPARATOR = re.compile(r"[/-] | [/-]|  ")
_TIMES_24 = ("%H:%M:%S", "%H:%M")
_TIMES_12 = ("%I:%M:%S %p", "%I:%M %p")
# The one date a mapping's day-first changes the reading of, and how it reads it. A date whose year comes
# first is year, month, day under either answer: read day first, "2025/04/01" would be 4 January (#1141)
_YEAR_LAST, _YEAR_LAST_DAY_FIRST = "%m/%d/%Y", "%d/%m/%Y"
_WORD_DAYS = ("%b %d %Y", "%b %d, %Y", "%B %d %Y", "%B %d, %Y", "%d %b %Y")


# The date a mapping's day-first is for: ASCII digits, a slash, digits, a slash,
# a four-digit year (_YEAR_LAST). A date-only cell ("04/01/2025", whose time
# lives in another column) is checked with a midnight placeholder.
_SLASHED_DAY = re.compile(r"\d{1,2}/\d{1,2}/\d{4}(?=$| )", re.ASCII)
_SLASHED_DATE_ONLY = re.compile(r"\d{1,2}/\d{1,2}/\d{4}", re.ASCII)


def date_order(cells: Iterable[str]) -> str | None:
    """
    Whether a column's dates put the month or the day first, by its cells
    alone (#1131): MONTH_FIRST when one can only be read so ("04/13/2025")
    and none only the other way, DAY_FIRST likewise ("13/04/2025");
    UNCLEAR when cells disagree, or one is two different days
    ("04/01/2025") and none settles it; None when no cell is a date
    written that way (its year first, or its month in letters), or every
    such date reads the same both ways ("05/05/2025"). Read through
    read_moment so detection and import agree (#1147).
    """
    month = day = either = False
    for text in cells:
        if "/" not in text:
            continue
        said = " ".join(text.split())
        if not _SLASHED_DAY.match(said):
            continue
        sample = f"{said} 00:00" if _SLASHED_DATE_ONLY.fullmatch(said) else said
        as_month, as_day = _moment_if_read(sample, False), _moment_if_read(sample, True)
        month = month or (as_month is not None and as_day is None)
        day = day or (as_day is not None and as_month is None)
        either = either or (as_month is not None and as_day is not None and as_month != as_day)
        if month and day:
            return UNCLEAR
    return _settled(month, day, either, (MONTH_FIRST, DAY_FIRST))


def _moment_if_read(text: str, day_first: bool) -> datetime | None:
    try:
        return read_moment(text, "UTC", day_first)
    except RowError:
        return None


def read_moment(text: str, zone: str, day_first: bool = False, column: str = "Date") -> datetime:
    """
    The moment in UTC. An offset or zone the text gives ("Z", "+00",
    "-05:00", "UTC", "PST") is honored; a time without one is in `zone`
    ("UTC", a tzdata name; ZONE_IN_DATES: refused). A local time the clocks
    skip or repeat there is refused, never guessed: an hour off moves a
    payout's price and the minute the duplicate check matches (#253). A
    date needs its time, for that minute. Digits and text must be ASCII
    (after whitespace normalisation), as numbers are (#1147).
    """
    said = " ".join(text.split())
    unreadable = RowError(f"{column} '{said}' isn't a date and time BitcoinTX can read.", column)
    if not said.isascii():
        raise unreadable
    rest, offset = _zone_of(said)
    if _ISO_DAY.match(rest):
        rest = rest.replace("T", " ", 1)
    naive = _naive(_FRACTION.sub(r"\1", rest), day_first)
    if naive is None:
        raise unreadable
    if offset is not None:
        try:
            return naive.replace(tzinfo=timezone(offset)).astimezone(timezone.utc)
        except OverflowError:
            raise unreadable from None
    if zone == ZONE_IN_DATES:
        raise RowError(f"{column} '{said}' doesn't say its timezone, which this file's dates do.", column)
    return _local(naive, zone, said, column, unreadable)


def _zone_of(text: str) -> tuple[str, timedelta | None]:
    """The text without its zone, and the zone's offset (None when it gives none)."""
    if text.endswith("Z") and text[-2:-1].isdigit():
        return text[:-1], timedelta(0)
    head, _space, word = text.rpartition(" ")
    if head and word.upper() in ZONE_ABBREVIATIONS:
        return head, timedelta(hours=ZONE_ABBREVIATIONS[word.upper()])
    found = _OFFSET.search(text)
    if found and _ENDS_WITH_TIME.search(text[:found.start()]):
        hours, minutes = int(found.group(2)), int(found.group(3) or 0)
        if hours < 24 and minutes < 60:
            sign = -1 if found.group(1) == "-" else 1
            return text[:found.start()].strip(), sign * timedelta(hours=hours, minutes=minutes)
    return text, None


def _days_for(head: str, day_first: bool) -> tuple[str, ...]:
    if _SLASHED_DATE_ONLY.fullmatch(head):
        return (_YEAR_LAST_DAY_FIRST if day_first else _YEAR_LAST,)
    if "/" in head:
        return ("%Y/%m/%d",)
    if "-" in head:
        return ("%Y-%m-%d",)
    return _WORD_DAYS


def _naive(text: str, day_first: bool) -> datetime | None:
    if ":" not in text or _SPACE_BY_SEPARATOR.search(text):
        return None
    times = _TIMES_12 if text[-1:] in ("M", "m") else _TIMES_24
    for day in _days_for(text.partition(" ")[0], day_first):
        for time in times:
            try:
                return datetime.strptime(text, f"{day} {time}")
            except ValueError:
                continue
    return None


def _local(naive: datetime, zone: str, said: str, column: str, unreadable: RowError) -> datetime:
    """A local time in `zone`, refused where the clocks change."""
    tz = timezone.utc if zone == "UTC" else ZoneInfo(zone)
    first, second = naive.replace(tzinfo=tz, fold=0), naive.replace(tzinfo=tz, fold=1)
    if first.utcoffset() != second.utcoffset():
        raise RowError(f"{column} '{said}' is when the clocks change in {zone}, so its time is unclear: "
                       "write it with its offset (such as -05:00).", column)
    try:
        return first.astimezone(timezone.utc)
    except OverflowError:
        raise unreadable from None
