"""
Exchange import dates at the edges of Python's year range (0001 / 9999) in
non-UTC timezones (#1148).

Converting "0001-01-01 00:00" in a zone east of UTC (such as Europe/Berlin)
or "9999-12-31 23:59" in a zone west of UTC (such as America/Chicago) to UTC
falls outside Python's datetime range (years 1..9999). The importer must return
a RowError for that row ("... isn't a date and time BitcoinTX can read.") and
still preview the file's valid rows, never failing the preview with HTTP 500.

All rows are synthetic.
"""

import io
import json
import re
from datetime import datetime, timezone

import pytest

from backend.services.exchange_cells import RowError, read_moment
from backend.tests.conftest import stub_daily_prices

URL = "/api/import/exchange"
UTC = timezone.utc
BASE_MAPPING = {
    "name": "Example Exchange",
    "columns": {"date": "When", "kind": "Type", "btc": "Coins", "usd": "Dollars"},
    "kinds": {"Bought": "buy"},
}


@pytest.fixture(autouse=True)
def _no_network(monkeypatch):
    stub_daily_prices(monkeypatch, lambda day: 100000.0)


def _columns(client, csv_text: str) -> dict:
    r = client.post(
        f"{URL}/columns",
        files={"file": ("exchange.csv", io.BytesIO(csv_text.encode()), "text/csv")},
    )
    assert r.status_code == 200, r.text
    return r.json()


def _preview(client, csv_text: str, mapping: dict) -> dict:
    r = client.post(
        f"{URL}/preview",
        data={"mapping": json.dumps(mapping)},
        files={"file": ("exchange.csv", io.BytesIO(csv_text.encode()), "text/csv")},
    )
    assert r.status_code == 200, r.text
    return r.json()


@pytest.mark.parametrize("text, zone, day_first", [
    ("0001-01-01 00:00", "Europe/Berlin", False),
    ("0001-01-01 00:00", "Europe/Berlin", True),
    ("9999-12-31 23:59", "America/Chicago", False),
    ("9999-12-31 23:59", "America/Chicago", True),
    ("01/01/0001 00:00", "Europe/Berlin", False),
    ("01/01/0001 00:00", "Europe/Berlin", True),
    ("12/31/9999 23:59", "America/Chicago", False),
    ("31/12/9999 23:59", "America/Chicago", True),
    ("0001-01-01 00:00+01:00", "UTC", False),
    ("9999-12-31 23:59-06:00", "UTC", False),
])
def test_year_boundary_utc_overflow_raises_row_error(text, zone, day_first):
    expected = re.escape(f"Date '{text}' isn't a date and time BitcoinTX can read.")
    with pytest.raises(RowError, match=f"^{expected}$") as exc_info:
        read_moment(text, zone, day_first=day_first)
    assert exc_info.value.column == "Date"


@pytest.mark.parametrize("text, zone, expected", [
    ("0001-01-01 00:00", "UTC", datetime(1, 1, 1, 0, 0, tzinfo=UTC)),
    ("9999-12-31 23:59", "UTC", datetime(9999, 12, 31, 23, 59, tzinfo=UTC)),
    ("0001-01-01 00:00", "America/Chicago", datetime(1, 1, 1, 5, 50, 36, tzinfo=UTC)),
    ("9999-12-31 23:59", "Europe/Berlin", datetime(9999, 12, 31, 22, 59, tzinfo=UTC)),
])
def test_non_overflowing_year_boundaries_still_read(text, zone, expected):
    moment = read_moment(text, zone)
    assert moment.tzinfo == UTC
    assert moment == expected


@pytest.mark.parametrize("bad_date, zone, expected_before_utc, expected_after_utc", [
    ("0001-01-01 00:00", "Europe/Berlin", "2025-03-31T08:00:00Z", "2025-04-01T08:00:00Z"),
    ("9999-12-31 23:59", "America/Chicago", "2025-03-31T15:00:00Z", "2025-04-01T15:00:00Z"),
])
@pytest.mark.parametrize("day_first", [False, True])
def test_preview_reports_row_error_for_year_boundary_overflow_and_previews_other_rows(
    emptied_ledger, bad_date, zone, expected_before_utc, expected_after_utc, day_first,
):
    csv_text = (
        "When,Type,Coins,Dollars\n"
        "2025-03-31 10:00,Bought,0.01000000,1000.00\n"
        f"{bad_date},Bought,0.01000000,1000.00\n"
        "2025-04-01 10:00,Bought,0.01000000,1000.00\n"
    )
    assert _columns(emptied_ledger, csv_text)["date_orders"] == {}
    body = _preview(emptied_ledger, csv_text, {**BASE_MAPPING, "zone": zone, "day_first": day_first})
    assert len(body["errors"]) == 1
    err = body["errors"][0]
    assert err["row_number"] == 3
    assert err["column"] == "When"
    assert err["severity"] == "error"
    assert err["message"] == f"When '{bad_date}' isn't a date and time BitcoinTX can read."
    assert [p["row_number"] for p in body["proposals"]] == [2, 4]
    assert [p["date"] for p in body["proposals"]] == [expected_before_utc, expected_after_utc]


@pytest.mark.parametrize("bad_day, bad_clock, zone, expected_before_utc, expected_after_utc", [
    ("0001-01-01", "00:00", "Europe/Berlin", "2025-03-31T08:00:00Z", "2025-04-01T08:00:00Z"),
    ("9999-12-31", "23:59", "America/Chicago", "2025-03-31T15:00:00Z", "2025-04-01T15:00:00Z"),
])
def test_separate_date_and_time_columns_report_row_error_and_preview_other_rows(
    emptied_ledger, bad_day, bad_clock, zone, expected_before_utc, expected_after_utc,
):
    split_mapping = {
        **BASE_MAPPING,
        "columns": {**BASE_MAPPING["columns"], "date": "Day", "time": "Clock"},
        "zone": zone,
        "day_first": None,
    }
    csv_text = (
        "Day,Clock,Type,Coins,Dollars\n"
        "2025-03-31,10:00,Bought,0.01000000,1000.00\n"
        f"{bad_day},{bad_clock},Bought,0.01000000,1000.00\n"
        "2025-04-01,10:00,Bought,0.01000000,1000.00\n"
    )
    body = _preview(emptied_ledger, csv_text, split_mapping)
    assert len(body["errors"]) == 1
    err = body["errors"][0]
    assert err["row_number"] == 3
    assert err["column"] == "Day"
    assert err["severity"] == "error"
    assert err["message"] == f"Day '{bad_day} {bad_clock}' isn't a date and time BitcoinTX can read."
    assert [p["row_number"] for p in body["proposals"]] == [2, 4]
    assert [p["date"] for p in body["proposals"]] == [expected_before_utc, expected_after_utc]
