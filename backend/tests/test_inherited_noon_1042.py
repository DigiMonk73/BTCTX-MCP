"""
backend/tests/test_inherited_noon_1042.py

An inherited deposit left without a typed value is valued at the price of
noon on the date of death in the tax timezone (#1042, the owner's "Yes,
midday", 2026-12-01): the opening price of that hour, as every other date
without a time is read. Before, it took the date of death's 00:00 UTC
price, which west of UTC is the evening before the date of death (7 pm the
day before in New York): IRC §1014(a)(1) asks for the value "at the date of
the decedent's death".

Where BitcoinTX has no hourly price for that noon, the date of death's
00:00 UTC price stands in, as before. A value already saved stays as it is:
it is priced the new way only when it is saved new, or when an edit prices
it again as before (its date of death, amount or account). A typed value
is never touched.
"""

from datetime import date, datetime, timezone
from decimal import Decimal

import pytest
from sqlalchemy.orm import sessionmaker

from backend.models.btc_price import BtcPriceHourly
from backend.services.hourly_prices import hour_of
from backend.tests.conftest import stub_daily_prices

WALLET, EXTERNAL = 2, 99
DEATH = "2025-02-28"
# A different price each UTC day at 00:00, so the day a value was priced on shows
DAYS = {date(2025, 2, 27): 70000, date(2025, 2, 28): 80000, date(2025, 3, 1): 90000}


def utc(text: str) -> datetime:
    return datetime.fromisoformat(text).replace(tzinfo=timezone.utc)


@pytest.fixture
def ledger(auth_client, test_engine, monkeypatch):
    """An empty ledger with a price for each day and, from `hours`, for the hours a test names."""
    stub_daily_prices(monkeypatch, lambda day: DAYS.get(day, 50000))
    auth_client.delete("/api/transactions/delete_all?confirm=DELETE")

    def in_zone(zone: str, hours: dict[str, int] | None = None):
        r = auth_client.put("/api/settings/tax-timezone", json={"timezone": zone, "chosen": True})
        assert r.status_code == 200, r.text
        with sessionmaker(bind=test_engine)() as db:
            for when, usd in (hours or {}).items():
                db.add(BtcPriceHourly(hour=hour_of(utc(when)), usd=Decimal(usd), source="bitstamp"))
            db.commit()
        return auth_client

    yield in_zone
    auth_client.delete("/api/transactions/delete_all?confirm=DELETE")
    assert auth_client.put("/api/settings/tax-timezone", json={"timezone": "UTC", "chosen": True}).status_code == 200


def inherit(client, death=DEATH, amount="0.5", basis=None) -> dict:
    r = client.post("/api/transactions", json=dict(
        type="Deposit", timestamp="2025-06-01T12:00:00Z", from_account_id=EXTERNAL, to_account_id=WALLET,
        amount=amount, source="Inherited", acquired_at=death, cost_basis_usd=basis))
    assert r.status_code == 200, r.text
    return r.json()


def priced(tx: dict) -> tuple:
    used = tx["price_used"] or {}
    return tx["cost_basis_usd"], tx["cost_basis_from_price"], tx["price_moment"], used.get("at")


def test_in_new_york_it_is_noons_price_not_the_evening_befores(ledger):
    # 00:00 UTC on the 28th is 7 pm on the 27th in New York: $80,000. Noon there on the 28th is 17:00 UTC
    client = ledger("America/New_York", {"2025-02-28T17:00": 84000, "2025-02-28T00:00": 80000,
                                         "2025-02-28T12:00": 81000})
    assert priced(inherit(client)) == ("42000.00", True, "hour", "2025-02-28T17:00:00Z")


@pytest.mark.parametrize("zone, noon, decoys", [
    ("UTC", "2025-02-28T12:00", ["2025-02-28T00:00", "2025-02-28T17:00"]),
    ("Asia/Tokyo", "2025-02-28T03:00", ["2025-02-28T12:00", "2025-02-27T03:00"]),
    # 13 hours ahead in February: noon on the 28th is still the 27th in UTC
    ("Pacific/Auckland", "2025-02-27T23:00", ["2025-02-28T12:00", "2025-02-28T23:00", "2025-02-28T00:00"]),
    # 12 hours behind: noon on the 28th is 00:00 UTC on 1 March
    ("Etc/GMT+12", "2025-03-01T00:00", ["2025-02-28T12:00", "2025-02-28T00:00"]),
    ("America/Los_Angeles", "2025-02-28T20:00", ["2025-02-28T00:00", "2025-02-28T12:00"]),
])
def test_noon_is_the_tax_timezones_on_the_date_of_death(ledger, zone, noon, decoys):
    client = ledger(zone, {noon: 84000, **{hour: 61000 for hour in decoys}})
    deposit = inherit(client)
    assert priced(deposit) == ("42000.00", True, "hour", f"{noon}:00Z")
    assert deposit["acquired_at"] == DEATH  # the date of death stays the one entered


