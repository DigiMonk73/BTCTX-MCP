"""
The CSV import: the template, the check of every row of an uploaded file
(the errors and warnings the preview shows), and the import itself, all
rows or none, into an empty ledger.
"""

from __future__ import annotations

import csv
import io
import re
from collections.abc import Callable, Iterator
from dataclasses import dataclass, field
from datetime import date, datetime, timezone
from decimal import Decimal, InvalidOperation
from typing import Any

from fastapi import HTTPException
from sqlalchemy.orm import Session

from backend.database import take_write_lock
from backend.models.account import Account
from backend.models.transaction import Transaction
from backend.schemas.transaction import (
    BTC_DIGITS, BTC_PLACES, USD_DIGITS, USD_PLACES, validate_btc_storable, validate_usd_storable,
)
from backend.services.account import FIXED_BOOK, AccountBook
from backend.services.transaction import (
    DEPOSIT_BASIS_REQUIRED, DEPOSIT_SOURCE_UNKNOWN, DEPOSIT_SOURCES, INHERITED_NEEDS_DATE, SAME_ACCOUNT_NEEDS_FEE,
    FEE_CURRENCIES, MAX_TEXT, TEXT_ON_ONE_LINE,
    account_problems,
    amount_problem,
    create_transaction_record,
    fee_cents_problem,
    fee_currency_problem,
    fee_currency_used,
    has_control_character,
    original_date,
    original_date_name,
    find_prices_first,
    original_date_problem,
    sell_fee_problem,
    PricedValue,
    values_the_save_prices,
    text_problem,
    timestamp_problem,
    transfer_fee_problem,
)
from backend.schemas.csv_import import CSVRowPreview, CSVParseError
from backend.services import csv_choices, hourly_prices, outbound, price_history
from backend.services.reports.safe_text import csv_text
from backend.services.tax_time import DateOutOfRange, as_utc, date_out_of_range, local_date, local_noon_utc
from backend.constants import (
    ACCOUNT_EXTERNAL,
    GIFT_LIKE_PURPOSES,
    BROKER_REPORTING_TYPES,
    BROKER_REPORTING_VALUES,
    INHERITED_SOURCE,
    VALUED_AT_RECEIPT,
    normalized,
)

# Matched case-insensitively.
VALID_TYPES = {"deposit", "withdrawal", "transfer", "buy", "sell"}

REQUIRED_COLUMNS = {
    "date", "type", "amount", "from_account", "to_account"
}

# The columns the CSV export writes through safe_text.csv_text
# (routers/backup.py), whose text the import takes back without its ' (#230)
QUOTED_COLUMNS = frozenset({"type", "from_account", "to_account", "fee_currency", "source", "purpose",
                            "broker_reporting", "price_moment"})

# Every column, in order. The template, the import and the CSV export
# (routers/backup.py) all use this list, so an export always imports back to
# the same ledger. The last ones came later and are optional (older files
# import as before): a BTC fee's USD value (blank: fee x that hour's price),
# a gift's, donation's or lost BTC's fair market value, the Broker form
# override (none / proceeds / basis; blank: automatic), whether that fee
# value was typed (yes, or blank) or priced (no: kept, but priced again if
# the time or fee is edited), the same for an income deposit's cost basis
# (no: priced again if its amount, hour or account is edited), a My BTC or
# Gift deposit's date originally acquired (blank: the deposit's date), or an
# Inherited deposit's date of death (required), the same "typed" for a
# Spent's proceeds, and the moment the priced values'
# price was for (hour, day; blank with a priced value: day, as every value
# priced before hourly prices was), and the coins a row chose
# (csv_choices.COLUMNS: its id, its choice by its acquisitions' ids, when it
# was saved).
CSV_COLUMNS = [
    "date", "type", "amount", "from_account", "to_account",
    "cost_basis_usd", "proceeds_usd", "fee_amount", "fee_currency",
    "source", "purpose", "notes",
    "fee_usd", "fmv_usd", "broker_reporting", "fee_usd_typed", "cost_basis_typed", "acquired_at",
    "proceeds_typed", "price_moment", "fmv_typed", *csv_choices.COLUMNS,
]


# A name the book doesn't know, or an account no file may name (a fee
# account): 5.11's words, with the names a file may use as they are now
UNKNOWN_ACCOUNT = "Invalid account '{name}'. Must be one of your accounts ({names}) or External."
# A day a choice was saved, on a row that chooses no coins (#711): nothing keeps it
CHOSEN_AT_IGNORED = "coins_chosen_at is ignored: the row chooses no coins."
# A hidden account is still yours (5.5): its row imports, with this warning
HIDDEN_ACCOUNT = "{name} is hidden in Settings."

# A row with more fields than the header (the reader lists the extras under
# None): every column after a stray comma has moved one place, so an unquoted
# 20,000.00 would be read as a basis of 20 (#453). River's import says the same.
TOO_MANY_FIELDS = ("This row has more fields than the header: a stray comma, or an amount "
                   "written with a comma (write 1000.00, not 1,000.00)?")

# A column BitcoinTX reads, named more than once: the reader keeps the last,
# so a second "amount" would replace the first without a word (#1015). An
# exchange's file is refused in the same words (named_twice, #1033)
COLUMN_TWICE = ("The header has the column {name} more than once (columns {places}): BitcoinTX can't tell which "
                "one to read. Remove or rename the others.")
# A time without a timezone that the tax timezone's clocks skip or repeat:
# read as either, it may be an hour off, which moves its price and can move
# its day (#1015). Any exchange's file is refused the same way
# (exchange_cells.read_moment)
CLOCK_CHANGE = ("Date '{text}' is when the clocks change in {zone}, so its time is unclear: write it with its "
                "offset ({first} or {second}).")
# 05/03/2024 is May 3 to BitcoinTX and 5 March to a file that writes the day
# first: read wrong, a row's day, and with it its tax year or holding
# period, is another (#1015)
TWO_WAYS = ("{rows} a date with slashes that reads two ways: BitcoinTX reads the month first, so {example} is "
            "{month_first}. If the file writes the day first, write its dates as {day_first} (year, month, day).")
# Transactions have no notes column in the database yet (#156), so any text in
# a CSV's notes column is dropped on save: say so in the preview (#1134)
NOTES_NOT_KEPT = (
    "This file has text in the notes column: BitcoinTX doesn't store notes, "
    "so they aren't kept when the file imports."
)
# A warning lists this many of its rows, then says how many more
ROWS_LISTED = 20


@dataclass
class ParseResult:
    """Result of parsing a CSV file."""
    transactions: list[dict[str, Any]] = field(default_factory=list)
    previews: list[CSVRowPreview] = field(default_factory=list)
    errors: list[CSVParseError] = field(default_factory=list)
    warnings: list[CSVParseError] = field(default_factory=list)

    @property
    def can_import(self) -> bool:
        """True when there are rows and no errors (warnings are fine)."""
        return len(self.errors) == 0 and len(self.transactions) > 0

    @property
    def rows_in_file(self) -> int:
        """The file's data rows, read or refused, each once however many
        errors it has (#479), as River's preview counts them (#455); an
        error about the whole file is row 0."""
        return len({p.row_number for p in self.previews} | {e.row_number for e in self.errors if e.row_number > 0})


def parse_csv_file(content: bytes, tz=timezone.utc, book: AccountBook | None = None) -> ParseResult:
    """
    Every row of a CSV file checked, with its errors and warnings. `tz` is
    the tax timezone: a date without a timezone is local to it, and a date
    alone means noon there (as the MCP entry import reads it). `book` is
    the ledger's (account.account_book); without one, 1.x's accounts, all a
    file can name until B5.
    """
    try:
        return _parse_rows(content, tz, book or FIXED_BOOK)
    except csv.Error as exc:
        result = ParseResult()
        result.errors.append(unreadable_csv(exc))
        return result


