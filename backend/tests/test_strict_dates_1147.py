"""
Strict ASCII dates and exact agreement between date_order and read_moment (#1147).

Python's strptime accepts non-ASCII Unicode digits (such as full-width "２０２５"
or Arabic-Indic "٢٠٢٥") and a leading space before a one-digit day or hour
("4/ 1/2025 10:00", "2025-04-01T 9:00:00Z"). Exchange date parsing refuses
non-ASCII text (after whitespace normalisation) and spaces adjacent to / or -
or after T, and date_order reads cells through read_moment so detection and
import agree on combined date-time cells and impossible dates or unreadable
times in the date column never settle another row's date order.

All rows are synthetic.
"""

import io
import json
import re
from datetime import datetime, timezone

import pytest
from hypothesis import given, settings
from hypothesis import strategies as st

from backend.services.exchange_cells import RowError, date_order, read_moment
from backend.services.exchange_import import DATES_NOT_ASKED
from backend.tests.conftest import stub_daily_prices

URL = "/api/import/exchange"
UTC = timezone.utc
_DATE_ONLY = re.compile(r"\d{1,2}/\d{1,2}/\d{4}", re.ASCII)
BASE_MAPPING = {
    "name": "Example Exchange",
    "columns": {"date": "When", "kind": "Type", "btc": "Coins", "usd": "Dollars"},
    "kinds": {"Bought": "buy", "Sold": "sell"},
    "zone": "UTC",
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


def _preview(client, csv_text: str, mapping: dict):
    return client.post(
        f"{URL}/preview",
        data={"mapping": json.dumps(mapping)},
        files={"file": ("exchange.csv", io.BytesIO(csv_text.encode()), "text/csv")},
    )


def _moment(text: str, day_first: bool) -> datetime | None:
    try:
        return read_moment(text, "UTC", day_first)
    except RowError:
        return None


def _expected_order(text: str) -> str | None:
    said = " ".join(text.split())
    sample = f"{said} 00:00" if _DATE_ONLY.fullmatch(said) else text
    as_month, as_day = _moment(sample, False), _moment(sample, True)
    if as_month is not None and as_day is not None:
        return "unclear" if as_month != as_day else None
    return "month" if as_month is not None else "day" if as_day is not None else None


def _expected_column_order(cells: list[str]) -> str | None:
    month = day = either = False
    for text in cells:
        verdict = _expected_order(text)
        month = month or verdict == "month"
        day = day or verdict == "day"
        either = either or verdict == "unclear"
    if month != day:
        return "month" if month else "day"
    return "unclear" if month or either else None


@pytest.mark.parametrize("bad_date", [
    "04/01/２０２５ 10:00",
    "04/01/٢٠٢٥ 10:00",
    "04/1２/2025 10:00",
    "1２/04/2025 10:00",
    "04/01/2025 1０:00",
    "04/01/2025 10:00:00 p\u017ft",
    "4/ 1/2025 10:00",
    "04/ 1/2025 10:00",
    "4/\xa01/2025 10:00",
    "4/\t1/2025 10:00",
    "2025-04- 1 10:00",
    "2025/04/ 1 10:00",
    "2025-04-01T 9:00:00Z",
    "2025-04-01T 10:00:00Z",
    "04/01/2025 10:00+24:00",
    "04/01/2025 10:00-24:00",
    "04/01/2025 10:00+25:00",
    "04/01/2025 10:00+00:60",
    "04/01/2025 10:00-00:60",
    "04/01/2025 10:00+00:99",
    "01/01/0001 00:00+05:00",
    "12/31/9999 23:00-05:00",
])
@pytest.mark.parametrize("day_first", [False, True, None])
def test_non_ascii_spaced_and_invalid_offset_dates_are_refused_in_columns_and_preview(emptied_ledger, bad_date, day_first):
    csv_text = f"When,Type,Coins,Dollars\n{bad_date},Bought,1,60000\n"
    assert _columns(emptied_ledger, csv_text)["date_orders"] == {}
    r = _preview(emptied_ledger, csv_text, {**BASE_MAPPING, "day_first": day_first})
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["proposals"] == []
    assert len(body["errors"]) == 1
    assert body["errors"][0]["row_number"] == 2
    assert body["errors"][0]["column"] == "When"
    assert "isn't a date and time BitcoinTX can read" in body["errors"][0]["message"]


@pytest.mark.parametrize("broken_row", [
    "02/29/2025 10:00",  # 2025 is not a leap year
    "04/31/2025 10:00",  # April has 30 days
    "00/15/2025 10:00",  # month 0
    "13/04/2025 badtime",  # unreadable time
    "04/13/2025T10:00:00Z",  # T separator on a slashed date
])
def test_unreadable_or_impossible_date_row_never_settles_ambiguous_valid_row(emptied_ledger, broken_row):
    csv_text = (
        "When,Type,Coins,Dollars\n"
        "04/01/2025 10:00,Bought,1,60000\n"
        f"{broken_row},Bought,1,60000\n"
    )
    assert _columns(emptied_ledger, csv_text)["date_orders"] == {"When": "unclear"}
    r = _preview(emptied_ledger, csv_text, {**BASE_MAPPING, "day_first": None})
    assert r.status_code == 422, r.text
    assert r.json()["detail"] == DATES_NOT_ASKED


def test_separate_date_and_time_columns_refuse_non_ascii_and_spaced_dates_and_validate_calendar(emptied_ledger):
    split_mapping = {
        **BASE_MAPPING,
        "columns": {**BASE_MAPPING["columns"], "date": "Day", "time": "Clock"},
        "day_first": None,
    }
    for bad_day in ("04/01/２０２５", "4/ 1/2025", "04 /01/2025", "04/01 /2025", "04/01/ 2025"):
        csv_text = f"Day,Clock,Type,Coins,Dollars\n{bad_day},10:00,Bought,1,60000\n"
        assert _columns(emptied_ledger, csv_text)["date_orders"] == {}
        r = _preview(emptied_ledger, csv_text, split_mapping)
        assert r.status_code == 200, r.text
        body = r.json()
        assert body["proposals"] == [] and len(body["errors"]) == 1
        assert body["errors"][0]["column"] == "Day"
        assert "isn't a date and time BitcoinTX can read" in body["errors"][0]["message"]

    # Valid Day + non-ASCII Clock is refused on preview; leading space in Clock is stripped by Cells.get.
    bad_clock = "Day,Clock,Type,Coins,Dollars\n13/04/2025,1０:00,Bought,1,60000\n"
    r_bad_clock = _preview(emptied_ledger, bad_clock, split_mapping)
    assert r_bad_clock.status_code == 200, r_bad_clock.text
    assert r_bad_clock.json()["proposals"] == [] and len(r_bad_clock.json()["errors"]) == 1
    assert r_bad_clock.json()["errors"][0]["column"] == "Day"

    spaced_clock = "Day,Clock,Type,Coins,Dollars\n13/04/2025, 9:00,Bought,1,60000\n"
    r_spaced_clock = _preview(emptied_ledger, spaced_clock, split_mapping)
    assert r_spaced_clock.status_code == 200, r_spaced_clock.text
    assert r_spaced_clock.json()["errors"] == []
    assert r_spaced_clock.json()["proposals"][0]["date"].startswith("2025-04-13T09:00:00")

    # Valid leap day settles month-first; non-leap 02/29/2025 does not settle an ambiguous row.
    leap_ok = "Day,Clock,Type,Coins,Dollars\n02/29/2024,10:00,Bought,1,60000\n04/01/2024,10:00,Bought,1,60000\n"
    assert _columns(emptied_ledger, leap_ok)["date_orders"] == {"Day": "month"}
    r_leap = _preview(emptied_ledger, leap_ok, split_mapping)
    assert r_leap.status_code == 200, r_leap.text
    assert [p["date"][:10] for p in r_leap.json()["proposals"]] == ["2024-02-29", "2024-04-01"]

    non_leap = "Day,Clock,Type,Coins,Dollars\n02/29/2025,10:00,Bought,1,60000\n04/01/2025,10:00,Bought,1,60000\n"
    assert _columns(emptied_ledger, non_leap)["date_orders"] == {"Day": "unclear"}
    r_non_leap = _preview(emptied_ledger, non_leap, split_mapping)
    assert r_non_leap.status_code == 422 and r_non_leap.json()["detail"] == DATES_NOT_ASKED


def test_local_zone_overflow_raises_row_error():
    with pytest.raises(RowError):
        read_moment("01/01/0001 00:00", "Europe/Berlin")
    with pytest.raises(RowError):
        read_moment("12/31/9999 23:00", "America/Chicago")


def test_before_and_after_full_width_year_no_longer_imports_as_april_without_asking(emptied_ledger):
    """Made-up ledger example: a full-width year date is refused until fixed to ASCII,
    at which point the matcher flags it unclear and day-first reads 4 January (long-term)."""
    full_width_file = (
        "When,Type,Coins,Dollars\n"
        "04/01/２０２５ 10:00,Bought,1.00000000,60000.00\n"
        "2026-02-01 10:00,Sold,1.00000000,80000.00\n"
    )
    assert _columns(emptied_ledger, full_width_file)["date_orders"] == {}
    r_bad = _preview(emptied_ledger, full_width_file, {**BASE_MAPPING, "day_first": None})
    assert r_bad.status_code == 200, r_bad.text
    bad_errors = r_bad.json()["errors"]
    assert len(bad_errors) == 1 and bad_errors[0]["row_number"] == 2 and bad_errors[0]["column"] == "When"
    assert "isn't a date and time BitcoinTX can read" in bad_errors[0]["message"]
    assert [p["type"] for p in r_bad.json()["proposals"]] == ["Sell"]

    # Rewritten with ASCII digits, the column is flagged unclear and day-first imports 4 January.
    ascii_file = full_width_file.replace("２０２５", "2025")
    assert _columns(emptied_ledger, ascii_file)["date_orders"] == {"When": "unclear"}
    r_unclear = _preview(emptied_ledger, ascii_file, {**BASE_MAPPING, "day_first": None})
    assert r_unclear.status_code == 422 and r_unclear.json()["detail"] == DATES_NOT_ASKED
    r_fixed = _preview(emptied_ledger, ascii_file, {**BASE_MAPPING, "day_first": True})
    assert r_fixed.status_code == 200, r_fixed.text
    assert r_fixed.json()["errors"] == []
    assert [p["date"][:10] for p in r_fixed.json()["proposals"]] == ["2025-01-04", "2026-02-01"]

    keys = ("row_number", "date", "type", "amount", "from_account", "to_account", "cost_basis_usd", "proceeds_usd",
            "fee_amount", "fee_currency", "source", "purpose")
    rows = [{key: proposal[key] for key in keys} for proposal in r_fixed.json()["proposals"]]
    saved = emptied_ledger.post(f"{URL}/execute", json={"rows": rows})
    assert saved.status_code == 200 and saved.json()["imported_count"] == 2
    sale = next(t for t in emptied_ledger.get("/api/transactions").json() if t["type"] == "Sell")
    assert (sale["timestamp"], sale["holding_period"], sale["realized_gain_usd"]) == (
        "2026-02-01T10:00:00Z", "LONG", "20000.00",
    )


_VALID_NUM = st.sampled_from(["1", "01", "2", "02", "4", "04", "5", "05", "12", "13", "28", "29", "30", "31"])
_EDGE_NUM = st.sampled_from([
    "0", "00", "1", "04", "12", "13", "29", "30", "31", "32", "99",
    " 1", " 9", "01 ", "１", "０４", "١", "1２",
])
_VALID_YEAR = st.sampled_from(["2024", "2025", "0001", "9999"])
_EDGE_YEAR = st.sampled_from(["0000", "0001", "2024", "2025", "9999", "25", "20251", "２０２５", "٢٠٢٥", "202５"])
_DATE_SEP = st.sampled_from(["/", "-", " /", "/ ", " -", "- ", "／"])
_DT_SEP = st.sampled_from([" ", "  ", "\xa0", "\u202f", "\t", "T", "T "])
_VALID_TIME = st.sampled_from(["10:00", "9:00", "10:00:00", "10:00 AM", "10:00\u202fAM", "10:00:00.123", "00:00"])
_EDGE_TIME = st.sampled_from([
    "", "10:00", " 9:00", "10:00:60", "25:00", "10:00:00.１", "1０:00", "foo",
])
_VALID_ZONE = st.sampled_from(["", "Z", " UTC", " PST", "+00:00", "-05:00", " -05:00", " +05:00"])
_EDGE_ZONE = st.sampled_from([
    "", "Z", " UTC", " PST", " p\u017ft", "+00:00", " -05:00", " +05:00",
    "+24:00", "-24:00", "+25:00", "+00:60", "-00:60", "+00:99", " XYZ", "\u200b",
])

_DATE_TEXT = st.one_of(
    # Valid and boundary slashed datetimes (exercises month, day, unclear, None heavily)
    st.builds(
        lambda a, b, y, sp, t, z: f"{a}/{b}/{y}{sp}{t}{z}",
        _VALID_NUM, _VALID_NUM, _VALID_YEAR, st.sampled_from([" ", "\xa0", "\t"]), _VALID_TIME, _VALID_ZONE,
    ),
    # Single-perturbation slashed datetimes (bad digits, spacing, times, offsets)
    st.builds(
        lambda a, s1, b, s2, y, sp, t, z: f"{a}{s1}{b}{s2}{y}{sp}{t}{z}",
        _EDGE_NUM, _DATE_SEP, _EDGE_NUM, _DATE_SEP, _EDGE_YEAR, _DT_SEP, _EDGE_TIME, _EDGE_ZONE,
    ),
    # Year-first datetimes
    st.builds(
        lambda y, s, a, b, sp, t, z: f"{y}{s}{a}{s}{b}{sp}{t}{z}",
        _EDGE_YEAR, st.sampled_from(["-", "/"]), _EDGE_NUM, _EDGE_NUM, _DT_SEP, _VALID_TIME, _EDGE_ZONE,
    ),
    # Standalone date-only cells (valid and perturbed)
    st.builds(lambda a, b, y: f"{a}/{b}/{y}", _EDGE_NUM, _EDGE_NUM, _EDGE_YEAR),
    # Named-month datetimes
    st.builds(lambda a, y, t, z: f"Jan {a} {y} {t}{z}", _EDGE_NUM, _EDGE_YEAR, _VALID_TIME, _EDGE_ZONE),
    st.text(max_size=30),
)


@settings(max_examples=400, deadline=None)
@given(text=_DATE_TEXT)
def test_date_order_and_read_moment_always_agree(text):
    assert date_order([text]) == _expected_order(text)


@settings(max_examples=200, deadline=None)
@given(cells=st.lists(_DATE_TEXT, min_size=1, max_size=8))
def test_date_order_over_columns_agrees_with_per_cell_read_moment(cells):
    assert date_order(cells) == _expected_column_order(cells)
