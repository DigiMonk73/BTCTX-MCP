"""
backend/tests/test_skipped_day_1036.py

Samoa and Tokelau left 30 December 2011 out: their calendars went from the
29th to the 31st, so in the tax timezones Pacific/Apia and Pacific/Fakaofo
no moment is on that day. A date originally acquired of 2011-12-30 is
counted as the 31st there (#1036): the imports store the 31st, and a
deposit that keeps the 30th as typed still has a lot whose day is the
31st, since a lot holds a moment (the date's noon) and the holding period
and Form 8949's date acquired are that moment's day. Noon on the 30th
there is the very moment noon on the 31st is, so a lot can't tell them
apart.

Known and left as it is (the owner, 2026-12-02: only an easy mend, and
reading it as the 30th would take a lot with a calendar date of its own);
docs/USING.md and the AI connector's guide say it. These tests pin it, so
a change to it is made on purpose.
"""

from datetime import date, datetime, timedelta, timezone
from zoneinfo import ZoneInfo

import pytest
from sqlalchemy.orm import sessionmaker

from backend.schemas.entry_import import EntryRow
from backend.services import csv_import
from backend.services.entry_import import validate_rows
from backend.services.reports.form_8949 import build_form_8949_and_schedule_d
from backend.services.tax_time import local_date, local_noon_utc

CLIENT = None
ENGINE = None
EXCHANGE_USD, EXCHANGE_BTC, EXTERNAL = 3, 4, 99
LEFT_IT_OUT = ["Pacific/Apia", "Pacific/Fakaofo"]
KEPT_IT = ["Pacific/Pago_Pago", "America/Chicago", "UTC"]  # American Samoa's is Pago Pago
THE_30TH, THE_31ST = date(2011, 12, 30), date(2011, 12, 31)
ENTRY = dict(date="2012-06-01T10:00:00Z", type="Deposit", amount="0.1", from_account="External",
             to_account="Exchange BTC", source="MyBTC", cost_basis_usd="5", acquired_at="2011-12-30")


@pytest.fixture(autouse=True, scope="module")
def _setup(auth_client, test_engine):
    global CLIENT, ENGINE
    CLIENT, ENGINE = auth_client, test_engine
    yield
    CLIENT.put("/api/settings/tax-timezone", json={"timezone": "UTC", "chosen": True})


@pytest.fixture(autouse=True)
def _clean():
    CLIENT.delete("/api/transactions/delete_all?confirm=DELETE")
    set_tz("UTC")
    yield
    CLIENT.delete("/api/transactions/delete_all?confirm=DELETE")


def set_tz(name: str) -> None:
    r = CLIENT.put("/api/settings/tax-timezone", json={"timezone": name, "chosen": True})
    assert r.status_code == 200, r.text


def post(**transaction) -> dict:
    r = CLIENT.post("/api/transactions", json=transaction)
    assert r.status_code == 200, r.text
    return r.json()


def deposit_acquired_the_30th() -> dict:
    """As the form saves it: the date as typed."""
    return post(type="Deposit", timestamp="2012-06-01T10:00:00Z", from_account_id=EXTERNAL, to_account_id=EXCHANGE_BTC,
                amount="0.1", source="MyBTC", cost_basis_usd="5", acquired_at="2011-12-30")


def sold_on(day: date, zone: str) -> dict:
    """The Form 8949 row of a sale of those coins at noon on `day` in the tax timezone `zone`."""
    noon = local_noon_utc(day, ZoneInfo(zone)).isoformat()
    post(type="Sell", timestamp=noon, from_account_id=EXCHANGE_BTC, to_account_id=EXCHANGE_USD,
         amount="0.1", gross_proceeds_usd="100.00")
    db = sessionmaker(bind=ENGINE)()
    try:
        report = build_form_8949_and_schedule_d(day.year, db)
    finally:
        db.close()
    [row] = report["short_term"] + report["long_term"]
    return row


@pytest.mark.parametrize("zone", LEFT_IT_OUT)
def test_no_moment_is_on_the_30th_there(zone):
    """Why it can't be read as the 30th without a lot's own calendar date."""
    tz, minute = ZoneInfo(zone), datetime(2011, 12, 28, tzinfo=timezone.utc)
    days = set()
    while minute < datetime(2012, 1, 2, tzinfo=timezone.utc):
        days.add(local_date(minute, tz))
        minute += timedelta(minutes=1)
    assert THE_30TH not in days and {date(2011, 12, 29), THE_31ST} <= days
    assert local_noon_utc(THE_30TH, tz) == local_noon_utc(THE_31ST, tz)  # one moment for both


@pytest.mark.parametrize("zone", LEFT_IT_OUT)
def test_the_imports_store_the_31st_there(zone):
    tz = ZoneInfo(zone)
    [prepared] = validate_rows([EntryRow(**ENTRY)], tz)
    assert prepared.result.errors == []
    assert prepared.tx_data["acquired_at"] == THE_31ST  # the AI connector's import
    assert csv_import._optional_acquired_at({"acquired_at": "2011-12-30", "source": "MyBTC"}, 1, tz) == THE_31ST


@pytest.mark.parametrize("zone", KEPT_IT)
def test_the_imports_store_the_30th_everywhere_else(zone):
    tz = ZoneInfo(zone)
    [prepared] = validate_rows([EntryRow(**ENTRY)], tz)
    assert prepared.result.errors == []
    assert prepared.tx_data["acquired_at"] == THE_30TH
    assert csv_import._optional_acquired_at({"acquired_at": "2011-12-30", "source": "MyBTC"}, 1, tz) == THE_30TH


@pytest.mark.parametrize("zone", LEFT_IT_OUT)
def test_a_deposit_that_keeps_the_30th_is_still_counted_from_the_31st_there(zone):
    """Held a year on 31 December 2012 (a month's last day), so a sale that day is short-term."""
    set_tz(zone)
    assert deposit_acquired_the_30th()["acquired_at"] == "2011-12-30"
    row = sold_on(date(2012, 12, 31), zone)
    assert (row["date_acquired"], row["holding_period"]) == ("12/31/2011", "SHORT")


@pytest.mark.parametrize("zone", LEFT_IT_OUT)
def test_it_is_long_term_from_the_next_day_there(zone):
    set_tz(zone)
    deposit_acquired_the_30th()
    row = sold_on(date(2013, 1, 1), zone)
    assert (row["date_acquired"], row["holding_period"]) == ("12/31/2011", "LONG")


@pytest.mark.parametrize("zone", KEPT_IT)
def test_everywhere_else_it_is_counted_from_the_30th(zone):
    """Held a year on 30 December 2012, so a sale on the 31st is long-term."""
    set_tz(zone)
    deposit_acquired_the_30th()
    row = sold_on(date(2012, 12, 31), zone)
    assert (row["date_acquired"], row["holding_period"]) == ("12/30/2011", "LONG")