def flag_unpriced_rows(result: ParseResult, db: Session) -> None:
    """
    Each row whose save needs a BTC price this install has neither stored
    nor may ask for (no source chosen, Nobody, or a day without a price:
    before the first, or after today) moved from the valid rows to the
    errors, naming the values to fill (#125), so the preview calls valid
    only what the import saves. A price it may ask for is left to the
    import, which asks. Its warnings that those values will be priced go.
    """
    years: dict = {}  # the hourly files, read once for every row
    _held = db.query(Account).all()  # kept in the session, so each row's account isn't read again
    kept, flagged = [], {}
    for tx_data, preview in zip(result.transactions, result.previews):
        problem = _unpriced(tx_data, db, years)
        if problem is None:
            kept.append((tx_data, preview))
        else:
            columns, why = problem
            result.errors.append(_error(preview.row_number, columns[0], why))
            flagged[preview.row_number] = set(columns)
    result.transactions = [tx_data for tx_data, _ in kept]
    result.previews = [preview for _, preview in kept]
    result.warnings = [w for w in result.warnings if w.column not in flagged.get(w.row_number, ())]
    result.errors.sort(key=lambda e: e.row_number)


def _unpriced(tx_data: dict[str, Any], db: Session, years: dict) -> tuple[list[str], str] | None:
    """(the columns, why) for the values the save would price with no price
    to be had, by the first such value's day; None when every one has a
    price, or may get one."""
    missing = []  # (column, day, why): the stored price looked for only when the import couldn't ask for one
    for value in values_the_save_prices(tx_data, db):
        day = value.else_day or price_history.utc_day(value.when)
        why = _why_unpriced(day)
        if why is not None and not _price_stored(db, value, years):
            missing.append((value.field, day, why))
    if not missing:
        return None
    _, day, why = missing[0]
    columns = [column for column, other, _ in missing if other == day]
    named = f" for {' and '.join(columns)}" if len(columns) > 1 else ""
    it = "them" if len(columns) > 1 else "it"
    return columns, f"Needs the BTC price of {day.isoformat()}{named}, {why[0]}: fill {it}.{why[1]}"


def _price_stored(db: Session, value: PricedValue, years: dict) -> bool:
    """Whether the price the save would use is here without a request: the
    hour's (else, as the save falls back, its day's: an inheritance's date of
    death's), or the day's."""
    day = value.else_day or value.when
    return hourly_prices.stored_price_at(db, value.when, value.at, years) is not None \
        or (value.at == "hour" and hourly_prices.stored_price_at(db, day, "day", years) is not None)


def _why_unpriced(day) -> tuple[str, str] | None:
    """Why no price for `day` can be had at the import, and what to change
    (daily_price's and no_price's reasons); None when one may be asked for."""
    if day < price_history.FIRST_PRICE_DAY:
        return "and there is none for that day", ""
    if day > price_history._today():  # daily_price's today
        return "and there is none yet for that day", ""
    settings = outbound.current()
    if not (settings.own_node or settings.public_allowed):
        return "and none is stored", f" {outbound.refuse_public().detail}"
    return None


# A CR alone in a file whose lines end in LF (#988): the csv module's words
# ask a programmer's question
STRAY_CR = ("The file can't be read as CSV: {place} has a carriage return (CR) alone, and the file has line feeds"
            " (LF) too. If it is inside a cell, remove it; if it ends a row, save the file again with one kind of"
            " line ending (Windows or Unix).")


class UnreadableLine(csv.Error):
    """A csv.Error with the file's line it was raised on, its lines counted by LF."""

    def __init__(self, exc: csv.Error, line: int):
        super().__init__(str(exc))
        self.line = line


def unreadable_csv(exc: csv.Error) -> CSVParseError:
    """The csv module couldn't read the file (a field over its 131,072
    characters, say): a file error, not a server error (#211). A quote out
    of place is said in plain words: read leniently, it swallowed the rows
    after it into one cell, or dropped the quotes (#952)."""
    reason = str(exc)
    if reason.startswith("new-line character seen in unquoted field"):
        line = getattr(exc, "line", None)
        return _file_error(STRAY_CR.format(place=f"line {line}" if line else "a line"))
    if reason == "unexpected end of data":
        return _file_error("The file can't be read as CSV: a cell opens a quote (\") that is never closed.")
    if reason.endswith("expected after '\"'"):
        return _file_error("The file can't be read as CSV: a cell has more text after its closing quote (\"),"
                           " even a space.")
    return _file_error(f"The file can't be read as CSV ({reason}).")


# A line break in a cell, as the csv module keeps one: \r, \n or \r\n alike
LINE_BREAK = re.compile(r"[\r\n]")
# A header's name longer than this isn't quoted in an error: its letter is enough
COLUMN_NAME_QUOTED = 40
CELL_OVER_LINES = ("The file can't be read as CSV: row {row}'s cell in column {column} runs over more than one"
                   " line. Put that cell on one line. If it starts with a stray quote (\"), that quote joined the"
                   " rows after it into the cell: remove it.")


def strict_rows(text: str) -> list[list[str]]:
    """A file's records, read strictly: a quote out of place raises
    csv.Error instead of swallowing rows (#952), with the line it was on.
    A line ends at LF alone (CRLF too): a CR alone ending a row would
    split a row in two at a stray CR, the first half losing its later
    columns; a file of CR lines is read by decoded()."""
    reader = csv.reader(io.StringIO(text), strict=True)
    try:
        return list(reader)
    except csv.Error as exc:
        raise UnreadableLine(exc, reader.line_num) from exc


def cell_over_lines(numbered: list[tuple[int, list[str]]], header: list[str] | None = None) -> CSVParseError | None:
    """The refusal of a file with a cell over more than one line, naming the
    first (#990), as every import reads a file: BitcoinTX's own, River's and
    each exchange's. Two stray quotes that close each other make a valid
    file whose rows between them read as one cell, the row holding them
    able to take a later row's columns; no cell of a correct row needs a line
    break, and BitcoinTX's export writes none. `numbered`: the records, numbered
    as the import's other errors number them; `header`: the row naming
    the columns, when it is the first."""
    for number, cells in numbered:
        for place, cell in enumerate(cells):
            if LINE_BREAK.search(cell):
                return _file_error(CELL_OVER_LINES.format(row=number, column=_column(place, header)))
    return None


def header_file_over_lines(text: str) -> CSVParseError | None:
    """cell_over_lines for a file whose first row is its header (BitcoinTX's
    and River's), its rows numbered as csv.DictReader reads them: the
    header 1, blank lines skipped."""
    records = [cells for cells in strict_rows(text) if cells]
    return cell_over_lines(list(enumerate(records, start=1)), records[0] if records else None)


def _column(place: int, header: list[str] | None) -> str:
    """A column as a spreadsheet shows it (A, …, Z, AA…), with its header's
    name when the header has a short one on one line."""
    letters, n = "", place + 1
    while n:
        n, rest = divmod(n - 1, 26)
        letters = chr(ord("A") + rest) + letters
    name = header[place].strip() if header and place < len(header) else ""
    named = name and len(name) <= COLUMN_NAME_QUOTED and not LINE_BREAK.search(name)
    return f"{letters} ({name})" if named else letters


def _parse_rows(content: bytes, tz, book: AccountBook) -> ParseResult:
    result = ParseResult()
    text = decoded(content)
    over_lines = header_file_over_lines(text)  # two stray quotes joined rows into a cell (#990)
    if over_lines:
        result.errors.append(over_lines)
        return result
    reader = csv.DictReader(io.StringIO(text), strict=True)  # a stray quote refuses the file (#952)
    header_errors = _header_errors(reader.fieldnames)
    if header_errors:
        result.errors.extend(header_errors)
        return result

    previous_date: datetime | None = None
    two_ways: list[tuple[int, str]] = []
    has_notes = False
    for row_number, cells in _rows_to_check(reader, result):
        has_notes = has_notes or bool(cells.get("notes", "").strip())
        two_ways.extend((row_number, cells[column]) for column in ("date", "acquired_at")
                        if _two_readings(cells.get(column, "")))
        tx_data, preview, row_errors, row_warnings = _validate_row(cells, row_number, tz, book)
        result.errors.extend(row_errors)
        result.warnings.extend(row_warnings)
        if tx_data and not _read_choice(tx_data, cells, row_number, result):
            continue
        if tx_data and preview:
            if previous_date and preview.date < previous_date:
                result.warnings.append(_warning(
                    row_number, "date", "Row is not in chronological order. Import will sort by date.",
                ))
            previous_date = preview.date
            result.transactions.append(tx_data)
            result.previews.append(preview)

    result.errors.extend(_error(row, column, why) for row, column, why in
                         csv_choices.check_across(result.transactions, book))
    result.errors.sort(key=lambda e: e.row_number)
    _add_file_warnings(result, two_ways, has_notes)
    if not result.transactions and not result.errors:
        result.errors.append(_file_error("No valid transactions found in file."))
    return result


