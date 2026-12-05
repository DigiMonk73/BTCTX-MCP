"""
A date whose four-digit year comes first is year, month, day, whatever a
mapping says of its dates (#1141). "Day first" is an answer about one way
of writing a date, the one its choice shows on screen: digits, a slash,
digits, a slash, the year ("04/01/2025"). Read by it, "2025/04/01" was
year/day/month: 4 January in the ledger, and "2025/04/13" refused. A
wrong day moves a row's tax year, its holding period and a payout's price.

All rows are synthetic.
"""

import io
import json
from datetime import date, datetime, timedelta, timezone

import pytest

from backend.services.exchange_cells import RowError, date_order, read_moment
from backend.tests.conftest import stub_daily_prices

UTC = timezone.utc
HEADER = "When,Type,Coins,Dollars"
MAPPING = {
    "name": "Example Exchange",
    "columns": {"date": "When", "kind": "Type", "btc": "Coins", "usd": "Dollars"},
    "kinds": {"Bought": "buy", "Sold": "sell"},
    "day_first": True,
}


@pytest.fixture(autouse=True)
def _no_network(monkeypatch):
    stub_daily_prices(monkeypatch, lambda day: 100000.0)


@pytest.fixture
def client(auth_client):
    r = auth_client.delete("/api/transactions/delete_all?confirm=DELETE")
    assert r.status_code in (200, 204)
    return auth_client


def preview(client, rows: list[str], mapping: dict) -> dict:
    content = ("\n".join([HEADER, *rows]) + "\n").encode()
    r = client.post("/api/import/exchange/preview", data={"mapping": json.dumps(mapping)},
                    files={"file": ("f.csv", io.BytesIO(content), "text/csv")})
    assert r.status_code == 200, r.text
    return r.json()


@pytest.mark.parametrize("text, expected", [
    ("2025/04/01 10:00", datetime(2025, 4, 1, 10, tzinfo=UTC)),
    ("2025/04/13 10:00", datetime(2025, 4, 13, 10, tzinfo=UTC)),
    ("2025/12/01 10:00:30", datetime(2025, 12, 1, 10, 0, 30, tzinfo=UTC)),
    ("2025/4/1 10:00", datetime(2025, 4, 1, 10, tzinfo=UTC)),
    ("2025/01/02 6:37 PM", datetime(2025, 1, 2, 18, 37, tzinfo=UTC)),
    ("2025/04/01 10:00:00 PST", datetime(2025, 4, 1, 18, tzinfo=UTC)),
    ("2025/04/01 10:00:00-05:00", datetime(2025, 4, 1, 15, tzinfo=UTC)),
])
def test_day_first_reads_a_year_first_date_as_year_month_day(text, expected):
    assert read_moment(text, "UTC", day_first=True) == expected
    assert read_moment(text, "UTC") == expected


def _every_day(year: int) -> list[date]:
    first = date(year, 1, 1)
    return [first + timedelta(days=n) for n in range((date(year + 1, 1, 1) - first).days)]


@pytest.mark.parametrize("written", ["{y}/{m:02d}/{d:02d}", "{y}/{m}/{d}", "{y}-{m:02d}-{d:02d}", "{y}-{m}-{d}"])
def test_every_day_of_a_year_written_year_first_reads_the_same_under_either_answer(written):
    for day in _every_day(2024):  # a leap year: 29 February too
        text = written.format(y=day.year, m=day.month, d=day.day) + " 10:00"
        expected = datetime(day.year, day.month, day.day, 10, tzinfo=UTC)
        assert read_moment(text, "UTC", day_first=True) == expected, text
        assert read_moment(text, "UTC", day_first=False) == expected, text


def test_day_first_still_reads_the_date_it_is_for():
    """Every day of a year, written with its year last, by the answer for
    that way of writing it; and refused by the other answer when it can't
    be a date that way."""
    for day in _every_day(2024):
        expected = datetime(day.year, day.month, day.day, 10, tzinfo=UTC)
        assert read_moment(f"{day.day:02d}/{day.month:02d}/{day.year} 10:00", "UTC", day_first=True) == expected
        assert read_moment(f"{day.month:02d}/{day.day:02d}/{day.year} 10:00", "UTC", day_first=False) == expected
        if day.day > 12:
            with pytest.raises(RowError):
                read_moment(f"{day.month:02d}/{day.day:02d}/{day.year} 10:00", "UTC", day_first=True)
            with pytest.raises(RowError):
                read_moment(f"{day.day:02d}/{day.month:02d}/{day.year} 10:00", "UTC", day_first=False)


