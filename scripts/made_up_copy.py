#!/usr/bin/env python3
"""
A made-up copy of an exchange's CSV export: the same layout, with every
value that is about you replaced.

    python3 scripts/made_up_copy.py ~/Downloads/export.csv
    python3 scripts/made_up_copy.py export.csv -o copy.csv --rows 2
    python3 scripts/made_up_copy.py export.csv --list-hidden
    python3 scripts/made_up_copy.py export.csv --keep "Bitcoin Payment"

BitcoinTX's ready-made imports for Coinbase, Kraken, Strike, Swan and Cash
App were built from each exchange's published format and are marked "not
yet checked" until one has met a real export. A real export never leaves
its owner's computer (docs/AGENT-TESTS.md, "MAP"), so this writes a copy
that can: run it where the file is, read the copy, and share the copy
(the "Exchange export sample" issue form). It reads one file and writes
one file, and asks nothing of the network.

What the copy keeps, because the import depends on it: the lines above
the header and the header itself, the delimiter, quotes, line endings and
encoding, which cells are blank, a number's sign, currency sign, unit and
count of decimals, a date's format and time zone and the rows' order in
time, a zero, and the words this script knows to be an exchange's own
(Buy, Sell, completed, BTC, USD…).

What it replaces, cell by cell:
- a number: other digits. Its size is not kept: "1,234,567.89" and "12.50"
  both become a few digits before the decimals;
- a date and time: a made-up one written the same way, with day and month
  both 12 or less, so it reads as a date whichever comes first;
- anything else (an id, an address, a name, a note, a word the script
  doesn't know): each letter another letter, each digit another digit,
  the same value always the same way within the file.

A word it doesn't know may be a kind of row the import should learn, so
the count is printed; --list-hidden shows them on this computer, and
--keep keeps one that is the exchange's word and not about you.

At most --rows rows (3) of each kind are written, so the copy doesn't say
how many transactions the file holds. Since its numbers are made up, a
row's total no longer equals its parts: the copy shows the layout, never
figures. The script refuses a file whose header it can't find, never
writes over a file, and checks before writing that no replaced value is
still in the copy. Read the copy yourself before sharing it.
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
ROWS_OF_A_KIND = 3
# A replaced value with this many digits or letters is looked for in the copy before it is written
LONG_ENOUGH_TO_CHECK = 6
# The made-up dates start here: before bitcoin, so none can be a date of a real export
FIRST_YEAR = 2001
# Digits in a row with no separator, this many or more, are an id, never an amount
ID_DIGITS = 7
# Draws of a replacement before giving up on a value chance keeps handing back
TRIES = 50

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
_ZONE = r"(?:\s*(?:Z|[A-Z]{2,5}|(?:UTC|GMT)?[+-]\d{1,2}(?::?\d\d)?))?"
_YEAR = r"(?P<y>(?:19|20)\d\d)"
# How a date is written: the year first, the year last (day and month in either order), or the month by name
YEAR_FIRST, YEAR_LAST, MONTH_NAMED, DAY_THEN_MONTH_NAMED = "year first", "year last", "month named", "day, month named"
DATES = {
    YEAR_FIRST: re.compile(_YEAR + r"(?P<s>[-/.])(?P<a>\d{1,2})(?P=s)(?P<b>\d{1,2})" + _TIME + _ZONE),
    YEAR_LAST: re.compile(r"(?P<a>\d{1,2})(?P<s>[-/.])(?P<b>\d{1,2})(?P=s)(?P<y>(?:(?:19|20)\d\d|\d\d))" + _TIME + _ZONE),
    MONTH_NAMED: re.compile(r"(?P<mon>[A-Za-z]{3,9})\.?\s+(?P<b>\d{1,2}),?\s+" + _YEAR + _TIME + _ZONE),
    DAY_THEN_MONTH_NAMED: re.compile(r"(?P<b>\d{1,2})[\s-](?P<mon>[A-Za-z]{3,9})\.?,?[\s-]" + _YEAR + _TIME + _ZONE),
}
NUMBER = re.compile(r"(?P<lead>[-+(]?\s*[$€£]?\s*[-+]?)(?P<body>\d[\d.,]*|[.,]\d+)(?P<unit>\s*[A-Za-z]{0,5})(?P<tail>\)?%?)")
DIGITS_IN_TEXT = re.compile(r"\d[\d.,]*\d|\d")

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
        return all(not cell.value for cell in self.cells)


@dataclass
class Copy:
    """What is known of the file while its copy is made."""
    keep: frozenset[str] = frozenset()
    day_first: bool = False
    unpadded: set[str] = field(default_factory=set)
    ranks: dict[tuple, int] = field(default_factory=dict)
    replaced: dict[str, str] = field(default_factory=dict)
    hidden_words: set[str] = field(default_factory=set)


def main(argv: list[str] | None = None) -> int:
    options = _options(argv)
    source = Path(options.file).expanduser()
    target = Path(options.output).expanduser() if options.output else Path(f"{source.stem}-made-up.csv")
    try:
        copy, text, encoding, said = made_up_copy(
            source.read_bytes(), keep=options.keep, rows_of_a_kind=options.rows, header_line=options.header_line)
        if options.list_hidden:
            print("\n".join(sorted(copy.hidden_words)) or "No word was hidden.")
            return 0
        _write_new(target, text.encode(encoding))
    except (OSError, ValueError) as problem:
        print(f"made_up_copy: {problem}", file=sys.stderr)
        return 1
    print(f"Made-up copy written: {target}\n{said}\nRead it before you share it.")
    return 0


def made_up_copy(data: bytes, *, keep: list[str] | tuple[str, ...] = (), rows_of_a_kind: int = ROWS_OF_A_KIND,
                 header_line: int | None = None) -> tuple[Copy, str, str, str]:
    """The copy's state, its text, the file's encoding and what to tell
    whoever ran it. ValueError when the file can't be copied safely."""
    text, encoding = _decoded(data)
    delimiter = _delimiter(text)
    rows = rows_of(text, delimiter)
    header = _header_index(rows, header_line)
    copy = Copy(keep=frozenset(word.strip().lower() for word in keep))
    body = _a_few_of_each_kind(rows[header + 1:], copy, rows_of_a_kind)
    shown = rows[:header] + body
    _learn_dates(rows[header + 1:], shown, copy)
    originals = [cell.value for row in shown for cell in row.cells]
    for row in shown:
        for cell in row.cells:
            cell.value = _made_up(cell.value, copy)
    made = _text_of(rows[:header + 1] + body, delimiter)
    _refuse_a_value_left_in(originals, rows[:header] + body)
    return copy, made, encoding, _said(rows, header, body, copy)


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
    stripped = value.strip()
    if not stripped:
        return BLANK
    if _is_known(stripped, copy.keep):
        return KEPT
    if _date(stripped):
        return DATE
    number = NUMBER.fullmatch(stripped)
    if number and _is_known(number["unit"], frozenset(), or_empty=True):
        return AMOUNT if re.search(r"[1-9]", number["body"]) else ZERO
    return TEXT