def _add_file_warnings(result: ParseResult, two_ways: list[tuple[int, str]], has_notes: bool) -> None:
    """Whole-file warnings at the head of the preview's list: ambiguous slash
    dates first, then dropped notes."""
    if has_notes:
        result.warnings.insert(0, _warning(0, "notes", NOTES_NOT_KEPT))
    if two_ways:
        result.warnings.insert(0, _two_ways_warning(two_ways))


def _rows_to_check(reader: csv.DictReader, result: ParseResult) -> Iterator[tuple[int, dict[str, str]]]:
    """Each row to check: its number (the header is row 1) and its cells by
    their column's name. A blank row is left out, and a row with more fields
    than the header is its own error (TOO_MANY_FIELDS)."""
    for row_number, row in enumerate(reader, start=2):
        if _blank(row):
            continue
        if None in row:
            result.errors.append(_error(row_number, None, TOO_MANY_FIELDS))
            continue
        names = ((k.lower().strip(), v) for k, v in row.items() if k)
        yield row_number, {name: _cell(name, v) for name, v in names}


def _blank(row: dict) -> bool:
    """Whether a row is a blank line as a spreadsheet writes one, only
    commas (#1015): no cell, the ones past the header's included, holds
    more than spaces."""
    cells = (cell for value in row.values() for cell in (value if isinstance(value, list) else [value]))
    return not any((cell or "").strip() for cell in cells)


def _two_ways_warning(found: list[tuple[int, str]]) -> CSVParseError:
    """One warning for the file's dates that read two ways (TWO_WAYS),
    naming their rows, with the first of them as its example. `found`:
    (row, the date as written), in the file's order."""
    numbers = sorted({number for number, _ in found})
    text = found[0][1]
    month_first, day_first = _two_readings(text)
    return CSVParseError(row_number=0, column=None, severity="warning", message=TWO_WAYS.format(
        rows=f"{rows_said(numbers)} {'writes' if len(numbers) == 1 else 'write'}", example=text.split()[0],
        month_first=f"{month_first:%B} {month_first.day}, {month_first.year}", day_first=day_first.isoformat()))


def rows_said(numbers: list[int]) -> str:
    """"Row 5", "Rows 5, 9 and 12", "Rows 5, 9, … and 30 more"."""
    if len(numbers) == 1:
        return f"Row {numbers[0]}"
    if len(numbers) > ROWS_LISTED:
        return f"Rows {', '.join(map(str, numbers[:ROWS_LISTED]))}, … and {len(numbers) - ROWS_LISTED} more"
    return f"Rows {', '.join(map(str, numbers[:-1]))} and {numbers[-1]}"


def _read_choice(tx_data: dict[str, Any], row: dict[str, str], row_number: int, result: ParseResult) -> bool:
    """The row's id and chosen coins (#711) put in its data; False, with
    the error, when it can't hold them."""
    try:
        tx_data.update(csv_choices.read(row, row_number))
    except csv_choices.Unreadable as e:
        result.errors.append(_error(row_number, e.column, e.message))
        return False
    if tx_data[csv_choices.CHOSEN_AT] is not None and not tx_data[csv_choices.CHOSEN]:
        result.warnings.append(_warning(row_number, "coins_chosen_at", CHOSEN_AT_IGNORED))
    return True


def decoded(content: bytes) -> str:
    """A file's text, as every import reads it: UTF-8, with or without a
    byte-order mark (Excel's "CSV UTF-8" adds one; plain utf-8 would keep it
    in the first header), else Latin-1, which reads any bytes. A file whose
    lines end in CR alone (an old Mac's "CSV (Macintosh)", #988) gets LF
    line ends, as the csv module reads them; one with any LF is left as it
    is, a CR alone in it refused by strict_rows."""
    try:
        text = content.decode("utf-8-sig")
    except UnicodeDecodeError:
        text = content.decode("latin-1")
    return text if "\n" in text else text.replace("\r", "\n")


def _header_errors(fieldnames) -> list[CSVParseError]:
    """What stops a file being read by its header: none, columns missing,
    or a column BitcoinTX reads named more than once (COLUMN_TWICE), each
    such column said once."""
    if fieldnames is None:
        return [_file_error("CSV file is empty or has no headers.")]
    names = [(h or "").lower().strip() for h in fieldnames]
    missing_columns = REQUIRED_COLUMNS - set(names)
    if missing_columns:
        return [_file_error(f"Missing required columns: {', '.join(sorted(missing_columns))}")]
    places: dict[str, list[int]] = {}
    for place, name in enumerate(names):
        if name in CSV_COLUMNS:
            places.setdefault(name, []).append(place)
    return [named_twice(name, at) for name, at in places.items() if len(at) > 1]


def named_twice(name: str, places: list[int]) -> CSVParseError:
    """The file's error for a column an import reads that the header names
    at each of `places` (COLUMN_TWICE): BitcoinTX's own file's, and any
    exchange's (#1033)."""
    letters = [_column(place, None) for place in places]
    return _file_error(COLUMN_TWICE.format(name=name, places=f"{', '.join(letters[:-1])} and {letters[-1]}"))


def _cell(column: str, value: str | None) -> str:
    """
    A cell's text, stripped. In a column the CSV export writes through
    safe_text.csv_text, less the ' it puts in front of text a spreadsheet
    could run as a formula: one leading ' is dropped when the rest is text
    csv_text prefixes, so an export imports as it was (#230). A text that
    starts with ' itself is exported with another (#380), so it comes back
    too. A ' before anything else is kept, and so is one after spaces: the
    export never writes a space before its own, so the cell is looked at
    before it's stripped. A cell longer than any text the export writes
    there (a ' and MAX_TEXT characters) is never the export's: it's refused
    as too long, and isn't normalized first (a long run of combining marks
    makes NFKC slow).
    """
    raw = value or ""
    if (column in QUOTED_COLUMNS and raw.startswith("'") and len(raw.rstrip()) <= MAX_TEXT + 1
            and csv_text(raw[1:]) == raw):
        return raw[1:].strip()
    return raw.strip()


def _file_error(message: str) -> CSVParseError:
    return CSVParseError(row_number=0, column=None, message=message, severity="error")


def _error(row_number: int, column: str | None, message: str) -> CSVParseError:
    return CSVParseError(row_number=row_number, column=column, message=message, severity="error")


def _warning(row_number: int, column: str, message: str) -> CSVParseError:
    return CSVParseError(row_number=row_number, column=column, message=message, severity="warning")


class _Rejected(Exception):
    """The row's errors: it isn't checked any further."""

    def __init__(self, *errors: CSVParseError):
        super().__init__()
        self.errors = list(errors)


@dataclass
class _Row:
    """A row's values once checked; account names as written, and the book
    its accounts are asked of."""
    number: int
    timestamp: datetime
    tx_type: str
    amount: Decimal
    from_name: str
    from_id: int
    to_name: str
    to_id: int
    book: AccountBook
    cost_basis_usd: Decimal | None
    proceeds_usd: Decimal | None
    fee_amount: Decimal | None
    fee_usd: Decimal | None
    fmv_usd: Decimal | None
    fee_currency: str | None
    source: str | None
    purpose: str | None
    notes: str | None
    broker_reporting: str | None
    fee_usd_typed: str
    cost_basis_typed: str
    acquired_at: date | None = None
    proceeds_typed: str = ""
    price_moment: str | None = None
    fmv_typed: str = ""


