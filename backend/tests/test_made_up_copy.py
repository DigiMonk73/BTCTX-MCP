"""
The made-up copy of an exchange's export (scripts/made_up_copy.py): what a
user may share in place of their real file. It must keep the file's layout
(header, lines above it, delimiter, quotes, line endings, blanks, signs,
decimals, date formats, the exchange's own words) and nothing about its
owner: no amount, date, id, address, name or count of rows.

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
from made_up_copy import AMOUNT, BLANK, DATE, KEPT, TEXT, ZERO, Copy, kind_of, rows_of  # noqa: E402

from backend.services import exchange_mappings  # noqa: E402

SAMPLES = sorted((ROOT / "testdata" / "exchange_files").glob("*.csv"))

PRIVATE = (
    "Order ID,Date,Type,Asset,Amount,Total,Fee,Balance,Address,Note,Email\n"
    "ord-48151623,03/25/2024 9:05:07 PM,Buy,BTC,0.12345678,\"$1,234,567.89\",$0.00,2.5 BTC,"
    "bc1qzebediahquuxaddressexample0042,Paid Zebediah Quux 7731.25 for rent,zebediah@quux.example\n"
    "ord-48151624,03/04/2024 11:15:00 AM,Sell,BTC,-0.5,\"$31,000.10\",-$1.50,2.0 BTC,,,zebediah@quux.example\n"
)
SECRETS = ("48151623", "48151624", "03/25/2024", "03/04/2024", "9:05:07", "0.12345678", "1,234,567.89", "31,000.10",
           "zebediah", "Zebediah", "Quux", "quux.example", "7731.25", "bc1qzebediah", "2.5 BTC", "1.50")


def copy_of(text: str, **options) -> tuple[Copy, str, str]:
    copy, made, _encoding, said = made_up_copy.made_up_copy(text.encode(), **options)
    return copy, made, said


def test_nothing_private_is_left_in_the_copy_or_in_what_is_said():
    _copy, made, said = copy_of(PRIVATE)
    for secret in SECRETS:
        assert secret not in made, secret
        assert secret not in said, secret


def test_the_layout_is_kept():
    _copy, made, _said = copy_of(PRIVATE)
    lines = made.split("\n")
    assert lines[0] == PRIVATE.split("\n")[0]
    first = rows_of(made, ",")[1].cells
    assert [cell.value for cell in first][2:4] == ["Buy", "BTC"]
    assert re.fullmatch(r"[a-z]{3}-\d{8}", first[0].value)
    assert re.fullmatch(r"\d\d/\d\d/20\d\d \d{1,2}:\d\d:\d\d [AP]M", first[1].value)
    assert re.fullmatch(r"0\.\d{8}", first[4].value)
    assert first[5].quoted and re.fullmatch(r"\$\d,\d{3}\.\d\d", first[5].value)
    assert first[6].value == "$0.00"
    assert re.fullmatch(r"\d\.\d BTC", first[7].value)
    assert re.fullmatch(r"[a-z]+@[a-z]+\.[a-z]+", first[10].value)
    second = rows_of(made, ",")[2].cells
    assert second[4].value.startswith("-0.") and second[6].value.startswith("-$")
    assert [cell.value for cell in second][8:10] == ["", ""]
    assert second[10].value == first[10].value, "the same value is replaced the same way"


def test_a_number_does_not_keep_its_size():
    _copy, made, _said = copy_of(PRIVATE)
    assert not re.search(r"\d,\d{3},\d{3}", made)
    assert not re.search(r"\b\d{4,}\.\d\d\b", made)


@pytest.mark.parametrize("sample", SAMPLES, ids=lambda path: path.stem)
def test_each_sample_file_keeps_its_shape(sample):
    data = sample.read_bytes()
    text = data.decode("utf-8-sig")
    copy, made, encoding, _said = made_up_copy.made_up_copy(data, rows_of_a_kind=10_000)
    delimiter = made_up_copy._delimiter(text)
    before = [row for row in rows_of(text, delimiter)]
    after = rows_of(made, delimiter)
    header = made_up_copy._header_index(before, None)
    kept = before[:header + 1] + [row for row in before[header + 1:] if not row.blank]
    assert len(after) == len(kept)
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
    assert (encoding == "utf-8-sig") == data.startswith(b"\xef\xbb\xbf")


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
    _copy, made, said = copy_of(text)
    assert made.count("Buy") == 3 and made.count("Sell") == 1
    assert "28" not in said and "29" not in said
    _copy, made, _said = copy_of(text, rows_of_a_kind=1)
    assert made.count("Buy") == 1


def test_dates_keep_their_order_and_read_either_way():
    text = "When,Type,BTC\n25/03/2024 14:00,Buy,1\n02/01/2023 09:30,Buy,1\n01/02/2025 10:00,Buy,1\n"
    copy, made, said = copy_of(text)
    assert copy.day_first and "day comes first" in said
    dates = [row.cells[0].value for row in rows_of(made, ",")[1:]]
    days = [tuple(int(part) for part in reversed(re.split(r"[/ ]", date)[:3])) for date in dates]
    assert days[1] < days[0] < days[2], "the earliest row is still the earliest"
    assert all(day <= 12 and month <= 12 for _year, month, day in days)


def test_a_date_written_without_leading_zeros_stays_so():
    text = "When,Type,BTC\n3/4/2024 9:05:07 AM,Buy,1\n"
    _copy, made, _said = copy_of(text)
    assert re.fullmatch(r"\d/\d/20\d\d \d{1,2}:\d\d:\d\d AM", rows_of(made, ",")[1].cells[0].value)


def test_a_month_by_name_and_a_zone_are_kept_as_written():
    text = "When,Type,BTC\nJan 05 2025 14:00:00,Buy,1\n2025-07-04 12:00:00 PDT,Sell,-1\n2025-03-20 10:00:00+00,Buy,1\n"
    _copy, made, _said = copy_of(text)
    cells = [row.cells[0].value for row in rows_of(made, ",")[1:]]
    assert re.fullmatch(r"[A-Z][a-z]{2} \d\d 20\d\d \d\d:\d\d:\d\d", cells[0])
    assert re.fullmatch(r"20\d\d-\d\d-\d\d \d\d:\d\d:\d\d PDT", cells[1])
    assert re.fullmatch(r"20\d\d-\d\d-\d\d \d\d:\d\d:\d\d\+00", cells[2])


def test_the_lines_above_the_header_are_replaced_too():
    text = "Transactions\nUser,Zebediah Quux,5550142\nID,Timestamp,Type,BTC\nab1,2024-01-02 03:04:05 UTC,Buy,0.5\n"
    _copy, made, _said = copy_of(text)
    lines = made.split("\n")
    assert lines[0] == "Transactions" and lines[2] == "ID,Timestamp,Type,BTC"
    assert lines[1].startswith("User,") and "Zebediah" not in made and "5550142" not in made


def test_a_file_without_a_header_is_refused():
    with pytest.raises(ValueError, match="doesn't look like a header"):
        copy_of("2024-01-02 03:04:05,Buy,0.5\n2024-01-03 03:04:05,Sell,-0.5\n")
    _copy, made, _said = copy_of("my export\nWhen,Type,BTC\n2024-01-02 03:04:05,Buy,0.5\n", header_line=2)
    assert made.split("\n")[1] == "When,Type,BTC"


def test_an_empty_file_is_refused():
    with pytest.raises(ValueError, match="empty"):
        copy_of("\n\n")


def test_semicolons_a_byte_order_mark_and_windows_line_endings_are_kept():
    data = "\ufeffDatum;Typ;BTC;EUR\r\n02.01.2024 10:00;Buy;0,5;-1.234,56\r\n".encode("utf-8")
    _copy, made, encoding, _said = made_up_copy.made_up_copy(data)
    assert encoding == "utf-8-sig"
    assert made.startswith("Datum;Typ;BTC;EUR\r\n") and made.endswith("\r\n")
    assert re.fullmatch(r"\d\d\.\d\d\.20\d\d \d\d:\d\d;Buy;0,\d;-\d\.\d{3},\d\d", made.split("\r\n")[1])


def test_an_unknown_word_is_hidden_until_it_is_kept_by_name():
    text = "When,Type,BTC\n2024-01-02 03:04:05,Bitcoin Payment,0.5\n"
    copy, made, said = copy_of(text.replace("Bitcoin Payment", "Quuxish Thing"))
    assert "Quuxish" not in made and "Quuxish" not in said and copy.hidden_words == {"Quuxish Thing"}
    assert "words hidden: 1" in said
    _copy, made, _said = copy_of(text.replace("Bitcoin Payment", "Quuxish Thing"), keep=["quuxish thing"])
    assert "Quuxish Thing" in made


def test_a_cell_is_text_unless_it_is_recognised():
    assert kind_of("deadbeef00112233", Copy()) == TEXT
    assert kind_of("Deposit from Zebediah", Copy()) == TEXT
    assert kind_of("12 monkeys", Copy()) == TEXT
    assert kind_of("0.00", Copy()) == ZERO
    assert kind_of("  ", Copy()) == BLANK
    assert kind_of("spot / main", Copy()) == KEPT


def test_the_command_writes_a_new_file_and_never_over_one(tmp_path, monkeypatch, capsys):
    monkeypatch.chdir(tmp_path)
    export = tmp_path / "export.csv"
    export.write_text(PRIVATE)
    assert made_up_copy.main([str(export)]) == 0
    written = tmp_path / "export-made-up.csv"
    first = written.read_text()
    assert "Zebediah" not in first and "Zebediah" not in capsys.readouterr().out
    assert made_up_copy.main([str(export)]) == 1
    assert written.read_text() == first
    assert "exists" in capsys.readouterr().err
    assert export.read_text() == PRIVATE


def test_listing_the_hidden_words_writes_nothing(tmp_path, monkeypatch, capsys):
    monkeypatch.chdir(tmp_path)
    export = tmp_path / "export.csv"
    export.write_text("When,Type,BTC\n2024-01-02 03:04:05,Quuxish Thing,0.5\n")
    assert made_up_copy.main([str(export), "--list-hidden"]) == 0
    assert capsys.readouterr().out.strip() == "Quuxish Thing"
    assert list(tmp_path.iterdir()) == [export]


def test_a_value_left_in_the_copy_stops_it(monkeypatch):
    """The last check, tried by breaking the replacing: nothing is returned to write."""
    monkeypatch.setattr(made_up_copy, "_made_up_text", lambda value, copy: value + "!")
    with pytest.raises(ValueError, match="still in the copy"):
        copy_of("When,Type,Id\n2024-01-02 03:04:05,Buy,zebediah-quux-0042\n")


def test_a_made_up_date_is_never_a_date_of_a_real_export():
    """From 2001: before bitcoin, so the copy's dates can't be the file's."""
    text = "When,Type,BTC\n" + "".join(f"2020-01-{day:02d},Buy,{day}.5\n" for day in range(1, 13))
    _copy, made, _said = copy_of(text, rows_of_a_kind=100)
    assert "2020" not in made and made.count("2001-") == 12