def test_in_summer_noon_follows_the_clocks(ledger):
    # Daylight time: noon in New York on 1 July is 16:00 UTC, an hour earlier than in winter
    client = ledger("America/New_York", {"2024-07-01T16:00": 84000, "2024-07-01T17:00": 61000})
    assert priced(inherit(client, death="2024-07-01")) == ("42000.00", True, "hour", "2024-07-01T16:00:00Z")


@pytest.mark.parametrize("zone", ["America/New_York", "UTC", "Pacific/Auckland", "Etc/GMT+12"])
def test_without_an_hourly_price_it_is_the_date_of_deaths_day_price_as_before(ledger, zone):
    # No hour stored: the 28th's own 00:00 UTC price ($80,000), never the 27th's or 1 March's
    deposit = inherit(ledger(zone))
    assert priced(deposit) == ("40000.00", True, "day", "2025-02-28T00:00:00Z")


def test_a_typed_value_is_kept(ledger):
    client = ledger("America/New_York", {"2025-02-28T17:00": 84000})
    deposit = inherit(client, basis="41234.56")
    assert (deposit["cost_basis_usd"], deposit["cost_basis_from_price"]) == ("41234.56", False)


def test_a_saved_value_stays_until_an_edit_prices_it_again(ledger, test_engine):
    client = ledger("America/New_York")
    saved = inherit(client)  # as saved before 2.0.4: no hour, the day's price
    assert priced(saved) == ("40000.00", True, "day", "2025-02-28T00:00:00Z")
    with sessionmaker(bind=test_engine)() as db:  # the hourly prices are here now
        db.add(BtcPriceHourly(hour=hour_of(utc("2025-02-28T17:00")), usd=Decimal(84000), source="bitstamp"))
        db.add(BtcPriceHourly(hour=hour_of(utc("2025-03-01T17:00")), usd=Decimal(88000), source="bitstamp"))
        db.commit()
    assert client.post("/api/transactions/recalculate").status_code == 200
    same = client.get(f"/api/transactions/{saved['id']}").json()
    assert priced(same) == ("40000.00", True, "day", "2025-02-28T00:00:00Z")  # a recalculation never prices again
    # An edit of something else keeps it: the deposit's own date isn't when it was valued
    later = client.put(f"/api/transactions/{saved['id']}", json={"timestamp": "2025-07-01T12:00:00Z"}).json()
    assert priced(later) == ("40000.00", True, "day", "2025-02-28T00:00:00Z")
    # The date of death moved: priced again, the new way
    moved = client.put(f"/api/transactions/{saved['id']}", json={"acquired_at": "2025-03-01"}).json()
    assert priced(moved) == ("44000.00", True, "hour", "2025-03-01T17:00:00Z")
    # And the amount: again at noon on the date of death
    more = client.put(f"/api/transactions/{saved['id']}", json={"amount": "1"}).json()
    assert priced(more) == ("88000.00", True, "hour", "2025-03-01T17:00:00Z")


def test_the_ai_import_previews_and_saves_noons_price(ledger):
    client = ledger("America/New_York", {"2025-02-28T17:00": 84000})
    row = {"date": "2025-06-01T12:00:00Z", "type": "Deposit", "amount": "0.5", "from_account": "External",
           "to_account": "Wallet", "source": "Inherited", "acquired_at": DEATH}
    result = client.post("/api/import/entries/preview", json={"rows": [row]}).json()["results"][0]
    assert result["status"] == "ready", result
    assert result["autofilled_fields"] == ["cost_basis_usd"]
    assert result["simulated"]["cost_basis_usd"] == "42000.00"
    added = client.post("/api/import/entries/execute", json={"rows": [row]})
    assert added.status_code == 200, added.text
    deposit = next(t for t in client.get("/api/transactions").json() if t["type"] == "Deposit")
    assert priced(deposit) == ("42000.00", True, "hour", "2025-02-28T17:00:00Z")


def test_the_ai_import_without_an_hourly_price_previews_the_days(ledger):
    client = ledger("Pacific/Auckland")
    row = {"date": "2025-06-01T12:00:00Z", "type": "Deposit", "amount": "0.5", "from_account": "External",
           "to_account": "Wallet", "source": "Inherited", "acquired_at": DEATH}
    result = client.post("/api/import/entries/preview", json={"rows": [row]}).json()["results"][0]
    assert (result["status"], result["simulated"]["cost_basis_usd"]) == ("ready", "40000.00"), result


def test_a_csv_row_left_blank_takes_noons_price(ledger):
    client = ledger("America/New_York", {"2025-02-28T17:00": 84000})
    header = client.get("/api/import/template").text.splitlines()[0]
    row = dict.fromkeys(header.split(","), "")
    row.update(date="2025-06-01T12:00:00Z", type="Deposit", amount="0.5", from_account="External",
               to_account="Wallet", source="Inherited", acquired_at=DEATH)
    body = header + "\n" + ",".join(row[name] for name in header.split(",")) + "\n"
    r = client.post("/api/import/execute", files={"file": ("l.csv", body.encode(), "text/csv")})
    assert r.status_code == 200, r.text
    deposit = next(t for t in client.get("/api/transactions").json() if t["type"] == "Deposit")
    assert priced(deposit) == ("42000.00", True, "hour", "2025-02-28T17:00:00Z")