def _validate_row(
    row: dict[str, str],
    row_number: int,
    tz=timezone.utc,
    book: AccountBook | None = None,
) -> tuple[dict[str, Any] | None, CSVRowPreview | None, list[CSVParseError], list[CSVParseError]]:
    """
    One row checked: (transaction data, preview, errors, warnings). The data
    and the preview are None when the row has errors; the checks stop at the
    first failing one.
    """
    warnings: list[CSVParseError] = []
    try:
        checked = _check_row(row, row_number, tz, warnings, book or FIXED_BOOK)
        _leave_out_btc_withdrawal_fields(checked, warnings)
        errors, type_warnings = _validate_type_specific(checked)
        warnings.extend(type_warnings)
        if errors:
            raise _Rejected(*errors)
        _check_original_date(checked, tz)
    except _Rejected as rejected:
        return None, None, rejected.errors, warnings
    return _transaction_data(checked, warnings), _preview(checked), [], warnings


def _check_row(row: dict[str, str], row_number: int, tz, warnings: list[CSVParseError],
               book: AccountBook) -> _Row:
    """The row's values, in the order they're checked; _Rejected at the first
    that fails. A date in the next day (which the save takes) is a warning."""
    timestamp = _required_date(row, row_number, tz)
    if timestamp > datetime.now(timezone.utc):
        warnings.append(_warning(row_number, "date", "Date is in the future."))
    tx_type = _required_type(row, row_number)
    amount = _required_amount(row, row_number)
    from_name, from_id, to_name, to_id = _required_accounts(row, row_number, book)
    account_errors = _validate_accounts_for_type(tx_type, from_id, to_id, row_number, book)
    if account_errors:
        raise _Rejected(*account_errors)
    warnings.extend(_hidden_accounts(from_id, to_id, row_number, book))
    _check_amount_limits(amount, tx_type, from_id, to_id, row_number, book)
    amounts = _optional_amounts(row, row_number)
    options = _options(row, row_number, tx_type)
    acquired_at = _optional_acquired_at(row, row_number, tz)
    checked = _Row(row_number, timestamp, tx_type, amount, from_name, from_id, to_name, to_id, book, **amounts,
                   **options, acquired_at=acquired_at)
    _refuse_bitcoin_commas(row, checked)
    return checked


def _refuse_bitcoin_commas(row: dict[str, str], checked: _Row) -> None:
    """_Rejected when the amount or the fee is bitcoin and written with a
    comma (BTC_COMMA): known only once the accounts and the fee's currency are."""
    own_fee_currency = _fee_currency_used(checked)
    btc_columns = (
        ("amount", _amount_currency(checked.tx_type, checked.from_id, checked.to_id, checked.book)),
        # A fee in another currency than the row's own is the type rules' to
        # refuse, in their words ("Buy fee must be in USD.")
        ("fee_amount", own_fee_currency if (checked.fee_currency or own_fee_currency) == own_fee_currency else None),
    )
    for column, currency in btc_columns:
        raw = (row.get(column) or "").strip()
        if currency == "BTC" and "," in raw:
            raise _Rejected(_error(checked.number, column, f"Invalid {column} '{raw}'. {BTC_COMMA}"))


# What the save drops from a withdrawal from Bank or Exchange USD (#449),
# with why each is ignored
_DOLLAR_WITHDRAWAL_IGNORES = {
    "purpose": "Spent, Gift, Donation and Lost are for bitcoin, and this withdrawal is in dollars",
    "proceeds_usd": "it is for Sells and bitcoin spends, and this withdrawal is in dollars",
    "fmv_usd": "it is for Gift, Donation and Lost withdrawals of bitcoin",
}


def _leave_out_btc_withdrawal_fields(row: _Row, warnings: list[CSVParseError]) -> None:
    """A dollar withdrawal's bitcoin purpose, proceeds_usd and fmv_usd left
    out with a warning: the save drops them (#449), so the preview (the
    AI's too) shows what will be saved. Other text in purpose is a label,
    kept."""
    if row.tx_type != "Withdrawal" or row.book.is_btc(row.from_id):
        return
    ignored = [column for column in ("proceeds_usd", "fmv_usd") if getattr(row, column) is not None]
    if normalized(row.purpose) in ("spent", *GIFT_LIKE_PURPOSES):
        ignored.insert(0, "purpose")
    for column in ignored:
        warnings.append(dollar_withdrawal_warning(row.number, column))
        setattr(row, column, None)


def dollar_withdrawal_warning(row_number: int, column: str) -> CSVParseError:
    """The warning for a value a dollar withdrawal can't hold, which the save drops (#449)."""
    return _warning(row_number, column, f"{column} is ignored: {_DOLLAR_WITHDRAWAL_IGNORES[column]}.")


def _check_original_date(row: _Row, tz) -> None:
    """The save's own rule for a date originally acquired, after the type's
    rules (so a misspelt source says so first), naming the row."""
    if row.acquired_at is None:
        return
    problem = original_date_problem(row.tx_type, row.source, row.book.is_btc(row.to_id), row.acquired_at,
                                    row.timestamp, tz)
    if problem:
        raise _Rejected(_error(row.number, "acquired_at", problem))


def _optional_acquired_at(row: dict[str, str], row_number: int, tz) -> date | None:
    """A My BTC or Gift deposit's date originally acquired, or an Inherited
    deposit's date of death, read like `date`: the date it is, a time given
    with it standing for its date in the tax timezone (#185)."""
    text = (row.get("acquired_at") or "").strip()
    if not text:
        return None
    try:
        acquired = _parse_date(text, tz)
        if acquired is not None:
            unclear = _two_days(text, tz)
            if unclear:
                raise _clock_change_refused(row_number, "acquired_at", text, tz, unclear)
            return original_date(acquired, tz)
    except DateOutOfRange:
        what = original_date_name(row.get("source"))
        raise _Rejected(_error(row_number, "acquired_at", date_out_of_range(what))) from None
    raise _Rejected(_error(
        row_number, "acquired_at", f"Invalid acquired_at '{text}'. Use a date such as 2021-03-14.",
    ))


def _required_date(row: dict[str, str], row_number: int, tz) -> datetime:
    date_str = row.get("date", "").strip()
    if not date_str:
        raise _Rejected(_error(row_number, "date", "Date is required."))
    try:
        timestamp = _parse_date(date_str, tz)
    except DateOutOfRange as exc:
        raise _Rejected(_error(row_number, "date", str(exc))) from None
    if timestamp is None:
        raise _Rejected(_error(
            row_number, "date", f"Invalid date format: '{date_str}'. Use ISO8601 (e.g., 2024-01-15T10:30:00Z).",
        ))
    problem = timestamp_problem(timestamp)  # the save's dates (#285)
    if problem:
        raise _Rejected(_error(row_number, "date", problem))
    unclear = _clock_change(date_str, tz)
    if unclear:
        raise _clock_change_refused(row_number, "date", date_str, tz, unclear)
    return timestamp


def _clock_change_refused(row_number: int, column: str, text: str, tz, readings: tuple[datetime, datetime]) -> _Rejected:
    first, second = readings
    return _Rejected(_error(row_number, column, CLOCK_CHANGE.format(
        text=text, zone=tz, first=first.isoformat(), second=second.isoformat())))


def _required_type(row: dict[str, str], row_number: int) -> str:
    tx_type = row.get("type", "").strip().lower()
    if not tx_type:
        raise _Rejected(_error(row_number, "type", "Transaction type is required."))
    if tx_type not in VALID_TYPES:
        raise _Rejected(_error(
            row_number, "type", f"Invalid type '{tx_type}'. Must be one of: Deposit, Withdrawal, Transfer, Buy, Sell.",
        ))
    return tx_type.title()


def _required_amount(row: dict[str, str], row_number: int) -> Decimal:
    amount_str = row.get("amount", "").strip()
    if not amount_str:
        raise _Rejected(_error(row_number, "amount", "Amount is required."))
    amount = _parse_decimal(amount_str, BTC_PLACES)
    if amount is None:
        raise _Rejected(_error(
            row_number, "amount",
            f"Invalid amount '{amount_str}'. Must be a positive number with up to {number_limits(BTC_PLACES)}."
            + decimal_comma_note(amount_str),
        ))
    if amount <= 0:
        raise _Rejected(_error(row_number, "amount", "Amount must be positive."))
    return amount


def _check_amount_limits(amount: Decimal, tx_type: str, from_id: int, to_id: int, row_number: int,
                         book: AccountBook) -> None:
    """The save's limits for the amount (transaction.amount_problem, #266,
    #285): cents at most in dollars, 21,000,000 at most in bitcoin. The
    column itself takes a BTC amount's 8 places."""
    problem = amount_problem(amount, tx_type, _amount_currency(tx_type, from_id, to_id, book))
    if problem:
        raise _Rejected(_error(row_number, "amount", problem))


