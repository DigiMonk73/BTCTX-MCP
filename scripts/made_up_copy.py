#!/usr/bin/env python3
"""
A made-up copy of an exchange's CSV export: the same layout, with every
value that is about you replaced.

    python3 scripts/made_up_copy.py ~/Downloads/export.csv
    python3 scripts/made_up_copy.py export.csv -o copy.csv --rows 2
    python3 scripts/made_up_copy.py export.csv --list-hidden
    python3 scripts/made_up_copy.py export.csv --keep "Bitcoin Payment"

BitcoinTX's ready-made imports for Coinbase, Kraken, Strike, Swan and Cash
App were built from each exchange's published format, and the screen
offers none of them until it has met a real export (#1131). A real export never leaves
its owner's computer (docs/AGENT-TESTS.md, "MAP"), so this writes a copy
that can: run it where the file is, read the copy, and share the copy
(the "Exchange export sample" issue form). It reads one file and writes
one new file, made-up-copy.csv in the folder it is run from, and asks
nothing of the network.

The one line written as it is in the file is the header, the column
names. It is found from the rows, never guessed from one line: the rows at
the end of the file that each hold a date in the same column are the
transactions, and the line above them is the header. It must read as
column names: a name over every column that holds values, none twice,
none that is a value of its own column, each with a letter, and no digit
or "@" (so a real "Amount 1" is refused too: the safe side), and no
line of names right above it. The script
then shows that line and asks whether it is column names before it writes
anything. A file with no dated rows at its end (no transactions, a line
of totals after them, dates written a way this doesn't know) is refused,
and so is one with a second table above the last.

What the copy keeps, because the import depends on it: the lines above
the header (their words replaced) and the header, the delimiter, quotes,
line endings and encoding, which cells are blank, a number's sign,
currency sign, unit and count of decimals, whether it is written with
thousands separators, a date's format, AM or PM and time zone (Z, UTC,
GMT, the US zones, an offset) and the rows' order in time, a zero, a cell
with no letter or digit ("-"), and a cell of at most four words that are
all an exchange's own (Buy, Sell, completed, BTC…).

What it replaces, cell by cell:
- a number: other digits, one to three before the decimals whatever it
  had ("12.50" and "950,000.00" look alike, but for the thousands
  separator, which says 1,000 or more); a whole number of 12 digits or
  more is an id and keeps its length;
- a date and time: a made-up one from 2001 on, before any exchange, written
  the same way, with day and month both 12 or less, so it reads as a date
  whichever comes first;
- anything else (an id, an address, a name, a note, a word the script
  doesn't know): each letter another letter, each digit another digit,
  the same value always the same way within the file. Its length and
  ASCII punctuation stay: an id's or an address's shape is layout. Every
  character outside ASCII in it (an accented letter, a letter or a mark
  of another script, an emoji, a no-break space) becomes a plain letter;
  only "€" or "£" before a number stays.

It cannot know that "Cash" is your surname or that "gift for bank" is
your note: a cell made only of exchanges' words is kept. And a time
zone's letters (EST) and AM or PM stay, because the import reads them.
And a file with no line of column names, whose one line above its rows
is a title in words, can't be told from one with a header: the script
asks you, and only you can say. So answer that question with care, and
read the copy yourself before sharing it.

A word it doesn't know may be a kind of row the import should learn, so
it says when words were hidden; --list-hidden shows them on this
computer, from every row of the file, and --keep keeps one that is the
exchange's word and not about you.

At most --rows rows (3) of each kind are written, so the copy doesn't say
how many transactions a file of any size holds. Since its numbers are
made up, a row's total no longer equals its parts: the copy shows the
layout, never figures. It never writes over a file, and checks before
writing that no replaced value is still in the copy.
"""

from __future__ import annotations

import argparse
import re
import secrets
import sys
from collections import Counter
from dataclasses import dataclass, field
from pathlib import Path

