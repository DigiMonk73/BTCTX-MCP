"""
The made-up copy of an exchange's export (scripts/made_up_copy.py): what a
user may share in place of their real file. It must keep the file's layout
(header, lines above it, delimiter, quotes, line endings, blanks, signs,
decimals, date formats, the exchange's own words) and nothing about its
owner: no amount, date, id, address, name, count of rows or file name.

The one line it writes as it is in the file is the header, so most of
these are about never taking another line for it.

Every file here is made up; the "private" values are invented to be easy
to look for in the copy.
"""

import re
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "scripts"))
import made_up_copy  # noqa: E402
from made_up_copy import AMOUNT, BLANK, DATE, KEPT, TEXT, ZERO, Copy, Made, kind_of, rows_of  # noqa: E402

from backend.services import exchange_mappings  # noqa: E402

SAMPLES = sorted((ROOT / "testdata" / "exchange_files").glob("*.csv"))

PRIVATE = (
    "Order ID,Date,Type,Asset,Amount,Total,Fee,Balance,Address,Note,Email\n"
    "ord-48151623,03/25/2024 9:05:07 PM,Buy,BTC,0.12345678,\"$1,234,567.89\",$0.00,2.5 BTC,"
    "bc1qzebediahquuxaddressexample0042,Paid Zebediah Quux 7731.25 for rent,zebediah@quux.example\n"
    "ord-48151624,03/04/2024 11:15:00 AM,Sell,BTC,-0.5,\"$31,000.10\",-$1.50,2.0 BTC,,,zebediah@quux.example\n"
)
# Long enough that chance can't write one into the copy: a short one ("2.5") would fail now and then
SECRETS = ("48151623", "48151624", "03/25/2024", "03/04/2024", "0.12345678", "1,234,567.89", "31,000.10",
           "zebediah", "Zebediah", "quux.example", "7731.25", "bc1qzebediah")
ROW = "2024-01-02 03:04:05,Buy,0.5\n"


def copy_of(text: str, **options) -> Made:
    return made_up_copy.made_up_copy(text.encode(), **options)


def answer(monkeypatch, said: str | None) -> None:
    """What the person types when asked whether the header is column names; None for nobody there."""
    def typed(_question: str) -> str:
        if said is None:
            raise EOFError
        return said
    monkeypatch.setattr("builtins.input", typed)


def test_nothing_private_is_left_in_the_copy_or_in_what_is_said():
    made = copy_of(PRIVATE)
    for secret in SECRETS:
        assert secret not in made.text, secret
        assert secret not in made.said, secret


def test_the_layout_is_kept():
    made = copy_of(PRIVATE)
    assert made.text.split("\n")[0] == PRIVATE.split("\n")[0]
    first = rows_of(made.text, ",")[1].cells
    assert [cell.value for cell in first][2:4] == ["Buy", "BTC"]
    assert re.fullmatch(r"[a-z]{3}-\d{8}", first[0].value)
    assert re.fullmatch(r"\d\d/\d\d/20\d\d \d{1,2}:\d\d:\d\d [AP]M", first[1].value)
    assert re.fullmatch(r"0\.\d{8}", first[4].value)
    assert first[5].quoted and re.fullmatch(r"\$\d{1,3},\d{3}\.\d\d", first[5].value)
    assert first[6].value == "$0.00"
    assert re.fullmatch(r"\d{1,3}\.\d BTC", first[7].value)
    assert re.fullmatch(r"[a-z]+@[a-z]+\.[a-z]+", first[10].value)
    second = rows_of(made.text, ",")[2].cells
    assert second[4].value.startswith("-0.") and second[6].value.startswith("-$")
    assert [cell.value for cell in second][8:10] == ["", ""]
    assert second[10].value == first[10].value, "the same value is replaced the same way"