def _required_accounts(row: dict[str, str], row_number: int, book: AccountBook) -> tuple[str, int, str, int]:
    """(from name, from id, to name, to id): both names given before either
    is looked up, each by the book (a reserved name, then a name now,
    ignoring case: 5.11), and each one of yours or External (5.10): never
    BTC Fees or USD Fees, the ledger's own (#266)."""
    from_name = row.get("from_account", "").strip()
    to_name = row.get("to_account", "").strip()
    if not from_name:
        raise _Rejected(_error(row_number, "from_account", "From account is required."))
    if not to_name:
        raise _Rejected(_error(row_number, "to_account", "To account is required."))
    ids = []
    for column, name in (("from_account", from_name), ("to_account", to_name)):
        account_id = book.id_for(name)
        if account_id != ACCOUNT_EXTERNAL and not book.is_yours(account_id):
            names = ", ".join(book.name(i) for i in book.yours())
            raise _Rejected(_error(row_number, column, UNKNOWN_ACCOUNT.format(name=name, names=names)))
        ids.append(account_id)
    return from_name, ids[0], to_name, ids[1]


def _hidden_accounts(from_id: int, to_id: int, row_number: int, book: AccountBook) -> list[CSVParseError]:
    """A warning for each hidden account the row names (5.5): still yours,
    so an old file imports again, but one the owner stopped using."""
    sides = (("from_account", from_id), ("to_account", to_id)) if to_id != from_id else (("from_account", from_id),)
    return [_warning(row_number, column, HIDDEN_ACCOUNT.format(name=book.name(account_id)))
            for column, account_id in sides if book.is_hidden(account_id)]


def _optional_amounts(row: dict[str, str], row_number: int) -> dict[str, Decimal | None]:
    """The optional numbers; every one that isn't valid is an error."""
    errors: list[CSVParseError] = []
    amounts = {
        column: _optional_decimal(row, column, places, row_number, errors)
        for column, places in (("cost_basis_usd", USD_PLACES), ("proceeds_usd", USD_PLACES), ("fee_amount", BTC_PLACES),
                               ("fee_usd", USD_PLACES), ("fmv_usd", USD_PLACES))
    }
    if errors:
        raise _Rejected(*errors)
    return amounts


def _options(row: dict[str, str], row_number: int, tx_type: str) -> dict[str, str | None]:
    """The text columns; fee_usd_typed, cost_basis_typed, broker_reporting
    and fee_currency must be one of their values, and a source or purpose
    (saved as written) one line of text."""
    options = {
        "fee_currency": row.get("fee_currency", "").strip().upper() or None,
        "source": row.get("source", "").strip() or None,
        "purpose": row.get("purpose", "").strip() or None,
        "notes": row.get("notes", "").strip() or None,
        "broker_reporting": row.get("broker_reporting", "").strip().lower() or None,
        "fee_usd_typed": (row.get("fee_usd_typed") or "").strip().lower(),
        "cost_basis_typed": (row.get("cost_basis_typed") or "").strip().lower(),
        "proceeds_typed": (row.get("proceeds_typed") or "").strip().lower(),
        "price_moment": (row.get("price_moment") or "").strip().lower() or None,
        "fmv_typed": (row.get("fmv_typed") or "").strip().lower(),
    }
    for column in ("fee_usd_typed", "cost_basis_typed", "proceeds_typed", "fmv_typed"):
        if options[column] not in ("", "yes", "no"):
            raise _Rejected(_error(
                row_number, column, f"Invalid {column} '{options[column]}'. Must be yes, no or blank.",
            ))
    if options["price_moment"] not in (None, "hour", "day"):
        raise _Rejected(_error(
            row_number, "price_moment", f"Invalid price_moment '{options['price_moment']}'. Must be hour, day or blank.",
        ))
    broker_reporting = options["broker_reporting"]
    if broker_reporting and broker_reporting not in BROKER_REPORTING_VALUES:
        raise _Rejected(_error(
            row_number, "broker_reporting",
            f"Invalid broker_reporting '{broker_reporting}'. Must be none, proceeds or basis (blank: automatic).",
        ))
    if broker_reporting and tx_type not in BROKER_REPORTING_TYPES:
        raise _Rejected(_error(
            row_number, "broker_reporting",
            f"broker_reporting can only be set on a Sell or Withdrawal, not a {tx_type}.",
        ))
    if options["fee_currency"] and options["fee_currency"] not in FEE_CURRENCIES:
        raise _Rejected(_error(
            row_number, "fee_currency", f"Invalid fee currency '{options['fee_currency']}'. Must be USD or BTC.",
        ))
    for column in ("source", "purpose"):
        problem = text_problem(column, options[column])  # the save's length (#285)
        if problem:
            raise _Rejected(_error(row_number, column, problem))
        if options[column] and has_control_character(options[column]):
            raise _Rejected(_error(row_number, column, TEXT_ON_ONE_LINE.format(column)))
    return options


def _transaction_data(row: _Row, warnings: list[CSVParseError]) -> dict[str, Any]:
    """The row as create_transaction_record takes it. A fee_usd or fmv_usd
    the row can't carry is ignored with a warning."""
    tx_data: dict[str, Any] = {
        "type": row.tx_type,
        "timestamp": row.timestamp,
        "amount": row.amount,
        "from_account_id": row.from_id,
        "to_account_id": row.to_id,
    }
    tx_data.update(_amount_fields(row))
    if row.source:
        tx_data["source"] = row.source
    if row.purpose:
        tx_data["purpose"] = row.purpose
    tx_data.update(_fee_usd_fields(row, tx_data.get("fee_currency"), warnings))
    tx_data.update(_fmv_fields(row, warnings))
    if row.broker_reporting:
        tx_data["broker_reporting"] = row.broker_reporting
    if row.acquired_at:
        tx_data["acquired_at"] = row.acquired_at
    if row.price_moment:
        tx_data["price_moment"] = row.price_moment
    return tx_data


def _amount_fields(row: _Row) -> dict[str, Any]:
    fields: dict[str, Any] = {}
    if row.cost_basis_usd is not None:
        fields["cost_basis_usd"] = row.cost_basis_usd
        if row.cost_basis_typed == "no":  # an income value priced (kept only on income)
            fields["cost_basis_from_price"] = True
    if row.proceeds_usd is not None:
        fields["proceeds_usd"] = row.proceeds_usd
        if row.tx_type == "Sell":
            # Record the gross like the UI form does. Without it, every
            # scorched-earth recalculation re-derives net proceeds from the
            # already-net stored value and subtracts the USD fee again.
            fields["gross_proceeds_usd"] = row.proceeds_usd
        if row.proceeds_typed == "no":  # a Spent's proceeds priced (kept only on a Spent)
            fields["proceeds_from_price"] = True
    if row.fee_amount is not None:  # a 0 too: an export's zero fee comes back as it was saved
        fields["fee_amount"] = row.fee_amount
        fields["fee_currency"] = row.fee_currency or _fee_currency_used(row)
    return fields


def _fee_usd_fields(row: _Row, fee_currency: str | None, warnings: list[CSVParseError]) -> dict[str, Any]:
    """A BTC fee's USD value, kept as given; "no" in fee_usd_typed marks it
    as priced from the day rather than typed."""
    if row.fee_usd is None:
        return {}
    if fee_currency != "BTC":
        warnings.append(_warning(
            row.number, "fee_usd", "fee_usd is ignored: it is the USD value of a BTC fee, and this row has none.",
        ))
        return {}
    if row.fee_usd_typed == "no":
        return {"fee_usd": row.fee_usd, "fee_usd_from_price": True}
    return {"fee_usd": row.fee_usd}


def _fmv_fields(row: _Row, warnings: list[CSVParseError]) -> dict[str, Any]:
    if row.fmv_usd is None:
        return {}
    if row.tx_type == "Withdrawal" and normalized(row.purpose) in GIFT_LIKE_PURPOSES:
        # "no" in fmv_typed: the value came from the price (#255), so an edit prices it again
        return {"fmv_usd": row.fmv_usd, **({"fmv_from_price": True} if row.fmv_typed == "no" else {})}
    warnings.append(_warning(row.number, "fmv_usd", "fmv_usd is ignored: it is for Gift, Donation and Lost withdrawals."))
    return {}