def _options(argv: list[str] | None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="A made-up copy of an exchange's CSV export, safe to share.")
    parser.add_argument("file", help="the export, as the exchange wrote it")
    parser.add_argument("-o", "--output", help="the copy to write (default: <file>-made-up.csv, in this folder)")
    parser.add_argument("--rows", type=int, default=ROWS_OF_A_KIND, help="rows written of each kind (default 3)")
    parser.add_argument("--keep", action="append", default=[], metavar="WORDS",
                        help="a cell's words to keep as they are: the exchange's own, never yours (repeatable)")
    parser.add_argument("--list-hidden", action="store_true",
                        help="print the words that would be hidden, on this computer, and write nothing")
    parser.add_argument("--header-line", type=int, metavar="N", help="the header's line, when it isn't found")
    options = parser.parse_args(argv)
    if options.rows < 1:
        parser.error("--rows takes 1 or more")
    return options


def _write_new(target: Path, data: bytes) -> None:
    """The copy, never over a file that is there: mode "x" refuses one."""
    with open(target, "xb") as out:
        out.write(data)


def _decoded(data: bytes) -> tuple[str, str]:
    """The file's text and the encoding to write the copy in. An export
    that isn't UTF-8 is read as Windows' Western European, which can't fail."""
    if data.startswith(b"\xef\xbb\xbf"):
        return data.decode("utf-8-sig"), "utf-8-sig"
    if data.startswith((b"\xff\xfe", b"\xfe\xff")):
        return data.decode("utf-16"), "utf-16"
    try:
        return data.decode("utf-8"), "utf-8"
    except UnicodeDecodeError:
        return data.decode("cp1252", errors="replace"), "cp1252"