def test_a_number_does_not_keep_its_size():
    """Five dollars and a million read alike but for the thousands
    separator, and a whole number short of an id's length loses its length."""
    text = ("When,Type,USD,Count,Id\n"
            "2024-01-02,Buy,\"1,234,567.89\",123456789,777788889999\n"
            "2024-01-03,Buy,5.00,7,777788889990\n")
    for _ in range(50):
        big, small = (row.cells for row in rows_of(copy_of(text).text, ",")[1:])
        assert re.fullmatch(r"[1-9]\d{0,2},\d{3}\.\d\d", big[2].value)
        assert re.fullmatch(r"[1-9]\d{0,2}\.\d\d", small[2].value)
        assert re.fullmatch(r"[1-9]\d{0,2}", big[3].value) and re.fullmatch(r"[1-9]\d{0,2}", small[3].value)
        assert re.fullmatch(r"\d{12}", big[4].value), "an id keeps its length: that is layout"


def test_a_number_that_was_not_zero_is_never_made_zero():
    text = "When,Type,BTC,USD\n2024-01-02,Buy,0.1,.5\n"
    for _ in range(200):
        cells = rows_of(copy_of(text).text, ",")[1].cells
        assert kind_of(cells[2].value, Copy()) == AMOUNT and kind_of(cells[3].value, Copy()) == AMOUNT


@pytest.mark.parametrize("sample", SAMPLES, ids=lambda path: path.stem)
def test_each_sample_file_keeps_its_shape(sample):
    data = sample.read_bytes()
    text = data.decode("utf-8-sig")
    made = made_up_copy.made_up_copy(data, rows_of_a_kind=10_000)
    delimiter = made_up_copy._delimiter(text)
    before = rows_of(text, delimiter)
    after = rows_of(made.text, delimiter)
    header = made_up_copy._header_index(before)
    kept = before[:header + 1] + [row for row in before[header + 1:] if not row.blank]
    assert len(after) == len(kept)
    assert made.header == [cell.value for cell in before[header].cells]
    assert [cell.written() for cell in after[header].cells] == [cell.written() for cell in before[header].cells]
    for was, now in zip(kept, after):
        assert now.end == was.end
        assert [cell.quoted for cell in now.cells] == [cell.quoted for cell in was.cells]
    for was, now in zip(kept[header + 1:], after[header + 1:]):
        for old, new in zip(was.cells, now.cells):
            kind = kind_of(old.value, Copy())
            assert kind_of(new.value, Copy()) == kind, (old.value, new.value)
            if kind in (BLANK, KEPT, ZERO):
                assert new.value == old.value
            if kind == DATE:
                assert re.sub(r"\d", "0", new.value) == re.sub(r"\d", "0", old.value) or "mon" in str(
                    made_up_copy._date(old.value.strip())[1].re.groupindex)
            if kind == AMOUNT:
                assert _decimals(new.value) == _decimals(old.value)
                assert new.value.lstrip()[:1] == old.value.lstrip()[:1] or old.value.lstrip()[:1].isdigit()
    assert (made.encoding == "utf-8-sig") == data.startswith(b"\xef\xbb\xbf")


def _decimals(value: str) -> int | None:
    found = re.search(r"[.,](\d+)\D*$", value)
    return len(found.group(1)) if found else None


def test_the_words_the_ready_made_mappings_read_are_kept():
    """A kind of row the import reads must show in the copy as the exchange wrote it."""
    read = set()
    for mapping in vars(exchange_mappings).values():
        if isinstance(mapping, exchange_mappings.Mapping):
            for words in (mapping.kinds, mapping.done, mapping.not_done, mapping.btc_assets, mapping.signs):
                read.update(words)
    assert read
    unknown = sorted(word for word in read if kind_of(word, Copy()) != KEPT)
    assert not unknown, f"add to made_up_copy.WORDS: {unknown}"