RNG = secrets.SystemRandom()
DELIMITERS = (",", ";", "\t", "|")
# What is stripped from a cell's ends: ASCII only, since a no-break space is a byte of a letter in
# a file read byte by byte, and tells as one
SPACES = " \t\r\n"
COPY_NAME = "made-up-copy.csv"
BY_HAND = "Type the file's column names into the issue form by hand instead."
ROWS_OF_A_KIND, MOST_ROWS_OF_A_KIND = 3, 20
# A cell of more words than this is a sentence, replaced even when each word is an exchange's
MOST_WORDS_KEPT = 4
# A replaced value with this many digits or letters is looked for in the copy before it is written
LONG_ENOUGH_TO_CHECK = 6
# A whole number this long is an id, never an amount, and keeps its length
ID_DIGITS = 12
# Draws of a replacement before giving up on a value chance keeps handing back
TRIES = 200
# The made-up dates start here and stop before bitcoin did, so none can be a date of a real export
FIRST_YEAR, LAST_YEAR = 2001, 2008

# An exchange's own words: a cell made only of these says nothing about its owner.
# backend/tests/test_made_up_copy.py fails when a ready-made mapping reads a word missing here.
WORDS = frozenset("""
    account ach activity adjustment advance advanced airdrop allocation and asset auto autoallocate
    autoallocation automatic bank bitcoin bonus boost btc buy cancel canceled cancelled card cash chain
    coinbase complete completed confirmed conversion convert credit crypto currency custodial daily deallocation
    debit declin declined deposit dividend earn eur exchange expired f fail failed false fee fiat for from fund
    funding futures gbp gift in income inflation instant interest invite kfee learning lightning limit main
    margin market migration monthly n na no none null on onchain one open order out p payment payout pending
    prepaid pro purchase receive received recurring referral refund refunded retail revers reversal reversed
    reward rewards rollover sale sats sell send sent settled spend spot staking status success successful swap
    t time to trade tradespot transaction transactions transfer true unstaking usd usdc usdt user utc wallet
    weekly wire withdraw withdrawal xbt xxbt y yes zusd
    cdt cst edt est gmt mdt mst pdt pst
""".split())

MONTHS = ("january", "february", "march", "april", "may", "june", "july", "august", "september", "october",
          "november", "december")

_TIME = (r"(?:(?:[T\s,]+|\s+at\s+)(?P<h>\d{1,2}):(?P<mi>\d\d)(?::(?P<sec>\d\d)(?:[.,](?P<frac>\d+))?)?"
         r"(?P<ap>\s*[AaPp]\.?[Mm]\.?)?)?")
# Only after a time, and only what a zone can be: a name an exchange writes and an offset of real
# hours. Any capitals would keep a name written after a date, any digits an id's ("2024-01-02-1234")
_OFFSET = r"(?:\s*[+-](?:0?\d|1[0-4])(?::?(?:00|15|30|45))?)?"
_ZONE = r"(?(h)(?:\s*(?:Z|UTC|GMT|[ECMP][SD]T))?" + _OFFSET + r"(?:\s*(?:UTC|GMT))?)"
_YEAR = r"(?P<y>(?:19|20)\d\d)"
# How a date is written: the year first, the year last (day and month in either order), or the month by name
YEAR_FIRST, YEAR_LAST, MONTH_NAMED, DAY_THEN_MONTH_NAMED = "year first", "year last", "month named", "day, month named"
DATES = {
    YEAR_FIRST: re.compile(_YEAR + r"(?P<s>[-/.])(?P<a>\d{1,2})(?P=s)(?P<b>\d{1,2})" + _TIME + _ZONE, re.ASCII),
    YEAR_LAST: re.compile(r"(?P<a>\d{1,2})(?P<s>[-/.])(?P<b>\d{1,2})(?P=s)(?P<y>(?:(?:19|20)\d\d|\d\d))" + _TIME + _ZONE,
                          re.ASCII),
    MONTH_NAMED: re.compile(r"(?P<mon>[A-Za-z]{3,9})\.?\s+(?P<b>\d{1,2}),?\s+" + _YEAR + _TIME + _ZONE, re.ASCII),
    DAY_THEN_MONTH_NAMED: re.compile(r"(?P<b>\d{1,2})[\s-](?P<mon>[A-Za-z]{3,9})\.?,?[\s-]" + _YEAR + _TIME + _ZONE,
                                     re.ASCII),
}
# At most one space between a number's sign, its currency sign and its digits: more would let a
# long run of spaces be tried every way
NUMBER = re.compile(r"(?P<lead>[-+(]?[ \t]?[$€£]?[ \t]?[-+]?)(?P<body>\d[\d.,]*|[.,]\d+)(?P<unit>[ \t]?[A-Za-z]{0,5})"
                    r"(?P<tail>\)?%?)")