def _delimiter(text: str) -> str:
    """The delimiter most of the first lines agree on."""
    lines = [line for line in text.splitlines() if line.strip()][:30]
    counts = {mark: sum(line.count(mark) for line in lines) for mark in DELIMITERS}
    return max(DELIMITERS, key=lambda mark: counts[mark])


def _cell(raw: str) -> Cell:
    if len(raw) >= 2 and raw.startswith('"') and raw.endswith('"'):
        return Cell(raw[1:-1].replace('""', '"'), quoted=True)
    return Cell(raw)


def _header_index(rows: list[Row], header_line: int | None) -> int:
    """Where the header is: the first line as wide as most of the file's.
    The header is the one line written as it is, so a line holding a date
    or a number is refused: it would be a row of someone's data."""
    if not any(not row.blank for row in rows):
        raise ValueError("the file is empty")
    if header_line is not None:
        if not 1 <= header_line <= len(rows):
            raise ValueError(f"the file has no line {header_line}")
        index = header_line - 1
    else:
        width = Counter(len(row.cells) for row in rows if not row.blank).most_common(1)[0][0]
        index = next(i for i, row in enumerate(rows) if len(row.cells) == width and not row.blank)
    looks_like_data = [cell.value for cell in rows[index].cells if kind_of(cell.value, Copy()) in (DATE, AMOUNT, ZERO)]
    if looks_like_data:
        raise ValueError(f"line {index + 1} doesn't look like a header (it holds a date or a number); "
                         "give the header's line with --header-line")
    return index


def _a_few_of_each_kind(rows: list[Row], copy: Copy, rows_of_a_kind: int) -> list[Row]:
    """The first rows of each kind, in the file's order. Two rows are of a
    kind when the same cells are blank, zero, signed alike and hold the
    same kept words: one of each shows the layout, and the count of
    transactions stays out of the copy."""
    seen: Counter = Counter()
    few = []
    for row in rows:
        if row.blank:
            continue
        kind = tuple(_signature(cell.value, copy) for cell in row.cells)
        seen[kind] += 1
        if seen[kind] <= rows_of_a_kind:
            few.append(row)
    return few


def _signature(value: str, copy: Copy) -> str:
    kind = kind_of(value, copy)
    if kind == KEPT:
        return value.strip().lower()
    if kind == AMOUNT:
        return "-" if re.match(r"\s*[-(]", value) or "-" in NUMBER.fullmatch(value.strip())["lead"] else "+"
    return kind


def _learn_dates(every_row: list[Row], shown: list[Row], copy: Copy) -> None:
    """What the dates need the whole file for: whether the day comes
    first (a first number above 12 anywhere says so), whether a day, a
    month or an hour is written without its leading zero, and the order in
    time of the dates that are shown."""
    found = [_date(cell.value.strip()) for row in every_row for cell in row.cells]
    dates = [(way, date) for way, date in filter(None, found)]
    copy.day_first = any(way == YEAR_LAST and int(date["a"]) > 12 for way, date in dates)
    for way, date in dates:
        copy.unpadded.update(f"{way} {part}" for part in ("a", "b", "h")
                             if part in date.re.groupindex and date[part] and len(date[part]) == 1)
    moments = {_moment(way, date, copy.day_first)
               for way, date in filter(None, (_date(cell.value.strip()) for row in shown for cell in row.cells))}
    copy.ranks = {moment: rank for rank, moment in enumerate(sorted(moments))}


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
    stripped = value.strip()
    if stripped not in copy.replaced:
        if kind == TEXT and not re.search(r"\d", stripped):
            copy.hidden_words.add(stripped)
        makers = {DATE: _made_up_date, AMOUNT: _made_up_number, TEXT: _made_up_text}
        copy.replaced[stripped] = _another(makers[kind], stripped, copy)
    return value.replace(stripped, copy.replaced[stripped], 1)