def _amount_currency(tx_type: str, from_id: int, to_id: int, book: AccountBook) -> str | None:
    """What the amount is counted in, as the ledger counts it
    (transaction._check_amount): the receiving account's currency for a
    Deposit or Buy, the sending account's otherwise; None for External."""
    return book.currency(to_id if tx_type in ("Deposit", "Buy") else from_id)


def _preview(row: _Row) -> CSVRowPreview:
    # The accounts' names now, as the CSV export writes them ("Exchange
    # USD", not the typed name in title case, #254)
    return CSVRowPreview(
        row_number=row.number,
        date=row.timestamp,
        type=row.tx_type,
        amount=row.amount,
        amount_currency=_amount_currency(row.tx_type, row.from_id, row.to_id, row.book),
        from_account=row.book.name(row.from_id),
        to_account=row.book.name(row.to_id),
        cost_basis_usd=row.cost_basis_usd,
        proceeds_usd=row.proceeds_usd,
        fee_amount=row.fee_amount,
        fee_currency=row.fee_currency,
        source=row.source,
        purpose=row.purpose,
        notes=row.notes,
    )


_DATE_FORMATS = [
    # (format, has a timezone, date only)
    ("%Y-%m-%dT%H:%M:%SZ", True, False),
    ("%Y-%m-%dT%H:%M:%S%z", True, False),
    ("%Y-%m-%d %H:%M:%S UTC", True, False),
    ("%Y-%m-%dT%H:%M:%S", False, False),
    ("%Y-%m-%d %H:%M:%S", False, False),
    ("%Y-%m-%d", False, True),
    ("%m/%d/%Y %H:%M:%S", False, False),
    ("%m/%d/%Y", False, True),
]


def _parse_date(date_str: str, tz=timezone.utc) -> datetime | None:
    """
    The date as a UTC datetime. A time without a timezone is local to `tz`
    (the tax timezone), and a date alone means noon there: read as UTC,
    "2024-01-01" would be Dec 31 2023 in a US tax timezone, another tax
    year. "Z", an offset or " UTC" is honored. One outside Python's years
    in UTC raises DateOutOfRange (#211).
    """
    written = _written(date_str)
    if written is None:
        return None
    dt, has_tz, date_only = written
    if date_only:
        return local_noon_utc(dt.date(), tz)
    if not has_tz:
        dt = dt.replace(tzinfo=tz)
    return as_utc(dt)


def _written(date_str: str) -> tuple[datetime, bool, bool] | None:
    """(the date and time as written, whether it says its timezone, whether
    it is a date alone) by the first of _DATE_FORMATS that reads it; None
    when none does."""
    for fmt, has_tz, date_only in _DATE_FORMATS:
        try:
            dt = datetime.strptime(date_str, fmt)
        except ValueError:
            continue
        if fmt.endswith("Z") or fmt.endswith(" UTC"):
            dt = dt.replace(tzinfo=timezone.utc)
        return dt, has_tz, date_only
    return None


def _clock_change(date_str: str, tz) -> tuple[datetime, datetime] | None:
    """A time written without a timezone that the clocks of `tz` skip or
    repeat (CLOCK_CHANGE): its two readings, the offset before the change
    and the one after. A date alone is its noon, which only a day a zone
    left out skips (30 December 2011 in Pacific/Apia). None for a time that
    says its timezone and every other time."""
    written = _written(date_str)
    if written is None or written[1]:
        return None
    return clock_readings(written[0], written[2], tz)


def clock_readings(local: datetime, date_only: bool, tz) -> tuple[datetime, datetime] | None:
    """The two readings of a date and time written without a timezone
    (`local`; a date alone is its noon) when the clocks of `tz` skip or
    repeat it; None for every other. The AI's rows are asked the same
    (entry_import, #1034)."""
    naive = local.replace(hour=12) if date_only else local
    first, second = naive.replace(tzinfo=tz, fold=0), naive.replace(tzinfo=tz, fold=1)
    return (first, second) if first.utcoffset() != second.utcoffset() else None


def _two_days(text: str, tz) -> tuple[datetime, datetime] | None:
    """The two readings (_clock_change) of a time in `acquired_at`, when
    they are two days in `tz`. Only its day is kept, so a clock-change time
    is unclear only where the clocks change at midnight (Havana: 00:30 is
    01:30 that day or 23:30 the day before). None for a date alone:
    BitcoinTX's export writes one, so none is refused."""
    readings = _clock_change(text, tz)
    if readings is None or _written(text)[2]:
        return None
    first, second = readings
    return readings if local_date(first, tz) != local_date(second, tz) else None


def _two_readings(text: str) -> tuple[date, date] | None:
    """(month first, as BitcoinTX reads it; day first) for a date with
    slashes whose day and month can change places (TWO_WAYS): 05/03/2024.
    None for 05/13/2024, 05/05/2024 and a date written year first."""
    written = _written(text) if "/" in text else None
    if written is None:
        return None
    day = written[0].date()
    if day.day > 12 or day.day == day.month:
        return None
    return day, day.replace(month=day.day, day=day.month)


# A number column takes the API's rule (schemas/transaction.py) for its
# decimal places: a BTC column's or a USD column's, on the value and on the
# value as stored (a larger one would be saved, then fail every listing).
_NUMBER_RULES = {
    BTC_PLACES: (validate_btc_storable, BTC_DIGITS),
    USD_PLACES: (validate_usd_storable, USD_DIGITS),
}


def _parse_decimal(value: str, max_decimals: int) -> Decimal | None:
    """
    The number, or None when it's empty or breaks the rule of a column with
    `max_decimals` places: not a finite number, more decimal places, or more
    digits before the point, as given or as stored, or a comma that isn't a
    thousands separator, or an underscore. Places are counted on the number,
    so "1E-9" doesn't pass as 0 decimals.
    """
    if not value or not _separators_readable(value):
        return None
    rule, _digits = _NUMBER_RULES[max_decimals]
    try:
        number = rule(Decimal(value.replace(",", "")))
    except (InvalidOperation, ValueError):
        return None
    # A zero with an exponent past the column's places ("0E-999999999")
    # would be written out in full; "0.00" stays as typed
    if number == 0 and not -max_decimals <= number.as_tuple().exponent <= 0:
        return Decimal(0)
    return number


# A comma separates thousands only between groups of three digits before the
# point, the first group without a leading zero ("1,000", "12,345.67").
# Dropped anywhere else, a decimal comma would make "0,5" BTC 5, "0,500" 500
# and "21.000,00" dollars 21 (#452). An underscore, which Decimal drops too
# ("0_5" is 5), is never a separator.
_THOUSANDS = re.compile(r"[+-]?[1-9][0-9]{0,2}(,[0-9]{3})+(\.[0-9]*)?")
# Only digits, points and commas: when such a number's commas aren't
# thousands separators, they're why it's refused
_DIGITS_AND_SEPARATORS = re.compile(r"[+-]?[0-9.,]+")
_DECIMAL_COMMA = ("A comma is read only as a thousands separator in dollars (1,000.50), never in bitcoin:"
                  " write decimals with a point (0.5, not 0,5).")
# A bitcoin amount takes no thousands separator at all: a spreadsheet that
# writes decimals with a comma writes 2.5 BTC as "2,500", which the thousands
# rule would read as 2500 BTC (#953). The exchange reader refuses one too.
BTC_COMMA = ("A bitcoin amount takes no comma: write decimals with a point and no thousands separator"
             " (2.5 or 1234, not 2,5 or 1,234).")


def _separators_readable(value: str) -> bool:
    """True when the number has no underscore, and no comma but thousands separators."""
    return "_" not in value and ("," not in value or _THOUSANDS.fullmatch(value) is not None)


def decimal_comma_note(value: str) -> str:
    """What a refusal adds when a comma is why: _DECIMAL_COMMA, after a
    space. Not for "$1,000.00": its commas are fine, its "$" isn't."""
    if "," in value and not _THOUSANDS.fullmatch(value) and _DIGITS_AND_SEPARATORS.fullmatch(value):
        return f" {_DECIMAL_COMMA}"
    return ""