def test_a_few_rows_of_each_kind_and_never_the_count():
    rows = "".join(f"2024-01-{day:02d} 10:00:00,Buy,0.001{day:02d},-{day}.00\n" for day in range(1, 29))
    text = "Date,Type,BTC,USD\n" + rows + "2024-02-01 10:00:00,Sell,-0.5,100.00\n"
    made = copy_of(text)
    assert made.text.count("Buy") == 3 and made.text.count("Sell") == 1
    assert not re.search(r"2[89]|30", made.said), "neither the rows nor the lines of the file are counted"
    assert copy_of(text, rows_of_a_kind=1).text.count("Buy") == 1


def test_dates_keep_their_order_and_read_either_way():
    text = "When,Type,BTC\n25/03/2024 14:00,Buy,1\n02/01/2023 09:30,Buy,1\n01/02/2025 10:00,Buy,1\n"
    made = copy_of(text)
    assert made.copy.day_first and "day comes first" in made.said
    dates = [row.cells[0].value for row in rows_of(made.text, ",")[1:]]
    days = [tuple(int(part) for part in reversed(re.split(r"[/ ]", date)[:3])) for date in dates]
    assert days[1] < days[0] < days[2], "the earliest row is still the earliest"
    assert all(day <= 12 and month <= 12 for _year, month, day in days)


def test_a_date_written_without_leading_zeros_stays_so():
    made = copy_of("When,Type,BTC\n3/4/2024 9:05:07 AM,Buy,1\n")
    assert re.fullmatch(r"\d/\d/20\d\d \d{1,2}:\d\d:\d\d AM", rows_of(made.text, ",")[1].cells[0].value)


def test_a_month_by_name_and_a_zone_are_kept_as_written():
    text = "When,Type,BTC\nJan 05 2025 14:00:00,Buy,1\n2025-07-04 12:00:00 PDT,Sell,-1\n2025-03-20 10:00:00+00,Buy,1\n"
    cells = [row.cells[0].value for row in rows_of(copy_of(text).text, ",")[1:]]
    assert re.fullmatch(r"[A-Z][a-z]{2} \d\d 20\d\d \d\d:\d\d:\d\d", cells[0])
    assert re.fullmatch(r"20\d\d-\d\d-\d\d \d\d:\d\d:\d\d PDT", cells[1])
    assert re.fullmatch(r"20\d\d-\d\d-\d\d \d\d:\d\d:\d\d\+00", cells[2])


def test_a_made_up_date_is_never_a_date_of_a_real_export():
    """From 2001 to 2008: before bitcoin, so the copy's dates can't be the file's."""
    text = "When,Type,BTC\n" + "".join(f"2020-01-{day:02d},Buy,{day}.5\n" for day in range(1, 13))
    made = copy_of(text, rows_of_a_kind=100)
    assert "2020" not in made.text and made.text.count("2001-") == 12


def test_more_dates_than_the_made_up_years_hold_are_refused():
    rows = "".join(f"2024-{month:02d}-{day:02d} {hour:02d}:00,Buy,1\n"
                   for month in range(1, 13) for day in range(1, 29) for hour in range(4))
    with pytest.raises(ValueError, match="too many rows"):
        copy_of("When,Type,BTC\n" + rows, rows_of_a_kind=10_000)


def test_the_lines_above_the_header_are_replaced_too():
    text = "Transactions\nUser,Zebediah Quux,5550142\nID,Timestamp,Type,BTC\nab1,2024-01-02 03:04:05 UTC,Buy,0.5\n"
    made = copy_of(text)
    lines = made.text.split("\n")
    assert lines[0] == "Transactions" and lines[2] == "ID,Timestamp,Type,BTC"
    assert lines[1].startswith("User,") and "Zebediah" not in made.text and "5550142" not in made.text
    assert made.header_line == 3 and made.header == ["ID", "Timestamp", "Type", "BTC"]