DIGITS_IN_TEXT = re.compile(r"\d[\d.,]*\d|\d")
# A letter, and any character outside ASCII: an accent, a vowel sign or an emoji tells as a letter does
LETTER = r"(?:[^\W\d_]|[^\x00-\x7f])"
LETTER_OR_DIGIT = r"(?:[^\W_]|[^\x00-\x7f])"
# A column's name: a letter in it (a letter as Python counts them: a dash of any kind is none), and
# no "@" or digit. A real "Amount 1" is refused with a row's "Jan 2": the safe side to err on
NAME = re.compile(r"(?=.*[^\W\d_])[^@\d]*")
# The lines above the header are written (their values replaced); more than these is another table
MOST_LINES_ABOVE = 12

BLANK, KEPT, ZERO, AMOUNT, DATE, TEXT = "blank", "kept", "zero", "number", "date", "text"


@dataclass
class Cell:
    """One field of the file: its text, and whether the file put it in quotes."""
    value: str
    quoted: bool = False

    def written(self) -> str:
        return '"' + self.value.replace('"', '""') + '"' if self.quoted else self.value


@dataclass
class Row:
    """A line's cells and the line ending the file gave it."""
    cells: list[Cell]
    end: str = ""

    @property
    def blank(self) -> bool:
        return all(not cell.value.strip(SPACES) for cell in self.cells)


@dataclass
class Copy:
    """What is known of the file while its copy is made."""
    keep: frozenset[str] = frozenset()
    day_first: bool = False
    unpadded: set[str] = field(default_factory=set)
    ranks: dict[tuple, int] = field(default_factory=dict)
    replaced: dict[str, str] = field(default_factory=dict)
    hidden_words: set[str] = field(default_factory=set)


@dataclass
class Made:
    """The copy, ready to write: its text and encoding, the header as it
    will be written (for whoever runs this to agree to), and what to tell them."""
    copy: Copy
    text: str
    encoding: str
    header: list[str]
    header_line: int
    said: str


def main(argv: list[str] | None = None) -> int:
    options = _options(argv)
    target = Path(options.output).expanduser() if options.output else Path(COPY_NAME)
    try:
        made = made_up_copy(Path(options.file).expanduser().read_bytes(), keep=options.keep,
                            rows_of_a_kind=options.rows)
        if options.list_hidden:
            print("\n".join(sorted(made.copy.hidden_words)) or "No word was hidden.")
            return 0
        if target.exists():
            raise FileExistsError(f"{target} exists, and no file is written over: move it, or name another with -o")
        if not _header_agreed(made):
            print("Nothing was written. A file whose column names this can't find can't be copied: type its "
                  "column names into the issue form by hand instead.")
            return 1
        _write_new(target, made.text.encode(made.encoding))
    except (OSError, ValueError) as problem:
        print(f"made_up_copy: {problem}", file=sys.stderr)
        return 1
    print(f"Made-up copy written: {target}\n{made.said}\nRead it before you share it.")
    return 0


def made_up_copy(data: bytes, *, keep: list[str] | tuple[str, ...] = (),
                 rows_of_a_kind: int = ROWS_OF_A_KIND) -> Made:
    """The copy of the export in `data`. ValueError when the file can't be copied safely."""
    text, encoding = _decoded(data)
    delimiter = _delimiter(text)
    rows = rows_of(text, delimiter)
    header = _header_index(rows)
    copy = Copy(keep=frozenset(word.strip(SPACES).lower() for word in keep))
    table = [row for row in rows[header + 1:] if not row.blank]
    body = _a_few_of_each_kind(table, copy, rows_of_a_kind)
    shown = rows[:header] + body
    _learn_dates(table, shown, copy)
    _note_hidden_words(rows[:header] + table, copy)
    originals = [cell.value for row in shown for cell in row.cells]
    for row in shown:
        for cell in row.cells:
            cell.value = _made_up(cell.value, copy)
    _refuse_a_value_left_in(originals, shown)
    return Made(copy, _text_of(rows[:header + 1] + body, delimiter), encoding,
                [cell.value for cell in rows[header].cells], _line_of(rows, header), _said(rows, header, copy))


