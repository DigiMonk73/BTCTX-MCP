"""
BitcoinTX's own CSV import on four kinds of hand-made file it read without
a word (#1015): a column named twice (the last one won, so a second
"amount" replaced the first), a row of only commas (a spreadsheet's blank
line: the whole file was refused with "Date is required."), a time without
a timezone in the hour the clocks change (read as the first of its two
readings, an hour that may be the wrong one), and a date with slashes
whose day and month can be swapped (05/03/2024, read as May 3 with no
note). A column named twice and a clock-change time are refused, a row of
only commas is a blank line, and the dates that read two ways are named in
one warning. BitcoinTX's export has none of them, and the AI's import,
which hands the row check a time already in UTC, reads as it did.
"""

from datetime import date, datetime, timezone
from zoneinfo import ZoneInfo

import pytest
from fastapi.testclient import TestClient

from backend.main import app
from backend.schemas.entry_import import EntryRow
from backend.services.csv_import import parse_csv_file
from backend.services.entry_import import _normalize_date, validate_rows
from backend.tests.conftest import default_login

CHICAGO = ZoneInfo("America/Chicago")
HEADER = "date,type,amount,from_account,to_account,cost_basis_usd"
BUY = "Buy,0.1,Bank,Exchange BTC,5000"


def parse(*lines, tz=timezone.utc):
    return parse_csv_file(("\n".join(lines) + "\n").encode(), tz=tz)


def said(problems):
    return [(p.row_number, p.column, p.message) for p in problems]


def csv_file(*lines):
    return {"file": ("import.csv", ("\n".join(lines) + "\n").encode(), "text/csv")}


# A column named twice

AMOUNT_TWICE = ("The header has the column amount more than once (columns C and G): BitcoinTX can't tell which "
                "one to read. Remove or rename the others.")


def test_a_column_named_twice_refuses_the_file():
    r = parse(HEADER + ",amount", "2024-01-15T10:00:00Z," + BUY + ",0.2")
    assert said(r.errors) == [(0, None, AMOUNT_TWICE)]
    assert r.transactions == [] and not r.can_import


def test_its_name_is_compared_as_a_column_is_read():
    """Any case, spaces around it aside: the import reads " Amount " as amount."""
    r = parse(HEADER + ", Amount ", "2024-01-15T10:00:00Z," + BUY + ",0.2")
    assert said(r.errors) == [(0, None, AMOUNT_TWICE)]


def test_each_column_named_twice_is_said_and_one_named_three_times_once():
    r = parse("date,type,amount,from_account,to_account,date,notes,notes,notes",
              "2024-01-15T10:00:00Z,Deposit,100,External,Bank,2024-01-16T10:00:00Z,a,b,c")
    assert [e.message for e in r.errors] == [
        "The header has the column date more than once (columns A and F): BitcoinTX can't tell which one to "
        "read. Remove or rename the others.",
        "The header has the column notes more than once (columns G, H and I): BitcoinTX can't tell which one to "
        "read. Remove or rename the others.",
    ]


def test_a_column_bitcointx_doesnt_read_may_be_named_twice():
    """Nothing is read from it, and a spreadsheet's empty columns at the end have no name at all."""
    r = parse(HEADER + ",my note,my note,,", "2024-01-15T10:00:00Z," + BUY + ",a,b,,")
    assert r.errors == [] and len(r.transactions) == 1


def test_the_import_refuses_a_column_named_twice_and_saves_nothing(auth_client):
    auth_client.delete("/api/transactions/delete_all?confirm=DELETE")
    file = csv_file(HEADER + ",amount", "2024-01-15T10:00:00Z," + BUY + ",0.2")
    preview = auth_client.post("/api/import/preview", files=file)
    assert preview.status_code == 200, preview.text
    assert [e["message"] for e in preview.json()["errors"]] == [AMOUNT_TWICE]
    r = auth_client.post("/api/import/execute", files=file)
    assert r.status_code == 400, r.text
    assert AMOUNT_TWICE in r.json()["detail"]
    assert auth_client.get("/api/transactions").json() == []


# A row of only commas