def test_a_line_above_the_header_shaped_like_the_table_is_not_taken_for_it():
    """An account line as wide as the table, with words in every cell: the
    header is still the line right above the dated rows."""
    text = "Zebediah Quux,Statement,Checking\n\nWhen,Type,BTC\n" + ROW
    made = copy_of(text)
    assert "Zebediah" not in made.text and made.header == ["When", "Type", "BTC"]


def test_a_file_whose_first_line_is_a_transaction_is_refused():
    with pytest.raises(ValueError, match="no line of column names"):
        copy_of(ROW + "2024-01-03 03:04:05,Sell,-0.5\n")


@pytest.mark.parametrize("text", [
    "When,Type,BTC\n",
    "Zebediah Quux,5550142,Checking\n",
    "Zebediah Quux,Statement,Checking\nWhen,Type,BTC\n",
    "When,Type,BTC\n" + ROW + "Total,Zebediah Quux,1\n",
], ids=["only a header", "one line", "two lines and no rows", "a line after the rows"])
def test_a_file_with_no_dated_rows_at_its_end_is_refused(text):
    """Without rows to find the header from, any line could be it: nothing is written as it is."""
    with pytest.raises(ValueError, match="no rows with a date"):
        copy_of(text)


def test_rows_wider_than_the_header_are_refused():
    """A file read with the wrong columns: the line above the rows is not their header."""
    with pytest.raises(ValueError, match="doesn't have their columns"):
        copy_of("When,Type,BTC\n2024-01-02,Buy,0.5,Zebediah Quux\n2024-01-03,Sell,-0.5\n")


@pytest.mark.parametrize("above", [
    "ord-48151623,,Buy,Zebediah Quux,0.5",
    "pending,soon,Buy,zebediah@quux.example,0.5",
    "Pending,Soon,Transfer,Zebediah Quux,-",
    "Pending,Soon,Sell,Zebediah Quux,None",
    "Pending,Soon,Gift,Zebediah Quux,5 ETH",
    "Pending,Jan 2,Gift,Zebediah Quux,None",
    "Zebediah Quux,Statement,Checking,,",
    "Quux,When,Quux,Zebediah,None",
    "x,Pending,Send,Zebediah Quux,—",
], ids=["no date", "an @", "punctuation alone", "a value of its column", "a digit", "a date this doesn't know",
        "a title with blanks over values", "a name twice", "a dash outside ASCII"])
def test_a_line_that_reads_as_a_row_is_not_taken_for_the_header(above):
    """A transaction whose date is blank or unreadable, or a title, sits
    right above the dated rows, where the header would: it is refused,
    never written as it is."""
    with pytest.raises(ValueError, match="isn't taken for"):
        copy_of(f"{above}\nord-48151624,2024-01-02 03:04:05,Sell,x,0.5\nord-48151625,2024-01-03 03:04:05,Buy,y,0.1\n")


def test_a_row_without_a_date_in_the_middle_of_the_table_is_not_taken_for_the_header():
    """The rows above it would all be written, and it would be written as it is."""
    rows = "2024-01-02 03:04:05,Buy,x,0.5\n2024-01-03 03:04:05,Sell,y,-0.5\n"
    with pytest.raises(ValueError, match="isn't taken for|above its last table"):
        copy_of("Date,Type,Description,Amount\n" + rows + "Pending,Transfer,Zebediah Quux,-\n" + rows)


def test_a_row_of_words_right_under_the_real_header_is_not_taken_for_it():
    """Nothing in "Pending, Soon, Transfer" says row; the full line of names right above it does."""
    with pytest.raises(ValueError, match="two lines above"):
        copy_of("Ref,When,Type,Who,Amt\nPending,Soon,Transfer,Zebediah Quux,Unknown\n"
                "ord-48151624,2024-01-02 03:04:05,Sell,x,0.5\n")