def number_limits(max_decimals: int) -> str:
    """The rule of a column with `max_decimals` places, as its messages say it."""
    _rule, digits = _NUMBER_RULES[max_decimals]
    return f"{max_decimals} decimal places and {digits} digits before the decimal point"


def number_text(value: Decimal | None) -> str:
    """
    A number as the row check reads it, for the imports that start from
    numbers (River's rows, the JSON entry import): its own text, blank for
    None. It stays short however far out of range the value is (written out,
    1E+999999 has a million digits), and the check then refuses it.
    """
    return str(value) if value is not None else ""


def _optional_decimal(
    row: dict[str, str], column: str, max_decimals: int, row_number: int, errors: list[CSVParseError]
) -> Decimal | None:
    """
    An optional number: None when blank. A value that isn't a valid number
    is an error rather than dropped (a basis of "1.123" must not become "no
    basis").
    """
    raw = (row.get(column) or "").strip()
    if not raw:
        return None
    value = _parse_decimal(raw, max_decimals)
    if value is None:
        errors.append(_error(
            row_number, column,
            f"Invalid {column} '{raw}': a number with at most {number_limits(max_decimals)}." + decimal_comma_note(raw),
        ))
    elif value < 0:
        errors.append(_error(row_number, column, f"{column} can't be negative."))
        return None
    return value


def _validate_accounts_for_type(tx_type: str, from_id: int, to_id: int, row_number: int,
                                book: AccountBook) -> list[CSVParseError]:
    """Every account rule of the type the row breaks, each under its column
    (from_account, to_account), in the save's words (account_problems)."""
    return [
        _error(row_number, f"{side}_account", message)
        for side, message in account_problems(tx_type, from_id, to_id, book)
    ]


def _validate_type_specific(row: _Row) -> tuple[list[CSVParseError], list[CSVParseError]]:
    """The type's own rules: (errors, warnings)."""
    found = [*_TYPE_RULES[row.tx_type](row), *_fee_cents_rule(row)]
    return [f for f in found if f.severity == "error"], [f for f in found if f.severity == "warning"]


def _fee_cents_rule(row: _Row):
    """A fee in dollars is in cents, in the currency the import sends (#298);
    a fee given in another currency than its type's gets that error alone."""
    own = _fee_currency_used(row)
    if row.fee_currency and row.fee_currency != own:
        return
    fee_cur = row.fee_currency or own
    yield from _problem(row, "fee_amount", fee_cents_problem(row.fee_amount or Decimal(0), fee_cur))


def _trade_rules(row: _Row):
    """A Buy needs its cost basis, a Sell its proceeds; both pay a USD fee."""
    column = "cost_basis_usd" if row.tx_type == "Buy" else "proceeds_usd"
    if getattr(row, column) is None:
        yield _error(row.number, column, f"{column} is required for {row.tx_type} transactions.")
    if row.fee_currency and row.fee_currency != "USD":
        yield _error(row.number, "fee_currency", f"{row.tx_type} fee must be in USD.")
    elif row.tx_type == "Sell" and row.proceeds_usd is not None:
        yield from _problem(row, "fee_amount", sell_fee_problem(row.proceeds_usd, row.fee_amount or Decimal(0)))


def _problem(row: _Row, column: str, problem: str | None):
    """The save's problem with the row (a transaction helper's), as its error."""
    if problem:
        yield _error(row.number, column, problem)


def _fee_currency_rules(row: _Row):
    """A deposit's or withdrawal's fee in its account's currency, as the save
    sees it (#285): the currency given; a blank one is the account's (#303)."""
    problem = fee_currency_problem(
        row.tx_type, row.fee_amount or Decimal(0), row.fee_currency or _fee_currency_used(row),
        row.book.currency(row.from_id), row.book.currency(row.to_id))
    yield from _problem(row, "fee_currency", problem)


# What a blank value in a deposit valued when acquired becomes, by source
_VALUED_AS = {
    INHERITED_SOURCE: ("the BTC price at noon on the date of death in acquired_at, in the tax timezone (its cost"
                       " basis, not income; if the estate valued the coins, type that value)"),
    "rebate": "that hour's BTC price (its market value at receipt, a rebate, not income)",
}


def _deposit_rules(row: _Row):
    yield from _fee_currency_rules(row)
    source = row.source
    into_btc = row.book.is_btc(row.to_id)
    if source and normalized(source) not in {c.lower() for c in DEPOSIT_SOURCES}:
        yield _error(row.number, "source", DEPOSIT_SOURCE_UNKNOWN)
        return
    if into_btc and normalized(source) == INHERITED_SOURCE and row.acquired_at is None:
        yield _error(row.number, "acquired_at", INHERITED_NEEDS_DATE)
    if not row.cost_basis_usd and source and normalized(source) in VALUED_AT_RECEIPT and into_btc:
        valued_as = _VALUED_AS.get(normalized(source),
                                   "that hour's BTC price (its market value at receipt, which is also the income)")
        yield _warning(
            row.number, "cost_basis_usd",
            f"No cost_basis_usd for this {source} deposit. It will be valued at {valued_as}.",
        )
    elif row.cost_basis_usd is None and into_btc:
        # A blank basis would make the whole value gain when it's sold.
        yield _error(row.number, "cost_basis_usd", DEPOSIT_BASIS_REQUIRED)


def _withdrawal_rules(row: _Row):
    yield from _fee_currency_rules(row)
    if not row.book.is_btc(row.from_id):
        return
    purpose = normalized(row.purpose)
    if purpose not in ("spent", "gift", "donation", "lost"):
        yield _error(row.number, "purpose", "A BTC withdrawal needs a purpose: Spent, Gift, Donation or Lost.")
    if purpose == "spent" and row.proceeds_usd is None:
        yield _warning(
            row.number, "proceeds_usd",
            "Withdrawal with purpose='Spent' has no proceeds_usd. Will calculate from market value.",
        )


def _transfer_rules(row: _Row):
    # The fee is paid from the account sending: BTC between bitcoin accounts,
    # USD between dollar accounts.
    expected = "BTC" if row.book.is_btc(row.from_id) else "USD"
    if row.fee_currency and row.fee_currency != expected:
        yield _error(row.number, "fee_currency", f"A transfer from this account pays its fee in {expected}.")
    else:  # a fee in the account's currency, comparable with the amount
        yield from _problem(row, "fee_amount", transfer_fee_problem(
            row.book.currency(row.from_id), row.fee_amount or Decimal(0), row.amount))
    if row.from_id == row.to_id and row.book.is_btc(row.from_id) and not row.fee_amount:
        yield _error(row.number, "fee_amount", SAME_ACCOUNT_NEEDS_FEE)


_TYPE_RULES = {
    "Buy": _trade_rules,
    "Sell": _trade_rules,
    "Deposit": _deposit_rules,
    "Withdrawal": _withdrawal_rules,
    "Transfer": _transfer_rules,
}


def _fee_currency_used(row: _Row) -> str | None:
    """The fee currency when the row leaves it blank, as the save fills it
    in (#303's fee_currency_used, 5.11): USD for a Buy or Sell, else the
    currency of the account it's paid from, a deposit's of the account it
    goes into."""
    return fee_currency_used(row.tx_type, None, row.book.currency(row.from_id), row.book.currency(row.to_id))


def check_database_empty(db: Session) -> tuple[bool, int]:
    """(whether the ledger is empty, how many transactions it has)."""
    count = db.query(Transaction).count()
    return count == 0, count


class ImportBusy(Exception):
    """SQLite's write lock wasn't free within its 5 s wait, before the
    import's first write: nothing saved (routers/csv_import.import_failure
    answers it as busy)."""