@pytest.mark.parametrize("text", [
    "2025/13/04 10:00",  # year/day/month, which nobody writes: no month 13
    "2025/31/01 10:00",
    "2025/02/30 10:00",  # no 30 February
    "2025/00/10 10:00",
    "2025/04/01",  # a date alone: the duplicate check needs the minute
])
@pytest.mark.parametrize("day_first", [False, True])
def test_a_year_first_date_that_isnt_year_month_day_is_refused_under_either_answer(text, day_first):
    with pytest.raises(RowError):
        read_moment(text, "UTC", day_first=day_first)


@pytest.mark.parametrize("text", ["Jan 5 2025 10:00", "Jan 5, 2025 10:00", "January 5 2025 10:00", "5 Jan 2025 10:00"])
def test_a_month_in_letters_reads_the_same_under_either_answer(text):
    assert read_moment(text, "UTC", day_first=True) == read_moment(text, "UTC") == datetime(2025, 1, 5, 10, tzinfo=UTC)


def test_a_year_first_column_asks_no_date_order_and_needs_none():
    """The columns route asks "Dates are written" only of a column its
    answer changes (date_order): of a year-first one it asks nothing, so
    its dates must read the same under both answers."""
    cells = ["2025/04/01 10:00", "2025/04/13 10:00", "2025/12/01 10:00"]
    assert date_order(cells) is None
    for text in cells:
        assert read_moment(text, "UTC", day_first=True) == read_moment(text, "UTC", day_first=False)


def test_a_day_first_mapping_previews_a_year_first_file_on_its_days(client):
    answer = preview(client, [
        "2025/04/01 09:00,Bought,0.01000000,1000.00",
        "2025/04/13 09:00,Bought,0.01000000,1000.00",
        "2025/12/01 09:00,Sold,0.00500000,600.00",
    ], MAPPING)
    assert answer["errors"] == []
    assert [p["date"][:16] for p in answer["proposals"]] == ["2025-04-01T09:00", "2025-04-13T09:00", "2025-12-01T09:00"]


def test_a_sale_held_over_a_year_is_long_term_once_saved(emptied_ledger):
    """What the wrong days cost: bought 11 February 2024 and sold 5 March
    2025, read as 2 November and 3 May, the sale was short-term."""
    answer = preview(emptied_ledger, [
        "2024/02/11 10:00,Bought,0.01000000,500.00",
        "2025/03/05 10:00,Sold,0.01000000,900.00",
    ], MAPPING)
    keys = ("row_number", "date", "type", "amount", "from_account", "to_account", "cost_basis_usd", "proceeds_usd",
            "fee_amount", "fee_currency", "source", "purpose")
    rows = [{key: proposal[key] for key in keys} for proposal in answer["proposals"]]
    saved = emptied_ledger.post("/api/import/exchange/execute", json={"rows": rows})
    assert saved.status_code == 200 and saved.json()["imported_count"] == 2, saved.text
    sale = next(t for t in emptied_ledger.get("/api/transactions").json() if t["type"] == "Sell")
    assert (sale["timestamp"], sale["holding_period"], sale["realized_gain_usd"]) == ("2025-03-05T10:00:00Z", "LONG", "400.00")


def test_a_year_first_file_previews_the_same_under_either_answer(client):
    rows = ["2025/04/01 09:00,Bought,0.01000000,1000.00", "2025/11/12 09:00,Sold,0.00500000,600.00"]
    by_day, by_month = preview(client, rows, MAPPING), preview(client, rows, {**MAPPING, "day_first": False})
    assert by_day["proposals"] == by_month["proposals"]
    assert (by_day["errors"], by_day["warnings"]) == (by_month["errors"], by_month["warnings"])


def test_a_day_first_mapping_still_reads_its_own_dates_beside_a_year_first_one(client):
    answer = preview(client, [
        "04/01/2025 09:00,Bought,0.01000000,1000.00",
        "13/04/2025 09:00,Bought,0.01000000,1000.00",
        "2025/04/14 09:00,Bought,0.01000000,1000.00",
    ], MAPPING)
    assert answer["errors"] == []
    assert [p["date"][:16] for p in answer["proposals"]] == ["2025-01-04T09:00", "2025-04-13T09:00", "2025-04-14T09:00"]