def test_a_real_header_with_a_column_unnamed_still_stops_the_row_under_it():
    """A trailing delimiter leaves the real header one blank cell: it is the likelier header all the same."""
    with pytest.raises(ValueError, match="two lines above.*by hand"):
        copy_of("Date,Type,Note,\nPending,Transfer,Zebediah Quux,\n2024-01-02 03:04:05,Buy,x,\n")


def test_a_file_of_two_tables_is_refused():
    """Everything above the header is written: an earlier table's rows would all be, however many."""
    first = "Buys\nDate,Type,Amt\n" + "2024-01-02,Buy,6.00\n" * 5
    with pytest.raises(ValueError, match="one table only"):
        copy_of(first + "\nSells\nDate,Kind,Amt,Who\n2024-01-02,Sell,5.00,Zebediah\n")
    with pytest.raises(ValueError, match="one table only"):
        copy_of("".join(f"line {chr(97 + n)}\n" for n in range(14)) + "When,Type,BTC\n" + ROW)


def test_a_last_line_of_spaces_is_no_row():
    assert copy_of("When,Type,BTC\n" + ROW + "   \n").header == ["When", "Type", "BTC"]


def test_an_empty_file_is_refused():
    with pytest.raises(ValueError, match="empty"):
        copy_of("\n\n")


def test_a_file_of_tabs_with_commas_in_its_notes_is_read_by_its_tabs():
    """Counting marks would take the commas: the first row would then be the "header"."""
    text = ("Date\tType\tNote\n"
            "2024-01-02 10:00\tBuy\tpaid Zebediah, Quuxley, Bartholomew, and Wilhelmina, a, b, c, d, e\n"
            "2024-01-03 10:00\tSell\t\n")
    made = copy_of(text)
    assert made.text.startswith("Date\tType\tNote\n") and made.header == ["Date", "Type", "Note"]
    for name in ("Zebediah", "Quuxley", "Bartholomew", "Wilhelmina", "2024"):
        assert name not in made.text


def test_semicolons_a_byte_order_mark_and_windows_line_endings_are_kept():
    data = "\ufeffDatum;Typ;BTC;EUR;Notiz\r\n02.01.2024 10:00;Buy;0,5;-1.234,56;a, b, c, d, e, f\r\n".encode()
    made = made_up_copy.made_up_copy(data)
    assert made.encoding == "utf-8-sig"
    assert made.text.startswith("Datum;Typ;BTC;EUR;Notiz\r\n") and made.text.endswith("\r\n")
    assert re.fullmatch(r"\d\d\.\d\d\.20\d\d \d\d:\d\d;Buy;0,\d;-\d{1,3}\.\d{3},\d\d;[a-z, ]+",
                        made.text.split("\r\n")[1])


@pytest.mark.parametrize(("encoding", "name"), [
    ("cp932", "田中あきこ"), ("cp1251", "Чечёткин Чук"), ("cp1252", "Šárka Žák “Œuvre” Ÿ"),
    ("utf-8", "ज़ेबेदिया की दुकान"), ("utf-8", "สมชาย ใจดี น้ำ"), ("utf-8", "🎂 for Mum ❤️ 生日"), ("utf-8", "あきこ"),
])
def test_no_character_outside_ascii_is_left(encoding, name):
    """An accented capital, a vowel sign, a kana or an emoji tells as a
    letter does, whatever encoding the exchange wrote: none is kept."""
    data = f"Date,Type,Name,Amount\n2024-01-02,Buy,{name},0.5\n2024-01-03,Sell,x,0.5\n".encode(encoding)
    made = made_up_copy.made_up_copy(data)
    assert made.text.isascii(), made.text


def test_a_byte_no_encoding_defines_still_makes_a_copy_and_is_not_kept():
    """Windows-1252 leaves 0x81 undefined: the file is read byte by byte, and the byte replaced."""
    made = made_up_copy.made_up_copy(b"When,Type,Note\n2024-01-02,Buy,caf\xe9 \x81 Zebediah\n")
    assert made.text.startswith("When,Type,Note\n") and "Zebediah" not in made.text and made.text.isascii()