def rows_of(text: str, delimiter: str) -> list[Row]:
    """The file's lines as cells, keeping what a CSV reader throws away:
    which cells were quoted and how each line ended."""
    mark = re.escape(delimiter)
    one = re.compile(rf'("(?:[^"]|"")*"|[^{mark}\r\n]*)({mark}|\r\n|\n|\r|$)')
    rows, cells, at = [], [], 0
    while at < len(text):
        raw, end = one.match(text, at).groups()
        cells.append(_cell(raw))
        at += len(raw) + len(end)
        if end != delimiter:
            rows.append(Row(cells, end))
            cells = []
    if cells:
        rows.append(Row(cells + [Cell("")]))
    return rows


def kind_of(value: str, copy: Copy) -> str:
    """What a cell holds, which decides how it is replaced. Anything not
    recognised is text, and text is always replaced."""
    stripped = value.strip(SPACES)
    if not stripped:
        return BLANK
    if _is_known(stripped, copy.keep) or not re.search(LETTER_OR_DIGIT, stripped):
        return KEPT  # an exchange's words, or ASCII punctuation alone ("-"), which has nothing to tell
    if _date(stripped):
        return DATE
    number = NUMBER.fullmatch(stripped)
    if number and _is_known(number["unit"], frozenset(), or_empty=True):
        return ZERO if _is_zero(number["body"]) else AMOUNT
    if not re.search(LETTER, stripped) and _is_zero(stripped):
        return ZERO  # "(0.00%)", "$0.00 / $0.00": zeros and punctuation, with nothing to replace
    return TEXT


def _options(argv: list[str] | None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="A made-up copy of an exchange's CSV export, safe to share.")
    parser.add_argument("file", help="the export, as the exchange wrote it")
    parser.add_argument("-o", "--output", help=f"the copy to write (default: {COPY_NAME}, in this folder)")
    parser.add_argument("--rows", type=int, default=ROWS_OF_A_KIND,
                        help=f"rows written of each kind (default {ROWS_OF_A_KIND}, at most {MOST_ROWS_OF_A_KIND})")
    parser.add_argument("--keep", action="append", default=[], metavar="WORDS",
                        help="a cell's words to keep as they are: the exchange's own, never yours (repeatable)")
    parser.add_argument("--list-hidden", action="store_true",
                        help="print the words that would be hidden, on this computer, and write nothing")
    options = parser.parse_args(argv)
    if not 1 <= options.rows <= MOST_ROWS_OF_A_KIND:
        parser.error(f"--rows takes 1 to {MOST_ROWS_OF_A_KIND}")
    return options


def _header_agreed(made: Made) -> bool:
    """Whether whoever runs this says the header is column names. It is the
    one line of the file written as it is, so a person looks at it first;
    no answer (nobody at the keyboard) is a no."""
    print(f"Line {made.header_line} of your file will be written as it is, as its column names:\n")
    print("    " + " | ".join(made.header) + "\n")
    try:
        answer = input("Are these column names, with nothing about you among them? [y/N] ")
    except (EOFError, KeyboardInterrupt):
        print()  # the question's line is left open
        return False
    return answer.strip().lower() in ("y", "yes")


def _write_new(target: Path, data: bytes) -> None:
    """The copy, never over a file that is there: mode "x" refuses one."""
    with open(target, "xb") as out:
        out.write(data)


def _decoded(data: bytes) -> tuple[str, str]:
    """The file's text and the encoding to write the copy in. An export
    that isn't UTF-8 is read as Latin-1, which reads and writes any byte."""
    try:
        if data.startswith(b"\xef\xbb\xbf"):
            return data.decode("utf-8-sig"), "utf-8-sig"
        if data.startswith((b"\xff\xfe", b"\xfe\xff")):
            return data.decode("utf-16"), "utf-16"
    except UnicodeDecodeError:
        raise ValueError("the file starts as UTF-8 or UTF-16 but doesn't go on so: export it as CSV again") from None
    if b"\x00" in data:
        raise ValueError("the file isn't a CSV this can read (it may be UTF-16 without its mark, or a spreadsheet): "
                         "export it as CSV again")
    try:
        return data.decode("utf-8"), "utf-8"
    except UnicodeDecodeError:
        return data.decode("latin-1"), "latin-1"


