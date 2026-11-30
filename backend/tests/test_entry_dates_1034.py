"""
The AI's rows (/api/import/entries, the connector's add_transactions and
preview_transactions) refuse two kinds of date they read without a note
(#1034), as BitcoinTX's own CSV import learned to in #1015:

- a time without a timezone in the hour the tax timezone's clocks change:
  one they skip, or one that happens twice. It was read as the first of its
  two readings: an hour that may be the wrong one, which moves the price of
  that hour and, near midnight, the day. Refused in the CSV import's words,
  with both readings;
- a date with slashes whose day and month can change places (05/03/2024):
  read month first, as May 3. A file's rows get a warning for it; a row an
  AI sends is refused, since the AI is told to write dates year first and
  can ask the user which is meant.

Every other date reads as it did.
"""

from datetime import date, datetime, timezone
from zoneinfo import ZoneInfo

import pytest

from backend.schemas.entry_import import EntryRow
from backend.services.entry_import import validate_rows

CHICAGO = ZoneInfo("America/Chicago")
HAVANA = ZoneInfo("America/Havana")
APIA = ZoneInfo("Pacific/Apia")
ENTRY = dict(date="2024-12-01T10:00:00Z", type="Deposit", amount="0.1", from_account="External",
             to_account="Wallet", source="MyBTC", cost_basis_usd="5000")


def read(tz=CHICAGO, **given):
    [prepared] = validate_rows([EntryRow(**{**ENTRY, **given})], tz)
    return prepared


def clock_change(text: str, zone: str, first: str, second: str) -> str:
    return (f"Date '{text}' is when the clocks change in {zone}, so its time is unclear: write it with its offset "
            f"({first} or {second}).")


def two_ways(what: str, text: str, readings: str, forms: str) -> str:
    return (f"{what} '{text}' reads two ways, {readings}: send it year first ({forms}). If the source doesn't say "
            "which it is, ask the user.")


def refused(prepared, message: str) -> None:
    assert prepared.result.errors == [message]
    assert prepared.result.status == "invalid" and prepared.tx_data is None


# A time in the hour the clocks change

@pytest.mark.parametrize("text, first, second", [
    # 02:00 to 03:00 doesn't exist on the day daylight saving time starts
    ("2024-03-10T02:30:00", "2024-03-10T02:30:00-06:00", "2024-03-10T02:30:00-05:00"),
    # 01:00 to 02:00 happens twice on the day it ends
    ("2024-11-03 01:30:00", "2024-11-03T01:30:00-05:00", "2024-11-03T01:30:00-06:00"),
    # Forms the CSV import doesn't read and an AI may send: no seconds, a fraction of one
    ("2024-11-03T01:30", "2024-11-03T01:30:00-05:00", "2024-11-03T01:30:00-06:00"),
    ("2024-11-03T01:30:00.500", "2024-11-03T01:30:00.500000-05:00", "2024-11-03T01:30:00.500000-06:00"),
    # With slashes, on a day that reads only one way (14 March 2021)
    ("03/14/2021 02:30:00", "2021-03-14T02:30:00-06:00", "2021-03-14T02:30:00-05:00"),
])
def test_a_time_the_clocks_skip_or_repeat_is_refused_with_its_two_readings(text, first, second):
    """Read as the first of the two, without a note: 08:30 and 06:30 UTC."""
    refused(read(date=text), clock_change(text, "America/Chicago", first, second))


@pytest.mark.parametrize("text, moment", [
    ("2024-11-03T01:30:00-05:00", datetime(2024, 11, 3, 6, 30, tzinfo=timezone.utc)),  # it says which
    ("2024-11-03T01:30:00-06:00", datetime(2024, 11, 3, 7, 30, tzinfo=timezone.utc)),
    ("2024-11-03T06:30:00Z", datetime(2024, 11, 3, 6, 30, tzinfo=timezone.utc)),
    ("2024-11-03 06:30:00 UTC", datetime(2024, 11, 3, 6, 30, tzinfo=timezone.utc)),
    ("2024-11-03T02:30:00", datetime(2024, 11, 3, 8, 30, tzinfo=timezone.utc)),  # after the change
    ("2024-11-03", datetime(2024, 11, 3, 18, tzinfo=timezone.utc)),  # a date alone: noon there
    ("2024-03-10", datetime(2024, 3, 10, 17, tzinfo=timezone.utc)),
])
def test_every_other_time_reads_as_it_did(text, moment):
    prepared = read(date=text)
    assert prepared.result.errors == [] and prepared.result.warnings == []
    assert prepared.tx_data["timestamp"] == moment


def test_a_ledger_in_utc_has_no_such_hour():
    assert read(timezone.utc, date="2024-03-10T02:30:00").tx_data["timestamp"] == datetime(
        2024, 3, 10, 2, 30, tzinfo=timezone.utc)