def test_a_word_of_an_exchange_beside_a_character_outside_ascii_is_not_kept():
    assert kind_of("Buy", Copy()) == KEPT and kind_of("Buy 🎂", Copy()) == TEXT and kind_of("—", Copy()) == TEXT


def test_a_mark_followed_by_another_encoding_is_refused_in_plain_words():
    with pytest.raises(ValueError, match="export it as CSV again"):
        made_up_copy.made_up_copy(b"\xef\xbb\xbfWhen,Type,Note\n2024-01-02,Buy,caf\xe9\n")


def test_only_a_time_zone_is_kept_after_a_date():
    """Any capitals after a date are not a zone: a surname written there must go."""
    text = "Date,Type,Note,Amount\n2024-01-02,Buy,2024-03-25 SMITH,0.5\n2024-01-03,Buy,25.12.2023 XMAS,1\n"
    made = copy_of(text)
    assert "SMITH" not in made.text and "XMAS" not in made.text
    for zone in ("Z", " UTC", " EST", " PDT", "+00", " +0000 UTC", " GMT+2", "-05:00"):
        cell = rows_of(copy_of(f"When,Type,BTC\n2024-01-02 03:04:05{zone},Buy,0.5\n").text, ",")[1].cells[0].value
        assert kind_of(cell, Copy()) == DATE and cell.endswith(zone), zone


@pytest.mark.parametrize("cell", [
    "2024-01-02-1234-5678", "2024-01-02-1234", "12-34-56-7890", "01.02.2024-99", "2024/01/02+9999",
    "2024-01-02 03:04:05 -0500 +1234", "2024-01-02 03:04:05 +9999", "2024-01-02 03:04:05 EST PDT",
])
def test_digits_after_a_date_are_not_kept_as_an_offset(cell):
    """An id that starts with a date ("2024-01-02-1234") is text, every digit replaced."""
    assert kind_of(cell, Copy()) == TEXT
    for _ in range(20):
        made = rows_of(copy_of(f"When,Type,Ref\n2024-01-02,Buy,{cell}\n").text, ",")[1].cells[2].value
        assert made[-4:] != cell[-4:] or made[:4] != cell[:4]


@pytest.mark.parametrize(("encoding", "cell"), [("cp932", "きあ"), ("utf-8", "　山田　"), ("utf-8", "Buy\xa0"),
                                                ("latin-1", "\x85\xa0")])
def test_a_space_outside_ascii_at_a_cells_end_is_replaced(encoding, cell):
    """Python's strip takes a no-break space for a space; in a file read byte by byte it is half a letter."""
    data = f"When,Type,Note\n2024-01-02,Sell,{cell}\n2024-01-03,Sell,x\n".encode(encoding)
    assert made_up_copy.made_up_copy(data).text.isascii()


@pytest.mark.parametrize("cell", ["(0.00%)", "$0.00 / $0.00", "0.00*", "#0.00", "<0.00", "0.00 (0.00%)"])
def test_zeros_among_punctuation_are_a_zero_and_stop_nothing(cell):
    assert kind_of(cell, Copy()) == ZERO
    assert cell in copy_of(f"When,Type,Change\n2024-01-02,Buy,{cell}\n").text


def test_utf16_without_its_mark_is_refused():
    with pytest.raises(ValueError, match="isn't a CSV this can read"):
        made_up_copy.made_up_copy(("When,Type,BTC\n" + ROW).encode("utf-16-le"))


def test_an_unknown_word_is_hidden_until_it_is_kept_by_name():
    text = "When,Type,BTC\n2024-01-02 03:04:05,Quuxish Thing,0.5\n"
    made = copy_of(text)
    assert "Quuxish" not in made.text and "Quuxish" not in made.said
    assert made.copy.hidden_words == {"Quuxish Thing"} and "words were hidden" in made.said
    assert "Quuxish Thing" in copy_of(text, keep=["quuxish thing"]).text