@pytest.mark.parametrize("blank", [",,,,,", " , ,,,,", ",,", ",,,,,,,,"],
                         ids=["commas", "spaces-between", "fewer-cells", "more-cells-than-the-header"])
def test_a_row_of_only_commas_is_a_blank_line(blank):
    r = parse(HEADER, "2024-01-15T10:00:00Z," + BUY, blank, "2024-01-16T10:00:00Z," + BUY)
    assert r.errors == [] and r.warnings == []
    assert [p.row_number for p in r.previews] == [2, 4]  # a spreadsheet's rows, the blank one counted
    assert r.rows_in_file == 2


def test_a_row_with_anything_in_it_is_still_checked():
    r = parse(HEADER, ",,,,,5000")
    assert said(r.errors) == [(2, "date", "Date is required.")]


def test_a_file_of_blank_rows_has_no_transactions():
    r = parse(HEADER, ",,,,,", ",,,,,")
    assert said(r.errors) == [(0, None, "No valid transactions found in file.")]


def test_the_preview_and_the_import_take_a_file_with_a_blank_row(auth_client):
    auth_client.delete("/api/transactions/delete_all?confirm=DELETE")
    file = csv_file(HEADER, "2024-01-15T10:00:00Z," + BUY, ",,,,,", "2024-01-16T10:00:00Z," + BUY)
    preview = auth_client.post("/api/import/preview", files=file).json()
    assert (preview["errors"], preview["can_import"], preview["valid_rows"]) == ([], True, 2)
    r = auth_client.post("/api/import/execute", files=file)
    assert r.status_code == 200, r.text
    assert len(auth_client.get("/api/transactions").json()) == 2


# A time in the hour the clocks change

def clock_change(text, first, second):
    return (f"Date '{text}' is when the clocks change in America/Chicago, so its time is unclear: write it with "
            f"its offset ({first} or {second}).")


@pytest.mark.parametrize("text, first, second", [
    # 10 March 2024, 02:00 to 03:00: a time the clocks skip
    ("2024-03-10 02:30:00", "2024-03-10T02:30:00-06:00", "2024-03-10T02:30:00-05:00"),
    ("2024-03-10T02:30:00", "2024-03-10T02:30:00-06:00", "2024-03-10T02:30:00-05:00"),
    # 3 November 2024, 01:00 to 02:00: a time that happens twice
    ("2024-11-03 01:30:00", "2024-11-03T01:30:00-05:00", "2024-11-03T01:30:00-06:00"),
    ("11/03/2024 01:30:00", "2024-11-03T01:30:00-05:00", "2024-11-03T01:30:00-06:00"),
], ids=["skipped", "skipped-iso", "repeated", "repeated-us"])
def test_a_clock_change_time_is_refused_with_its_two_readings(text, first, second):
    r = parse(HEADER, f"{text}," + BUY, tz=CHICAGO)
    assert said(r.errors) == [(2, "date", clock_change(text, first, second))]
    assert r.transactions == []


def test_the_import_refuses_a_clock_change_time_and_saves_nothing(fresh_app):
    client = TestClient(app)
    assert client.post("/api/login", json=default_login()).status_code == 200
    assert client.put("/api/settings/tax-timezone", json={"timezone": "America/Chicago", "chosen": True}) \
        .status_code == 200
    text = "2024-11-03 01:30:00"
    refused = clock_change(text, "2024-11-03T01:30:00-05:00", "2024-11-03T01:30:00-06:00")
    file = csv_file(HEADER, "2024-11-02 10:00:00," + BUY, f"{text}," + BUY)
    preview = client.post("/api/import/preview", files=file).json()
    assert [(e["row_number"], e["message"]) for e in preview["errors"]] == [(3, refused)]
    assert preview["can_import"] is False
    r = client.post("/api/import/execute", files=file)
    assert r.status_code == 400, r.text
    assert refused in r.json()["detail"]
    assert client.get("/api/transactions").json() == []