def test_a_date_alone_on_a_day_its_zone_left_out_is_refused():
    """Samoa went from 29 to 31 December 2011: the 30th's noon doesn't exist."""
    refused(read(APIA, date="2011-12-30"),
            clock_change("2011-12-30", "Pacific/Apia", "2011-12-30T12:00:00-10:00", "2011-12-30T12:00:00+14:00"))


# The date originally acquired keeps only its day

def test_a_date_acquired_is_refused_only_when_its_two_readings_are_two_days():
    """Havana's clocks change at midnight: 00:30 is 01:30 that day or 23:30 the day before."""
    refused(read(HAVANA, acquired_at="2024-03-10 00:30:00"),
            clock_change("2024-03-10 00:30:00", "America/Havana", "2024-03-10T00:30:00-05:00",
                         "2024-03-10T00:30:00-04:00"))
    # In Chicago both readings are 10 March
    assert read(acquired_at="2024-03-10T02:30:00").tx_data["acquired_at"] == date(2024, 3, 10)
    # A date alone is that date, in any timezone
    assert read(HAVANA, acquired_at="2024-03-10").tx_data["acquired_at"] == date(2024, 3, 10)


# A date that reads two ways

def test_a_date_with_slashes_that_reads_two_ways_is_refused():
    """Read as May 3, without a note: 5 March to a source that writes the day first."""
    refused(read(date="05/03/2024"),
            two_ways("Date", "05/03/2024", "May 3, 2024 or March 5, 2024", "2024-05-03 or 2024-03-05"))
    refused(read(date="05/03/2024 10:15:00"),
            two_ways("Date", "05/03/2024 10:15:00", "May 3, 2024 or March 5, 2024",
                     "2024-05-03T10:15:00 or 2024-03-05T10:15:00"))
    refused(read(acquired_at="05/03/2021"),
            two_ways("acquired_at", "05/03/2021", "May 3, 2021 or March 5, 2021", "2021-05-03 or 2021-03-05"))


@pytest.mark.parametrize("text, day", [
    ("05/13/2024", date(2024, 5, 13)),  # no 13th month: one reading
    ("05/05/2024", date(2024, 5, 5)),  # the same both ways
    ("2024-05-03", date(2024, 5, 3)),  # year first
])
def test_a_date_with_one_reading_reads_as_it_did(text, day):
    prepared = read(date=text, acquired_at=text)
    assert prepared.result.errors == [] and prepared.result.warnings == []
    assert prepared.tx_data["timestamp"].astimezone(CHICAGO).date() == day
    assert prepared.tx_data["acquired_at"] == day


def test_a_date_that_reads_two_ways_is_asked_before_its_hour():
    """3 November or 11 March: which day comes before which reading of 01:30."""
    refused(read(date="11/03/2024 01:30:00"),
            two_ways("Date", "11/03/2024 01:30:00", "November 3, 2024 or March 11, 2024",
                     "2024-11-03T01:30:00 or 2024-03-11T01:30:00"))


def test_each_unclear_date_of_a_row_is_said():
    prepared = read(date="2024-11-03 01:30:00", acquired_at="05/03/2021")
    assert prepared.result.errors == [
        clock_change("2024-11-03 01:30:00", "America/Chicago", "2024-11-03T01:30:00-05:00", "2024-11-03T01:30:00-06:00"),
        two_ways("acquired_at", "05/03/2021", "May 3, 2021 or March 5, 2021", "2021-05-03 or 2021-03-05"),
    ]


def test_what_else_is_wrong_with_the_row_is_said_beside_it():
    """A Buy takes no date originally acquired: said with the date's two readings, not after them."""
    buy = dict(type="Buy", from_account="Bank", to_account="Exchange BTC", source=None, cost_basis_usd="5000")
    prepared = read(acquired_at="05/03/2021", **buy)
    assert prepared.result.errors == [
        two_ways("acquired_at", "05/03/2021", "May 3, 2021 or March 5, 2021", "2021-05-03 or 2021-03-05"),
        "A date originally acquired is only for a My BTC or Gift deposit, or an Inherited one's date of death, "
        "into a wallet or an exchange's BTC account.",
    ]
    assert prepared.tx_data is None


# Through the routes the connector uses

def test_the_preview_refuses_the_row_and_the_add_saves_nothing(auth_client):
    assert auth_client.delete("/api/transactions/delete_all?confirm=DELETE").status_code in (200, 204)
    rows = {"rows": [dict(ENTRY, date="05/03/2024"), dict(ENTRY, date="2024-12-02T10:00:00Z")]}
    preview = auth_client.post("/api/import/entries/preview", json=rows)
    assert preview.status_code == 200, preview.text
    first, second = preview.json()["results"]
    assert (first["status"], first["errors"]) == ("invalid", [
        two_ways("Date", "05/03/2024", "May 3, 2024 or March 5, 2024", "2024-05-03 or 2024-03-05")])
    assert second["errors"] == []
    added = auth_client.post("/api/import/entries/execute", json=rows)
    assert added.status_code != 200 or not added.json().get("created"), added.text
    assert auth_client.get("/api/transactions").json() == []