def test_the_hidden_words_of_rows_that_are_not_written_are_listed_too():
    """A kind of row the import should learn may first come after the few rows shown."""
    words = ["Alphaish Thing", "Betaish Thing", "Gammaish Thing", "Deltaish Thing", "Epsilonish Thing"]
    text = "When,Type,BTC\n" + "".join(f"2024-01-0{day} 03:04:05,{word},0.5\n" for day, word in enumerate(words, 1))
    made = copy_of(text)
    assert len(rows_of(made.text, ",")) == 4, "three rows of the kind are written"
    assert made.copy.hidden_words == set(words)
    assert "words were hidden" in made.said and "5" not in made.said, "a note in every row would count the rows"


def test_a_cell_is_text_unless_it_is_recognised():
    assert kind_of("deadbeef00112233", Copy()) == TEXT
    assert kind_of("Deposit from Zebediah", Copy()) == TEXT
    assert kind_of("12 monkeys", Copy()) == TEXT
    assert kind_of("0.00", Copy()) == ZERO
    assert kind_of("  ", Copy()) == BLANK
    assert kind_of("spot / main", Copy()) == KEPT


def test_a_sentence_of_an_exchanges_words_is_still_replaced():
    """Up to four known words are a kind of row; more is somebody's note."""
    assert kind_of("Instant bank transfer deposit", Copy()) == KEPT
    note = "gift for bank transfer payment fee"
    assert kind_of(note, Copy()) == TEXT
    assert note not in copy_of(f"When,Type,Note\n2024-01-02,Buy,{note}\n").text


def test_a_cell_of_punctuation_alone_is_kept_and_stops_nothing():
    """ "-" for "none" has nothing to replace, and that must not read as a value no draw could change."""
    made = copy_of("When,Type,BTC,Fee\n2024-01-02,Buy,0.5,-\n2024-01-03,Sell,-0.5,--\n")
    assert [row.cells[3].value for row in rows_of(made.text, ",")[1:]] == ["-", "--"]


def test_digits_of_another_script_are_replaced():
    for value in ("１２３４５６７", "٤٥٦٧٨٩", "ref １２３４５６７"):
        made = copy_of(f"When,Type,Note\n2024-01-02,Buy,{value}\n")
        assert not set(value) - set("ref ") & set(made.text), value


def test_a_replacement_is_drawn_again_when_chance_spells_the_value_or_an_exchanges_word():
    """Letters scrambled into "ONE" would read as a word the file holds, and one digit in ten is itself."""
    draws = iter(["QXJ", "ONE", "one", "ZKV"])
    assert made_up_copy._another(lambda value, copy: next(draws), "QXJ", Copy()) == "ZKV"
    with pytest.raises(ValueError, match="could not be replaced"):
        made_up_copy._another(lambda value, copy: value, "QXJ", Copy())


def test_a_kept_cell_that_holds_a_replaced_value_stops_nothing():
    """The last check looks among the replaced cells: what was kept by name was the user's to keep."""
    text = "When,Type,BTC\n2024-01-02,Lightning Network Payment,0.5\n2024-01-03,Network Payment,0.5\n"
    assert "Lightning Network Payment" in copy_of(text, keep=["Lightning Network Payment"]).text


def test_a_value_left_in_the_copy_stops_it(monkeypatch):
    """The last check, tried by breaking the replacing: nothing is returned to write."""
    monkeypatch.setattr(made_up_copy, "_made_up_text", lambda value, copy: value + "!")
    with pytest.raises(ValueError, match="still in the copy"):
        copy_of("When,Type,Id\n2024-01-02 03:04:05,Buy,zebediah-quux-0042\n")