def _delimiter(text: str) -> str:
    """The delimiter the most lines agree on: the mark found the same
    number of times on the most of the first lines. A count of marks alone
    would take the commas of a note for the delimiter of a file of tabs."""
    lines = [line for line in text.splitlines() if line.strip()][:50]

    def agreement(mark: str) -> tuple[int, int]:
        counts = Counter(line.count(mark) for line in lines if mark in line)
        times, lines_agreeing = max(counts.items(), key=lambda pair: pair[1], default=(0, 0))
        return lines_agreeing, times
    return max(DELIMITERS, key=agreement)


def _cell(raw: str) -> Cell:
    if len(raw) >= 2 and raw.startswith('"') and raw.endswith('"'):
        return Cell(raw[1:-1].replace('""', '"'), quoted=True)
    return Cell(raw)


def _header_index(rows: list[Row]) -> int:
    """Where the header is, or ValueError. The header is written as it is,
    so it is never taken on its looks alone: the transactions are the rows
    at the end of the file that each hold a date in the same column, and
    the header is the line above them, no wider than they are, reading as
    column names and not as a row. A line higher up shaped like the table
    (a name, an account number) is never the header, whatever it holds."""
    if all(row.blank for row in rows):
        raise ValueError("the file is empty")
    filled = [index for index, row in enumerate(rows) if not row.blank]
    first = _first_transaction(rows, filled)
    above = [index for index in filled if index < first]
    if not above:
        raise ValueError("the file has no line of column names above its rows")
    index = above[-1]
    table = [rows[place] for place in filled if place >= first]
    _refuse_a_header_that_tells(rows[index], table, _line_of(rows, index))
    _refuse_two_lines_of_names(rows[index], rows[index - 1] if index and not rows[index - 1].blank else None)
    _refuse_another_table_above([rows[place] for place in above[:-1]])
    return index


def _first_transaction(rows: list[Row], filled: list[int]) -> int:
    """The first of the rows at the file's end that each hold a date in one same column."""
    dated = set(range(len(rows[filled[-1]].cells)))
    first = None
    for index in reversed(filled):
        still = dated & {place for place, cell in enumerate(rows[index].cells) if kind_of(cell.value, Copy()) == DATE}
        if not still:
            break
        first, dated = index, still
    if first is None:
        raise ValueError("no rows with a date were found at the end of the file, so its column names can't be told "
                         "from its rows. A file with no transactions, or with dates written a way this doesn't know, "
                         "can't be copied: type its column names into the issue form by hand instead")
    return first


def _line_of(rows: list[Row], index: int) -> int:
    """The file's line the row starts on, as an editor counts (a quoted cell may span lines)."""
    return 1 + sum(cell.value.count("\n") + cell.value.count("\r") - cell.value.count("\r\n")
                   for row in rows[:index] for cell in row.cells) + index


def _refuse_a_header_that_tells(header: Row, table: list[Row], line: int) -> None:
    """ValueError unless the line reads as column names and not as a row
    whose date is missing or a title: as wide as the rows, a name over
    every column that holds values, no name twice, none that is a value
    of its own column, each with a letter, and no "@" or digit."""
    cells = [cell.value.strip(SPACES) for cell in header.cells]
    if len(cells) > len(table[0].cells) or any(cell.value for row in table for cell in row.cells[len(cells):]):
        raise ValueError(f"line {line}, above the file's rows, doesn't have their columns, so it isn't taken "
                         "for the column names")
    held = [{row.cells[place].value.strip(SPACES) for row in table if place < len(row.cells)} - {""}
            for place in range(len(cells))]
    faults = {
        "a column of values has no name": any(values and not name for name, values in zip(cells, held)),
        "a name is a value of its own column": any(name in values for name, values in zip(cells, held)),
        "a name holds an @, a digit, or no letter": any(not NAME.fullmatch(name) for name in cells if name),
        "a name comes twice": len({name for name in cells if name}) < len([name for name in cells if name]),
    }
    for fault, found in faults.items():
        if found:
            raise ValueError(f"line {line}, above the file's rows, doesn't read as their column names ({fault}), "
                             f"so it isn't taken for them. {BY_HAND}")