def test_a_date_alone_on_a_day_its_zone_left_out_is_refused_too():
    """Samoa went from 29 to 31 December 2011: a date alone is its noon, and that day has none."""
    r = parse(HEADER, "2011-12-30," + BUY, "2011-12-29," + BUY, tz=ZoneInfo("Pacific/Apia"))
    assert said(r.errors) == [(2, "date", (
        "Date '2011-12-30' is when the clocks change in Pacific/Apia, so its time is unclear: write it with its "
        "offset (2011-12-30T12:00:00-10:00 or 2011-12-30T12:00:00+14:00)."))]


@pytest.mark.parametrize("text, utc", [
    ("2024-11-03T01:30:00-05:00", datetime(2024, 11, 3, 6, 30, tzinfo=timezone.utc)),
    ("2024-11-03T01:30:00-06:00", datetime(2024, 11, 3, 7, 30, tzinfo=timezone.utc)),
    ("2024-03-10T02:30:00-06:00", datetime(2024, 3, 10, 8, 30, tzinfo=timezone.utc)),
    ("2024-11-03T06:30:00Z", datetime(2024, 11, 3, 6, 30, tzinfo=timezone.utc)),
    ("2024-11-03 06:30:00 UTC", datetime(2024, 11, 3, 6, 30, tzinfo=timezone.utc)),
])
def test_the_readings_the_refusal_offers_and_a_time_in_utc_are_read(text, utc):
    r = parse(HEADER, f"{text}," + BUY, tz=CHICAGO)
    assert r.errors == [] and [t["timestamp"] for t in r.transactions] == [utc]


@pytest.mark.parametrize("text, tz, utc", [
    # An hour either side of each change, and the day alone (noon)
    ("2024-03-10 01:59:59", CHICAGO, datetime(2024, 3, 10, 7, 59, 59, tzinfo=timezone.utc)),
    ("2024-03-10 03:00:00", CHICAGO, datetime(2024, 3, 10, 8, 0, tzinfo=timezone.utc)),
    ("2024-11-03 00:59:59", CHICAGO, datetime(2024, 11, 3, 5, 59, 59, tzinfo=timezone.utc)),
    ("2024-11-03 02:00:00", CHICAGO, datetime(2024, 11, 3, 8, 0, tzinfo=timezone.utc)),
    ("2024-11-03", CHICAGO, datetime(2024, 11, 3, 18, 0, tzinfo=timezone.utc)),
    # Where no clock changes then
    ("2024-03-10 02:30:00", timezone.utc, datetime(2024, 3, 10, 2, 30, tzinfo=timezone.utc)),
    ("2024-03-10 02:30:00", ZoneInfo("America/Phoenix"), datetime(2024, 3, 10, 9, 30, tzinfo=timezone.utc)),
])
def test_a_time_the_clocks_dont_change_at_is_read_as_before(text, tz, utc):
    r = parse(HEADER, f"{text}," + BUY, tz=tz)
    assert r.errors == [] and [t["timestamp"] for t in r.transactions] == [utc]


# A date originally acquired keeps only its day: unclear when its two readings are two days

DEPOSIT_HEADER = HEADER + ",source,acquired_at"
DEPOSIT = "2024-06-01T10:00:00Z,Deposit,0.1,External,Wallet,5000,MyBTC,"


def test_a_date_originally_acquired_that_is_one_day_or_the_day_before_is_refused():
    """Havana's clocks jump from midnight to 01:00: 00:30 is 01:30 that day, or 23:30 the day before."""
    r = parse(DEPOSIT_HEADER, DEPOSIT + "2024-03-10 00:30:00", tz=ZoneInfo("America/Havana"))
    assert said(r.errors) == [(2, "acquired_at", (
        "Date '2024-03-10 00:30:00' is when the clocks change in America/Havana, so its time is unclear: write it "
        "with its offset (2024-03-10T00:30:00-05:00 or 2024-03-10T00:30:00-04:00)."))]
    assert r.transactions == []


def test_a_time_originally_acquired_on_a_day_its_zone_left_out_is_refused():
    r = parse(DEPOSIT_HEADER, DEPOSIT + "2011-12-30 10:00:00", tz=ZoneInfo("Pacific/Apia"))
    assert said(r.errors) == [(2, "acquired_at", (
        "Date '2011-12-30 10:00:00' is when the clocks change in Pacific/Apia, so its time is unclear: write it "
        "with its offset (2011-12-30T10:00:00-10:00 or 2011-12-30T10:00:00+14:00)."))]