def execute_import(
    db: Session, transactions: list[dict[str, Any]], check: Callable[[], list[dict[str, Any]]] | None = None,
) -> int:
    """
    Save every transaction (parse_csv_file's) and commit once: if one is
    refused, none is saved. Returns how many were saved. check(), when
    given, runs once SQLite's write lock is held, before the first write,
    and returns those of `transactions` to save (River's duplicate check)
    or refuses them (the CSV import's empty ledger): the check and the
    writes hold one lock, so two imports at once can't both find the ledger
    without the other's rows (#454). The rows' prices are found before the
    lock (#426); a price a row needs once earlier rows are written is looked
    for with the lock free, and the check and the rows run again from the
    file's values (hourly_prices.with_prices_found). ImportBusy when the
    lock wasn't free.
    """
    # By timestamp only; rows at the same time keep the file's order (a
    # stable sort). The ledger replays same-time transactions in the order
    # they were saved, and an export lists them in that order, so a round
    # trip gives back the same FIFO results. (A fixed type order here, e.g.
    # Transfer before Sell, changed which lots a same-time sale used.)
    sorted_txns = sorted(transactions, key=lambda x: x["timestamp"])

    def save() -> int:
        find_prices_first(db, sorted_txns)  # before the lock (#426)
        if not take_write_lock(db):
            raise ImportBusy
        try:
            saved = create_in_time_order(db, sorted_txns if check is None else check())
            db.commit()
            return saved
        except Exception:
            db.rollback()
            raise

    return hourly_prices.with_prices_found(db, save, *sorted_txns)


def create_in_time_order(db: Session, transactions: list[dict[str, Any]]) -> int:
    """Each transaction created, uncommitted, by timestamp (rows at the same
    time in the file's order: execute_import); how many. A row's chosen
    coins name rows saved before it, by their ids in the file (#711)."""
    to_save = sorted(transactions, key=lambda x: x["timestamp"])
    made: dict[int, int] = {}
    for tx_data in to_save:
        csv_choices.name_by_ids(tx_data, made)
        try:
            tx = create_transaction_record(tx_data, db, auto_commit=False)
        except HTTPException as e:
            if not tx_data.get(csv_choices.CHOSEN):
                raise
            raise csv_choices.in_the_files_words(e, tx_data, made) from e
        csv_choices.note_saved(tx, tx_data, made)
    return len(to_save)


# The template's sample rows, in date order: at least one of each type, both
# ways to buy (Exchange USD, and Bank for an auto-buy), every deposit source
# and withdrawal purpose. Their balances add up and every BTC fee has its
# fee_usd, so the file imports as it is, even before a price source is
# chosen or with prices off. The columns a row doesn't give are left blank.
TEMPLATE_ROWS = [
    # USD in, and to the exchange
    ["2024-01-01T10:00:00Z", "Deposit", "20000.00", "External", "Bank",
     "", "", "", "", "", "", "Initial USD deposit to bank"],
    ["2024-01-02T10:00:00Z", "Transfer", "20000.00", "Bank", "Exchange USD",
     "", "", "", "", "", "", "Move USD to exchange for trading"],
    # Buys
    ["2024-01-03T10:00:00Z", "Buy", "0.5", "Exchange USD", "Exchange BTC",
     "10000.00", "", "50.00", "USD", "", "", "Buy 0.5 BTC at $20k/BTC with $50 fee"],
    ["2024-01-04T10:00:00Z", "Buy", "0.1", "Bank", "Exchange BTC",
     "2000.00", "", "10.00", "USD", "", "", "Buy BTC paid straight from a bank"],
    # BTC deposits, every source
    ["2024-01-10T10:00:00Z", "Deposit", "1.0", "External", "Wallet",
     "20000.00", "", "", "", "MyBTC", "", "My own BTC from a wallet BitcoinTX doesn't track"],
    ["2024-01-15T10:00:00Z", "Deposit", "0.1", "External", "Wallet",
     "0", "", "", "", "Gift", "", "BTC received as a birthday gift; cost_basis_usd is the giver's basis (0 if unknown)"],
    ["2024-01-20T10:00:00Z", "Deposit", "0.05", "External", "Wallet",
     "2500.00", "", "", "", "Income", "", "Payment received for freelance work"],
    ["2024-01-25T10:00:00Z", "Deposit", "0.02", "External", "Wallet",
     "1000.00", "", "", "", "Interest", "", "Interest earned from lending"],
    ["2024-01-28T10:00:00Z", "Deposit", "0.001", "External", "Wallet",
     "50.00", "", "", "", "Rebate", "", "Rewards card sats-back (not income; its value is its cost basis)"],
    ["2024-01-30T10:00:00Z", "Deposit", "0.01", "External", "Wallet",
     "500.00", "", "", "", "Reward", "", "Mining or staking reward"],
    ["2024-01-31T10:00:00Z", "Deposit", "0.02", "External", "Wallet",
     "1000.00", "", "", "", "", "", "BTC deposit with no specific source"],
    ["2024-01-31T12:00:00Z", "Deposit", "0.01", "External", "Wallet",
     "420.00", "", "", "", "Inherited", "",
     "Inherited BTC: cost_basis_usd is its value on the date of death (acquired_at); always long-term",
     "", "", "", "", "", "2023-12-05"],
    # To the exchange, a sale, and the proceeds back to the bank
    ["2024-02-01T10:00:00Z", "Transfer", "0.5", "Wallet", "Exchange BTC",
     "", "", "0.0001", "BTC", "", "", "Move BTC to exchange for trading", "4.30"],
    ["2024-02-10T10:00:00Z", "Sell", "0.3", "Exchange BTC", "Exchange USD",
     "", "18000.00", "10.00", "USD", "", "", "Sell 0.3 BTC for $18,000 with $10 fee"],
    ["2024-02-15T10:00:00Z", "Transfer", "15000.00", "Exchange USD", "Bank",
     "", "", "", "", "", "", "Move profits back to bank"],
    ["2024-02-20T10:00:00Z", "Transfer", "0.2", "Exchange BTC", "Wallet",
     "", "", "0.0001", "BTC", "", "", "Move BTC to wallet; fee_usd is what the fee was worth (blank: that hour's price)",
     "5.20"],
    ["2024-02-25T10:00:00Z", "Transfer", "0.3", "Wallet", "Wallet",
     "", "", "0.00005", "BTC", "", "",
     "Consolidate the wallet's coins (UTXOs): only the network fee is recorded, as a small disposal", "2.60"],
    # Withdrawals: USD, then BTC for every purpose
    ["2024-03-01T10:00:00Z", "Withdrawal", "5000.00", "Bank", "External",
     "", "", "", "", "", "", "USD withdrawal for expenses"],
    ["2024-03-10T10:00:00Z", "Withdrawal", "0.15", "Wallet", "External",
     "", "9000.00", "0.0001", "BTC", "", "Spent",
     "Spent BTC on purchase (taxable event); chosen_coins: the coins you chose to send, by the id of the rows that "
     "acquired them (blank: the oldest coins first)", "6.85"],
    ["2024-03-15T10:00:00Z", "Withdrawal", "0.1", "Wallet", "External",
     "", "", "0.0001", "BTC", "", "Gift", "Gifted BTC to family (non-taxable for giver); fmv_usd is its value when it left (blank: the price when that hour began)",
     "6.80", "6800.00"],
    ["2024-03-20T10:00:00Z", "Withdrawal", "0.05", "Wallet", "External",
     "", "", "0.0001", "BTC", "", "Donation", "Donated BTC to charity (non-taxable)", "6.70"],
    ["2024-03-25T10:00:00Z", "Withdrawal", "0.03", "Wallet", "External",
     "", "", "", "", "", "Lost", "Lost access to BTC (no gain or loss; not on Form 8949)"],
]


# The template's chosen coins (#711), by row id: the Spent of 2024-03-10
# chooses its coins from the My BTC and Gift deposits, not the oldest (the
# coins moved back from the exchange on 2024-02-20 were bought before them)
TEMPLATE_CHOICES = {19: "id 5: 0.0501; id 6: 0.1"}


def generate_template_csv() -> str:
    """The CSV template: the header and TEMPLATE_ROWS, each row's id its
    place (a label: any whole numbers would do)."""
    output = io.StringIO()
    writer = csv.writer(output)
    writer.writerow(CSV_COLUMNS)
    own = len(CSV_COLUMNS) - len(csv_choices.COLUMNS)
    for row_id, cells in enumerate(TEMPLATE_ROWS, start=1):
        writer.writerow(cells + [""] * (own - len(cells)) + [str(row_id), TEMPLATE_CHOICES.get(row_id, ""), ""])
    return output.getvalue()