def _refuse_two_lines_of_names(header: Row, above: Row | None) -> None:
    """The line right above the header, with a name wherever the header
    has one, is the likelier header: the line taken for it would be a row
    without a date."""
    if not above or len(above.cells) < len(header.cells):
        return
    if all(over.value.strip(SPACES) for over, name in zip(above.cells, header.cells) if name.value.strip(SPACES)):
        raise ValueError("two lines above the file's rows could be their column names, so neither is taken "
                         f"for them. {BY_HAND}")


def _refuse_another_table_above(above: list[Row]) -> None:
    """The lines above the header are all written, so they must be a few
    lines about the file, never the rows of an earlier table."""
    dates = any(kind_of(cell.value, Copy()) == DATE for row in above for cell in row.cells)
    if dates or len(above) > MOST_LINES_ABOVE:
        raise ValueError("the file holds dated lines, or many lines, above its last table: this copies a file "
                         "of one table only")


def _a_few_of_each_kind(rows: list[Row], copy: Copy, rows_of_a_kind: int) -> list[Row]:
    """The first rows of each kind, in the file's order. Two rows are of a
    kind when the same cells are blank, zero, signed alike and hold the
    same kept words: one of each shows the layout, and the count of
    transactions stays out of the copy."""
    seen: Counter = Counter()
    few = []
    for row in rows:
        kind = tuple(_signature(cell.value, copy) for cell in row.cells)
        seen[kind] += 1
        if seen[kind] <= rows_of_a_kind:
            few.append(row)
    return few


def _signature(value: str, copy: Copy) -> str:
    kind = kind_of(value, copy)
    if kind == KEPT:
        return value.strip(SPACES).lower()
    if kind == AMOUNT:
        return "-" if re.search(r"[-(]", NUMBER.fullmatch(value.strip(SPACES))["lead"]) else "+"
    return kind


def _learn_dates(table: list[Row], shown: list[Row], copy: Copy) -> None:
    """What the dates need the whole file for: whether the day comes
    first (a first number above 12 anywhere says so), whether a day, a
    month or an hour is written without its leading zero, and the order in
    time of the dates that are shown."""
    found = [_date(cell.value.strip(SPACES)) for row in table for cell in row.cells]
    dates = [(way, date) for way, date in filter(None, found)]
    copy.day_first = any(way == YEAR_LAST and int(date["a"]) > 12 for way, date in dates)
    for way, date in dates:
        copy.unpadded.update(f"{way} {part}" for part in ("a", "b", "h")
                             if part in date.re.groupindex and date[part] and len(date[part]) == 1)
    moments = {_moment(way, date, copy.day_first)
               for way, date in filter(None, (_date(cell.value.strip(SPACES)) for row in shown for cell in row.cells))}
    if len(moments) > 144 * (LAST_YEAR - FIRST_YEAR + 1):
        raise ValueError("too many rows to give each a made-up date: ask for fewer with --rows")
    copy.ranks = {moment: rank for rank, moment in enumerate(sorted(moments))}


def _note_hidden_words(rows: list[Row], copy: Copy) -> None:
    """The words hidden anywhere in the file, shown or not: a kind of row
    the import doesn't know may first come after the rows that are shown."""
    for row in rows:
        for cell in row.cells:
            word = cell.value.strip(SPACES)
            if kind_of(word, copy) == TEXT and not re.search(r"\d", word):
                copy.hidden_words.add(word)


def _date(value: str) -> tuple[str, re.Match] | None:
    """How the cell writes a date, and its parts; None when it isn't one."""
    for way, pattern in DATES.items():
        date = pattern.fullmatch(value)
        if date and ("mon" not in pattern.groupindex or _month_named(date["mon"])):
            return way, date
    return None


def _month_named(name: str) -> int:
    """The month's number, 0 when the word isn't a month or its first three letters."""
    lower = name.lower()
    for number, month in enumerate(MONTHS, start=1):
        if lower in (month, month[:3]):
            return number
    return 0