def _another(maker, value: str, copy: Copy) -> str:
    """The maker's replacement, drawn again while chance gives the value
    itself back (one digit in ten is its own replacement). A value still
    itself after that is one the maker can't change, and stops the copy."""
    for _ in range(TRIES):
        made = maker(value, copy)
        if made != value:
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


def _made_up_digits(body: str) -> str:
    """Other digits, written the same way but for the size: the count of
    decimals and the separators' style stay, the groups of thousands
    don't. A zero stays zero (a fee of 0.00 is layout), and a whole part
    of 0 stays 0, as a bitcoin amount is written."""
    if not re.search(r"[1-9]", body):
        return body
    groups = re.split(r"([.,])", body)
    if len(groups) == 1:
        return _digits(len(body)) if len(body) >= ID_DIGITS else _digits(min(len(body), 3), leading=True)
    whole, last = groups[0], groups[-1]
    if whole.strip("0"):
        whole = _digits(min(len(whole), 3), leading=True)
    thousands = groups[1] + _digits(len(groups[2])) if len(groups) > 3 else ""
    # Not zero by chance: a zero is layout, and this cell wasn't one
    decimals = _digits(len(last), leading=not whole.strip("0"))
    return whole + thousands + groups[-2] + decimals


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
        return RNG.choice("abcdefghijklmnopqrstuvwxyz" if char.islower() else "ABCDEFGHIJKLMNOPQRSTUVWXYZ")

    def digits(found: re.Match) -> str:
        run = found.group(0)
        return _digits(len(run)) if run.isdigit() else _made_up_digits(run)
    return re.sub(r"[^\W\d_]", letter, DIGITS_IN_TEXT.sub(digits, value))


def _is_known(value: str, keep: frozenset[str], *, or_empty: bool = False) -> bool:
    """Whether the cell is only an exchange's own words: no digit, and every word known or kept by name."""
    stripped = value.strip()
    if stripped.lower() in keep:
        return True
    words = re.findall(r"[^\W\d_]+", stripped)
    if not words:
        return or_empty and not stripped
    return not re.search(r"\d", stripped) and all(word.lower() in WORDS for word in words)


def _text_of(rows: list[Row], delimiter: str) -> str:
    return "".join(delimiter.join(cell.written() for cell in row.cells) + row.end for row in rows)


def _refuse_a_value_left_in(originals: list[str], made: list[Row]) -> None:
    """The last check: a value that was to be replaced and is still in the
    copy means a fault here, and no copy is better than one that tells."""
    written = [cell.value for row in made for cell in row.cells]
    for original, now in zip(originals, written):
        value = original.strip()
        if now != original and _telling(value) and any(value in cell for cell in written):
            raise ValueError("a value of the file is still in the copy, so nothing was written; run it again, and "
                             "report this if it happens twice (never with the file)")


def _telling(value: str) -> bool:
    """Whether a replaced value is long enough to look for: a short number
    ("2.5") can turn up among the made-up ones by chance, six digits of
    one, or six letters and digits of anything else, can't."""
    counted = r"\d" if NUMBER.fullmatch(value) else r"[^\W_]"
    return len(re.findall(counted, value)) >= LONG_ENOUGH_TO_CHECK


def _said(rows: list[Row], header: int, body: list[Row], copy: Copy) -> str:
    """What whoever ran it is told: layout only, never a value of the file."""
    lines = [f"  header: line {header + 1}, {len(rows[header].cells)} columns",
             f"  rows written: {len(body)} (a few of each kind)"]
    if any(part.startswith(YEAR_LAST) for part in copy.unpadded) or copy.day_first:
        lines.append("  dates: " + ("the day comes first (a first number above 12 was seen)" if copy.day_first
                                    else "no first number above 12 was seen, so the month is taken to come first"))
    if copy.hidden_words:
        lines.append(f"  words hidden: {len(copy.hidden_words)}. If one is the exchange's name for a kind of row, "
                     "see it with --list-hidden and keep it with --keep")
    return "\n".join(lines)


if __name__ == "__main__":
    sys.exit(main())