def test_the_command_asks_before_it_writes_and_never_writes_over_a_file(tmp_path, monkeypatch, capsys):
    monkeypatch.chdir(tmp_path)
    export = tmp_path / "zebediah-quux-2024.csv"
    export.write_text(PRIVATE)
    answer(monkeypatch, "y")
    assert made_up_copy.main([str(export)]) == 0
    written = tmp_path / "made-up-copy.csv"
    first = written.read_text()
    out = capsys.readouterr().out
    assert "Order ID | Date | Type" in out, "the header is shown to be agreed to"
    assert "ebediah" not in first and "ebediah" not in out, "neither the file's values nor its name"
    assert made_up_copy.main([str(export)]) == 1
    assert written.read_text() == first
    assert "exists" in capsys.readouterr().err
    assert export.read_text() == PRIVATE
    assert sorted(path.name for path in tmp_path.iterdir()) == ["made-up-copy.csv", "zebediah-quux-2024.csv"]


def test_leaving_at_the_question_is_a_no(tmp_path, monkeypatch, capsys):
    monkeypatch.chdir(tmp_path)
    (tmp_path / "export.csv").write_text(PRIVATE)

    def left(_question: str) -> str:
        raise KeyboardInterrupt
    monkeypatch.setattr("builtins.input", left)
    assert made_up_copy.main(["export.csv"]) == 1
    assert "Nothing was written" in capsys.readouterr().out and len(list(tmp_path.iterdir())) == 1


@pytest.mark.parametrize("said", ["n", "", "maybe", None], ids=["no", "enter", "another word", "nobody there"])
def test_nothing_is_written_unless_the_header_is_agreed_to(tmp_path, monkeypatch, capsys, said):
    monkeypatch.chdir(tmp_path)
    export = tmp_path / "export.csv"
    export.write_text(PRIVATE)
    answer(monkeypatch, said)
    assert made_up_copy.main([str(export)]) == 1
    assert "Nothing was written" in capsys.readouterr().out
    assert list(tmp_path.iterdir()) == [export]


def test_a_file_that_is_refused_writes_nothing_and_asks_nothing(tmp_path, monkeypatch, capsys):
    monkeypatch.chdir(tmp_path)
    export = tmp_path / "export.csv"
    export.write_text("Zebediah Quux,5550142,Checking\n")
    monkeypatch.setattr("builtins.input", lambda _question: pytest.fail("asked about a file it refused"))
    assert made_up_copy.main([str(export)]) == 1
    printed = capsys.readouterr()
    assert "no rows with a date" in printed.err and "Zebediah" not in printed.out + printed.err
    assert list(tmp_path.iterdir()) == [export]


def test_a_copy_that_is_there_is_said_before_anything_is_asked(tmp_path, monkeypatch, capsys):
    monkeypatch.chdir(tmp_path)
    (tmp_path / "export.csv").write_text(PRIVATE)
    (tmp_path / "made-up-copy.csv").write_text("an earlier copy")
    monkeypatch.setattr("builtins.input", lambda _question: pytest.fail("asked before saying the file exists"))
    assert made_up_copy.main(["export.csv"]) == 1
    assert "exists" in capsys.readouterr().err
    assert (tmp_path / "made-up-copy.csv").read_text() == "an earlier copy"


def test_listing_the_hidden_words_writes_nothing(tmp_path, monkeypatch, capsys):
    monkeypatch.chdir(tmp_path)
    export = tmp_path / "export.csv"
    export.write_text("When,Type,BTC\n2024-01-02 03:04:05,Quuxish Thing,0.5\n")
    assert made_up_copy.main([str(export), "--list-hidden"]) == 0
    assert capsys.readouterr().out.strip() == "Quuxish Thing"
    assert list(tmp_path.iterdir()) == [export]


@pytest.mark.parametrize("rows", ["0", "21", "10000"])
def test_the_rows_of_a_kind_are_few(rows, capsys):
    with pytest.raises(SystemExit):
        made_up_copy.main(["export.csv", "--rows", rows])
    assert "--rows takes 1 to 20" in capsys.readouterr().err