def _moment(way: str, date: re.Match, day_first: bool) -> tuple:
    """A date's place in time, for sorting: zones aside, which the made-up dates don't need."""
    parts = date.groupdict()
    year = int(parts["y"]) + (2000 if len(parts["y"]) == 2 else 0)
    if parts.get("mon"):
        month, day = _month_named(parts["mon"]), int(parts["b"])
    elif way == YEAR_LAST and day_first:
        month, day = int(parts["b"]), int(parts["a"])
    else:
        month, day = int(parts["a"]), int(parts["b"])
    hour = int(parts["h"] or 0) % 12 + 12 * ("p" in (parts["ap"] or "").lower()) if parts["ap"] else int(parts["h"] or 0)
    return (year, month, day, hour, int(parts["mi"] or 0), int(parts["sec"] or 0), parts["frac"] or "")


def _made_up(value: str, copy: Copy) -> str:
    """The cell's replacement, the spaces around it kept."""
    kind = kind_of(value, copy)
    if kind in (BLANK, KEPT, ZERO):
        return value
    stripped = value.strip(SPACES)
    if stripped not in copy.replaced:
        makers = {DATE: _made_up_date, AMOUNT: _made_up_number, TEXT: _made_up_text}
        copy.replaced[stripped] = _another(makers[kind], stripped, copy)
    return value.replace(stripped, copy.replaced[stripped], 1)


def _another(maker, value: str, copy: Copy) -> str:
    """The maker's replacement, drawn again while chance gives back the
    value itself (one digit in ten is its own replacement) or something of
    another kind (letters that happen to spell an exchange's word would
    read as one the file holds). A value no draw changes stops the copy."""
    kind = kind_of(value, copy)
    for _ in range(TRIES):
        made = maker(value, copy)
        if made != value and kind_of(made, copy) == kind:
            return made
    raise ValueError("a value of the file could not be replaced, so nothing was written; report this (never "
                     "with the file)")


def _made_up_date(value: str, copy: Copy) -> str:
    """A date written as the cell writes one. Each date shown gets a day of
    its own, in the order of the real ones, from 1 January 2001; day and
    month never pass 12, so the copy reads as a date whichever comes first.
    The hour stays clear of the small hours a clock change skips."""
    way, date = _date(value)
    rank = copy.ranks[_moment(way, date, copy.day_first)]
    year, month, day = FIRST_YEAR + rank // 144, 1 + (rank // 12) % 12, 1 + rank % 12
    parts = date.groupdict()
    new = {"y": str(year) if len(parts["y"]) == 4 else f"{year % 100:02d}"}
    first, second = (day, month) if way == YEAR_LAST and copy.day_first else (month, day)
    if parts.get("mon"):
        new["mon"] = _cased_like(parts["mon"], MONTHS[month - 1])
        new["b"] = _padded(day, f"{way} b", copy)
    else:
        new["a"], new["b"] = _padded(first, f"{way} a", copy), _padded(second, f"{way} b", copy)
    if parts["h"]:
        new["h"] = _padded(RNG.randint(3, 11) if parts["ap"] else RNG.randint(3, 22), f"{way} h", copy)
        new["mi"] = f"{RNG.randrange(60):02d}"
    if parts["sec"]:
        new["sec"] = f"{RNG.randrange(60):02d}"
    if parts["frac"]:
        new["frac"] = _digits(len(parts["frac"]))
    return _with_parts(date, new)


def _padded(number: int, part: str, copy: Copy) -> str:
    return str(number) if part in copy.unpadded else f"{number:02d}"


def _cased_like(written: str, month: str) -> str:
    name = month[:3] if len(written) == 3 else month
    if written.isupper():
        return name.upper()
    return name if written.islower() else name.capitalize()


def _with_parts(found: re.Match, new: dict[str, str]) -> str:
    """The matched text with each named part in `new` replaced."""
    text, shift = found.group(0), -found.start()
    for name in sorted(new, key=found.start, reverse=True):
        text = text[:found.start(name) + shift] + new[name] + text[found.end(name) + shift:]
    return text


def _made_up_number(value: str, copy: Copy) -> str:
    number = NUMBER.fullmatch(value)
    return number["lead"] + _made_up_digits(number["body"]) + number["unit"] + number["tail"]


def _is_zero(body: str) -> bool:
    """Whether every digit is 0, in any script's digits: only then is a number kept as it is."""
    return all(char == "0" for char in body if char.isdigit())