def test_a_date_alone_originally_acquired_is_read_as_before_even_on_that_day():
    """BitcoinTX's export writes acquired_at as a date alone, so a date alone is never refused here. The one
    it reads a day late (Samoa's left-out day, as every version has) is not this change's to move."""
    r = parse(DEPOSIT_HEADER, DEPOSIT + "2011-12-30", tz=ZoneInfo("Pacific/Apia"))
    assert r.errors == [] and r.transactions[0]["acquired_at"].isoformat() == "2011-12-31"


@pytest.mark.parametrize("text, tz, day", [
    # Both readings are the same day, and only the day is kept
    ("2021-03-14 02:30:00", CHICAGO, "2021-03-14"),
    ("2021-11-07 01:30:00", CHICAGO, "2021-11-07"),
    # The readings the refusal offers, and the day alone
    ("2024-03-10T00:30:00-05:00", ZoneInfo("America/Havana"), "2024-03-10"),
    ("2024-03-10T00:30:00-04:00", ZoneInfo("America/Havana"), "2024-03-09"),
    ("2024-03-10", ZoneInfo("America/Havana"), "2024-03-10"),
], ids=["skipped-same-day", "repeated-same-day", "first-reading", "second-reading", "day-alone"])
def test_a_date_originally_acquired_with_one_day_is_read_as_before(text, tz, day):
    r = parse(DEPOSIT_HEADER, DEPOSIT + text, tz=tz)
    assert r.errors == [] and r.transactions[0]["acquired_at"].isoformat() == day


def test_the_ais_import_reads_a_clock_change_time_as_it_did():
    """Its dates reach the row check in UTC (_normalize_date): this change is the CSV file's alone."""
    assert _normalize_date("2024-03-10T02:30:00", CHICAGO) == "2024-03-10T08:30:00Z"
    assert _normalize_date("2024-11-03 01:30:00", CHICAGO) == "2024-11-03T06:30:00Z"
    assert _normalize_date("05/03/2024", CHICAGO) == "2024-05-03T17:00:00Z"


@pytest.mark.parametrize("field, text, tz, read", [
    ("timestamp", "2024-11-03 01:30:00", CHICAGO, datetime(2024, 11, 3, 6, 30, tzinfo=timezone.utc)),
    ("acquired_at", "2024-03-10 00:30:00", ZoneInfo("America/Havana"), date(2024, 3, 10)),
    ("acquired_at", "05/03/2021", CHICAGO, date(2021, 5, 3)),
])
def test_the_ais_rows_pass_the_row_check_as_they_did(field, text, tz, read):
    """The same row check reads the AI's rows (validate_rows): none of the file's refusals or its warning."""
    entry = dict(date="2024-12-01T10:00:00Z", type="Deposit", amount="0.1", from_account="External",
                 to_account="Wallet", source="MyBTC", cost_basis_usd="5000")
    given = "date" if field == "timestamp" else field
    [prepared] = validate_rows([EntryRow(**{**entry, given: text})], tz)
    assert prepared.result.errors == [] and prepared.result.warnings == []
    assert prepared.tx_data[field] == read


# A date that reads two ways

def two_ways(rows, example, month_first, day_first):
    return (0, None, f"{rows} a date with slashes that reads two ways: BitcoinTX reads the month first, so "
                     f"{example} is {month_first}. If the file writes the day first, write its dates as "
                     f"{day_first} (year, month, day).")


def test_dates_that_read_two_ways_are_named_in_one_warning():
    r = parse(HEADER, "05/03/2024," + BUY, "2024-05-04T10:00:00Z," + BUY, "06/07/2024 10:00:00," + BUY)
    assert r.errors == []
    assert said(r.warnings) == [two_ways("Rows 2 and 4 write", "05/03/2024", "May 3, 2024", "2024-03-05")]
    # Read month first, as before: the warning changes no row
    assert [t["timestamp"] for t in r.transactions] == [
        datetime(2024, 5, 3, 12, tzinfo=timezone.utc), datetime(2024, 5, 4, 10, tzinfo=timezone.utc),
        datetime(2024, 6, 7, 10, tzinfo=timezone.utc)]