def _made_up_digits(body: str) -> str:
    """Other digits, written the same way but for the size: the count of
    decimals and the separators' style stay, the size doesn't. Before the
    decimals come one to three digits whatever was there, and one group of
    thousands when the number was written with any. A zero stays zero (a
    fee of 0.00 is layout), and a whole part of 0 stays 0, as a bitcoin
    amount is written."""
    if _is_zero(body):
        return body
    groups = re.split(r"([.,])", body)
    if len(groups) == 1:
        return _digits(len(body)) if len(body) >= ID_DIGITS else _digits(RNG.randint(1, 3), leading=True)
    whole, last = groups[0], groups[-1]
    if not _is_zero(whole):
        whole = _digits(RNG.randint(1, 3), leading=True)
    thousands = groups[1] + _digits(3) if len(groups) > 3 else ""
    # Not zero by chance: a zero is layout, and this cell wasn't one
    return whole + thousands + groups[-2] + _digits(len(last), leading=_is_zero(whole))


def _digits(count: int, *, leading: bool = False) -> str:
    """`count` digits; `leading` for a number's first digits, which don't start with 0."""
    digits = "".join(RNG.choice("0123456789") for _ in range(count))
    return RNG.choice("123456789") + digits[1:] if leading and digits else digits


def _made_up_text(value: str, copy: Copy) -> str:
    """Each letter another letter and each digit another digit, so an
    id's or an address's shape shows and nothing else. Digits written
    with a point or a comma are an amount inside a sentence, and lose
    their size as a number in a cell does."""
    def letter(found: re.Match) -> str:
        char = found.group(0)
        return RNG.choice("ABCDEFGHIJKLMNOPQRSTUVWXYZ" if char.isupper() else "abcdefghijklmnopqrstuvwxyz")

    def digits(found: re.Match) -> str:
        run = found.group(0)
        return _digits(len(run)) if run.isdigit() else _made_up_digits(run)
    return re.sub(LETTER, letter, DIGITS_IN_TEXT.sub(digits, value))


def _is_known(value: str, keep: frozenset[str], *, or_empty: bool = False) -> bool:
    """Whether the cell is only an exchange's own words: no digit, a few
    words at most, and every one known; or kept by name."""
    stripped = value.strip(SPACES)
    if stripped.lower() in keep:
        return True
    words = re.findall(LETTER + "+", stripped)
    if not words:
        return or_empty and not stripped
    return (stripped.isascii() and len(words) <= MOST_WORDS_KEPT and not re.search(r"\d", stripped)
            and all(word.lower() in WORDS for word in words))


def _text_of(rows: list[Row], delimiter: str) -> str:
    return "".join(delimiter.join(cell.written() for cell in row.cells) + row.end for row in rows)


def _refuse_a_value_left_in(originals: list[str], made: list[Row]) -> None:
    """The last check: a value that was to be replaced and is still in the
    copy means a fault here, and no copy is better than one that tells."""
    written = [cell.value for row in made for cell in row.cells]
    replaced = [(original.strip(SPACES), now) for original, now in zip(originals, written) if now != original]
    everything = "\x00".join(now for _value, now in replaced)
    for value, _now in replaced:
        if _telling(value) and value in everything:
            raise ValueError("a value of the file is still in the copy, so nothing was written; run it again, and "
                             "report this if it happens twice (never with the file)")


def _telling(value: str) -> bool:
    """Whether a replaced value is long enough to look for: a short number
    ("2.5") can turn up among the made-up ones by chance, six digits of
    one, or six letters and digits of anything else, can't."""
    counted = r"\d" if NUMBER.fullmatch(value) else LETTER_OR_DIGIT
    return len(re.findall(counted, value)) >= LONG_ENOUGH_TO_CHECK


def _said(rows: list[Row], header: int, copy: Copy) -> str:
    """What whoever ran it is told: layout only, never a value of the file."""
    lines = [f"  columns: {len(rows[header].cells)}", "  rows written: a few of each kind"]
    if any(part.startswith(YEAR_LAST) for part in copy.unpadded) or copy.day_first:
        lines.append("  dates: " + ("the day comes first (a first number above 12 was seen)" if copy.day_first
                                    else "no first number above 12 was seen, so the month is taken to come first"))
    if copy.hidden_words:
        lines.append("  words were hidden. If one is the exchange's name for a kind of row, see them with "
                     "--list-hidden and keep it with --keep")
    return "\n".join(lines)


if __name__ == "__main__":
    sys.exit(main())