def test_the_warning_comes_first_and_says_a_row_with_two_such_dates_once():
    """The preview shows a file's first warnings: this one is about the whole file, so it leads."""
    r = parse(DEPOSIT_HEADER,
              "2024-06-02T10:00:00Z,Deposit,0.1,External,Wallet,5000,MyBTC,2021-03-14",
              "06/01/2024 10:00:00,Deposit,0.1,External,Wallet,5000,MyBTC,05/03/2021")
    assert said(r.warnings) == [
        two_ways("Row 3 writes", "06/01/2024", "June 1, 2024", "2024-01-06"),
        (3, "date", "Row is not in chronological order. Import will sort by date.")]


def test_past_twenty_rows_the_rest_are_counted():
    r = parse(HEADER, *["05/03/2024," + BUY] * 25)
    listed = ", ".join(str(n) for n in range(2, 22))
    assert said(r.warnings) == [two_ways(f"Rows {listed}, … and 5 more write", "05/03/2024", "May 3, 2024",
                                         "2024-03-05")]


def test_one_row_is_said_as_one():
    r = parse(HEADER, "1/2/2024," + BUY)
    assert said(r.warnings) == [two_ways("Row 2 writes", "1/2/2024", "January 2, 2024", "2024-02-01")]


@pytest.mark.parametrize("text", ["05/13/2024", "12/31/2024 10:00:00", "05/05/2024", "2024-05-03", "2024-05-03T10:00:00Z"],
                         ids=["day-over-12", "day-over-12-with-time", "same-both-ways", "year-first", "iso"])
def test_a_date_with_one_reading_has_no_warning(text):
    r = parse(HEADER, f"{text}," + BUY)
    assert r.errors == [] and r.warnings == [] and len(r.transactions) == 1


def test_a_date_originally_acquired_that_reads_two_ways_is_named_too():
    r = parse(HEADER + ",source,acquired_at",
              "2024-06-01T10:00:00Z,Deposit,0.1,External,Wallet,5000,MyBTC,05/03/2021")
    assert r.errors == []
    assert said(r.warnings) == [two_ways("Row 2 writes", "05/03/2021", "May 3, 2021", "2021-03-05")]
    assert r.transactions[0]["acquired_at"].isoformat() == "2021-05-03"


def test_the_preview_shows_the_warning_and_the_file_still_imports(auth_client):
    auth_client.delete("/api/transactions/delete_all?confirm=DELETE")
    file = csv_file(HEADER, "05/03/2024," + BUY)
    body = auth_client.post("/api/import/preview", files=file).json()
    assert body["errors"] == [] and body["can_import"] is True
    row, column, message = two_ways("Row 2 writes", "05/03/2024", "May 3, 2024", "2024-03-05")
    assert {"row_number": row, "column": column, "message": message, "severity": "warning"} in body["warnings"]
    r = auth_client.post("/api/import/execute", files=file)
    assert r.status_code == 200, r.text
    assert [tx["timestamp"][:10] for tx in auth_client.get("/api/transactions").json()] == ["2024-05-03"]


# The Instructions PDF

def test_the_instructions_say_each_of_them_in_the_imports_words():
    from pypdf import PdfReader

    from backend.services import csv_import
    from backend.tests.test_csv_instructions import SHIPPED

    guide = " ".join(" ".join(page.extract_text() for page in PdfReader(SHIPPED).pages).split())
    for quoted, words in (("The header has the column ... more than once", csv_import.COLUMN_TWICE),
                          ("Date '...' is when the clocks change in ..., so its time is unclear",
                           csv_import.CLOCK_CHANGE),
                          ("... a date with slashes that reads two ways", csv_import.TWO_WAYS)):
        assert f'"{quoted}"' in guide
        assert all(part.strip() in words for part in quoted.split("...") if part.strip())
    assert "A blank row is skipped." in guide
    assert "US format date only (month first) 01/15/2024" in guide
