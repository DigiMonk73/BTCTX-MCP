"""
#1173: Exchange and River import preview with a year 0001 or 9999 date that
fits UTC without overflow, but overflows Python's datetime year range once
converted to the ledger's tax timezone (e.g. 0001-01-01 00:00 UTC under
America/Chicago, or 9999-12-31 23:59 UTC under Europe/Berlin).

`past_years.years_dated_before` must skip moments that raise `DateOutOfRange`
(matching `past_years.Write.earliest_year`, `Write.coins_chosen`,
`moves_coins_before_own`, and `past_year_writes.Rows.earliest_year`) so the
preview still returns HTTP 200 with valid rows and their past years, while
execute still refuses the out-of-range rows cleanly (and pads 4-digit years
in `_csv_row` on Linux too).

All fixture rows are synthetic.
"""

from datetime import datetime, timedelta, timezone
from decimal import Decimal
import io
import json

import pytest

from backend.routers.river_import import _autofill_fmv_basis, _csv_row
from backend.schemas.river_import import RiverExecuteRow
from backend.services import entry_import, hourly_prices, past_years, tax_time
from backend.services.account import FIXED_BOOK
from backend.services.river_import import RiverProposal
from backend.tests.conftest import stub_daily_prices

UTC = timezone.utc
OWN_MAPPING = {
    "name": "Example Exchange",
    "columns": {"date": "When", "kind": "Type", "btc": "Coins", "usd": "Dollars"},
    "kinds": {"Bought": "buy"},
    "zone": "UTC",
}
RIVER_HEADER = (
    "Date,Sent Amount,Sent Currency,Received Amount,Received Currency,"
    "Fee Amount,Fee Currency,Tag"
)
EXECUTE_KEYS = (
    "row_number", "date", "type", "amount", "from_account", "to_account",
    "cost_basis_usd", "proceeds_usd", "fee_amount", "fee_currency",
    "source", "purpose",
)


@pytest.fixture(autouse=True)
def _no_network(monkeypatch):
    stub_daily_prices(monkeypatch, lambda day: 100000.0)


@pytest.fixture
def tax_tz(emptied_ledger, monkeypatch):
    """Set the ledger's tax timezone and pin current_tax_year to 2026 so
    2025 rows appear in past_years_dated, restoring UTC on teardown."""
    def _configure(zone_name: str, this_year: int = 2026) -> None:
        monkeypatch.setattr(tax_time, "current_tax_year", lambda _tz: this_year)
        r = emptied_ledger.put("/api/settings/tax-timezone", json={"timezone": zone_name})
        assert r.status_code == 200, r.text

    yield _configure
    r = emptied_ledger.put("/api/settings/tax-timezone", json={"timezone": "UTC"})
    assert r.status_code == 200, r.text


def _preview_exchange(client, csv_text: str, **form_data) -> dict:
    r = client.post(
        "/api/import/exchange/preview",
        data=form_data,
        files={"file": ("exchange.csv", io.BytesIO(csv_text.encode("utf-8")), "text/csv")},
    )
    assert r.status_code == 200, f"exchange preview failed ({r.status_code}): {r.text}"
    return r.json()


def _preview_river(client, rows: list[str], via_exchange: bool = False) -> dict:
    url = "/api/import/exchange/preview" if via_exchange else "/api/import/river/preview"
    data = {"mapping_id": "river"} if via_exchange else {}
    csv_text = "\n".join([RIVER_HEADER, *rows]) + "\n"
    r = client.post(url, data=data, files={"file": ("river.csv", io.BytesIO(csv_text.encode("utf-8")), "text/csv")})
    assert r.status_code == 200, f"{url} failed ({r.status_code}): {r.text}"
    return r.json()


# 1. Unit tests for past_years.years_dated_before

@pytest.mark.parametrize("zone_name, bad_moment", [
    ("America/Chicago", datetime(1, 1, 1, 0, 0, tzinfo=UTC)),
    ("Europe/Berlin", datetime(9999, 12, 31, 23, 59, tzinfo=UTC)),
])
def test_years_dated_before_skips_tax_timezone_overflow_and_keeps_valid_past_years(
    test_db, tax_year, zone_name, bad_moment,
):
    tax_year(2026)
    tax_time.set_tax_timezone(test_db, zone_name)
    test_db.commit()
    try:
        valid_2025_a = datetime(2025, 4, 1, 10, 0, tzinfo=UTC)
        valid_2025_b = datetime(2025, 9, 15, 10, 0, tzinfo=UTC)
        valid_2024 = datetime(2024, 6, 1, 10, 0, tzinfo=UTC)
        valid_current = datetime(2026, 4, 1, 10, 0, tzinfo=UTC)

        assert past_years.years_dated_before(test_db, [bad_moment]) == []
        assert past_years.years_dated_before(test_db, [bad_moment, valid_2024]) == [2024]
        assert past_years.years_dated_before(
            test_db, [valid_2025_a, bad_moment, valid_2024, valid_2025_b, valid_current],
        ) == [2024, 2025]
    finally:
        tax_time.set_tax_timezone(test_db, "UTC")
        test_db.commit()


def test_years_dated_before_still_uses_tax_timezone_for_normal_year_boundaries(test_db, tax_year):
    tax_year(2026)
    dec31_late_utc = datetime(2024, 12, 31, 23, 30, tzinfo=UTC)
    try:
        tax_time.set_tax_timezone(test_db, "America/Chicago")
        test_db.commit()
        assert past_years.years_dated_before(test_db, [dec31_late_utc]) == [2024]

        tax_time.set_tax_timezone(test_db, "Europe/Berlin")
        test_db.commit()
        assert past_years.years_dated_before(test_db, [dec31_late_utc]) == [2025]
    finally:
        tax_time.set_tax_timezone(test_db, "UTC")
        test_db.commit()


# 2. Live preview tests across own mapping, River, and ready-made exchange readers

@pytest.mark.parametrize("zone_name, bad_date, expected_fragment", [
    ("America/Chicago", "0001-01-01 00:00", "before Bitcoin existed"),
    ("Europe/Berlin", "9999-12-31 23:59", "future"),
])
def test_own_mapping_preview_succeeds_when_edge_date_overflows_tax_timezone(
    emptied_ledger, tax_tz, zone_name, bad_date, expected_fragment,
):
    tax_tz(zone_name)
    csv_text = (
        "When,Type,Coins,Dollars\n"
        "2025-04-01 10:00,Bought,0.01000000,1000.00\n"
        f"{bad_date},Bought,0.01000000,1000.00\n"
        "2024-04-02 10:00,Bought,0.01000000,1000.00\n"
    )
    body = _preview_exchange(emptied_ledger, csv_text, mapping=json.dumps(OWN_MAPPING))
    assert body["success"] is True
    assert [p["row_number"] for p in body["proposals"]] == [2, 4]
    assert len(body["warnings"]) == 1
    assert body["warnings"][0]["row_number"] == 3
    assert expected_fragment in body["warnings"][0]["message"]
    assert body["past_years_dated"] == [2024, 2025]


@pytest.mark.parametrize("via_exchange", [False, True])
@pytest.mark.parametrize("zone_name, bad_date, expected_fragment", [
    ("America/Chicago", "0001-01-01 00:00:00", "before Bitcoin existed"),
    ("Europe/Berlin", "9999-12-31 23:59:00", "future"),
])
def test_river_preview_succeeds_when_edge_date_overflows_tax_timezone(
    emptied_ledger, tax_tz, zone_name, bad_date, expected_fragment, via_exchange,
):
    tax_tz(zone_name)
    body = _preview_river(
        emptied_ledger,
        [
            "2025-04-01 10:00:00,100.00,USD,0.00100000,BTC,,,Buy",
            f"{bad_date},100.00,USD,0.00100000,BTC,,,Buy",
            "2024-04-02 10:00:00,100.00,USD,0.00100000,BTC,,,Buy",
        ],
        via_exchange=via_exchange,
    )
    assert body["success"] is True
    assert [p["row_number"] for p in body["proposals"]] == [2, 4]
    assert len(body["warnings"]) == 1
    assert body["warnings"][0]["row_number"] == 3
    assert expected_fragment in body["warnings"][0]["message"]
    assert body["past_years_dated"] == [2024, 2025]


@pytest.mark.parametrize("zone_name, bad_date, expected_fragment", [
    ("America/Chicago", "0001-01-01 00:00:00", "before Bitcoin existed"),
    ("Europe/Berlin", "9999-12-31 23:59:00", "future"),
])
def test_river_payout_preview_succeeds_when_edge_date_overflows_tax_timezone(
    emptied_ledger, tax_tz, zone_name, bad_date, expected_fragment,
):
    """Impossible-date payouts are skipped before _autofill_fmv_basis (#1217)."""
    tax_tz(zone_name)
    body = _preview_river(
        emptied_ledger,
        [
            f"{bad_date},,,0.00002000,BTC,,,Interest",
            "2025-04-01 10:00:00,100.00,USD,0.00100000,BTC,,,Buy",
        ],
    )
    assert body["success"] is True
    assert [p["row_number"] for p in body["proposals"]] == [3]
    assert len(body["warnings"]) == 1
    assert body["warnings"][0]["row_number"] == 2
    assert expected_fragment in body["warnings"][0]["message"]
    assert body["past_years_dated"] == [2025]


READY_MADE_EDGE_FILES = [
    (
        "coinbase",
        "Timestamp,Transaction Type,Asset,Quantity Transacted,Spot Price Currency,Spot Price at Transaction,"
        "Subtotal,Total (inclusive of fees and/or spread),Fees and/or Spread,Notes\n"
        "{bad}Z,Buy,BTC,0.001,USD,100000,100.00,101.00,1.00,\n"
        "2025-04-01T10:00:00Z,Buy,BTC,0.001,USD,100000,100.00,101.00,1.00,\n",
    ),
    (
        "strike",
        "Reference,Date & Time (UTC),Transaction Type,Amount USD,Fee USD,Amount BTC,Fee BTC,Status\n"
        "r1,{bad},Purchase,-100.00,0.00,0.001,0,Completed\n"
        "r2,2025-04-01 10:00:00,Purchase,-100.00,0.00,0.001,0,Completed\n",
    ),
    (
        "swan",
        "Date,Event,Unit Count,Transaction USD,Fee USD,Asset Type,Status,Transaction ID\n"
        "{bad},Purchase,0.001,100.00,1.00,BTC,Settled,t1\n"
        "2025-04-01 10:00:00,Purchase,0.001,100.00,1.00,BTC,Settled,t2\n",
    ),
    (
        "kraken",
        "txid,refid,time,type,subtype,aclass,asset,amount,fee,balance\n"
        "tx1,ref1,{bad},trade,,currency,ZUSD,-100.00,1.00,0\n"
        "tx2,ref1,{bad},trade,,currency,XXBT,0.001,0,0.001\n"
        "tx3,ref2,2025-04-01 10:00:00,trade,,currency,ZUSD,-100.00,1.00,0\n"
        "tx4,ref2,2025-04-01 10:00:00,trade,,currency,XXBT,0.001,0,0.002\n",
    ),
    (
        "cash-app",
        "Transaction ID,Date,Transaction Type,Currency,Amount,Fee,Net Amount,Asset Type,Asset Price,Asset Amount\n"
        "c1,{bad} UTC,Bitcoin Buy,USD,-$100.00,-$1.00,-$101.00,BTC,$100000.00,0.001 BTC\n"
        "c2,2025-04-01 10:00:00 UTC,Bitcoin Buy,USD,-$100.00,-$1.00,-$101.00,BTC,$100000.00,0.001 BTC\n",
    ),
]


@pytest.mark.parametrize("mapping_id, template", READY_MADE_EDGE_FILES, ids=[m for m, _ in READY_MADE_EDGE_FILES])
@pytest.mark.parametrize("zone_name, bad_date, expected_fragment", [
    ("America/Chicago", "0001-01-01 00:00:00", "before Bitcoin existed"),
    ("Europe/Berlin", "9999-12-31 23:59:00", "future"),
])
def test_ready_made_exchange_previews_succeed_when_edge_date_overflows_tax_timezone(
    emptied_ledger, tax_tz, mapping_id, template, zone_name, bad_date, expected_fragment,
):
    tax_tz(zone_name)
    bad = bad_date.replace(" ", "T") if mapping_id == "coinbase" else bad_date
    body = _preview_exchange(emptied_ledger, template.format(bad=bad), mapping_id=mapping_id)
    assert body["success"] is True
    assert len(body["proposals"]) == 1
    assert len(body["warnings"]) == 1
    assert expected_fragment in body["warnings"][0]["message"]
    assert body["past_years_dated"] == [2025]


# 3. Execute refuses out-of-range dates cleanly, with 4-digit year padding on all platforms

class _LinuxYearDatetime(datetime):
    """Simulates glibc strftime('%Y') omitting leading zeros before year 1000."""

    def strftime(self, fmt: str) -> str:
        return super().strftime(fmt.replace("%Y", str(self.year)))

    def __format__(self, fmt: str) -> str:
        return self.strftime(fmt) if fmt else str(self)


@pytest.mark.parametrize("ts, expected", [
    (_LinuxYearDatetime(1, 1, 1, 0, 0, 0, tzinfo=UTC), "0001-01-01T00:00:00+0000"),
    (_LinuxYearDatetime(1, 1, 1, 0, 0, 0), "0001-01-01T00:00:00Z"),
    (_LinuxYearDatetime(99, 5, 6, 7, 8, 9, tzinfo=UTC), "0099-05-06T07:08:09+0000"),
    (datetime(2025, 4, 1, 10, 30, 45, tzinfo=timezone(timedelta(hours=-5))), "2025-04-01T10:30:45-0500"),
    (datetime(2025, 4, 1, 10, 30, 45, tzinfo=timezone(timedelta(hours=5, minutes=30))), "2025-04-01T10:30:45+0530"),
    (datetime(9999, 12, 31, 23, 59, 0, tzinfo=UTC), "9999-12-31T23:59:00+0000"),
])
def test_csv_row_zero_pads_four_digit_year(ts, expected):
    row = RiverExecuteRow.model_construct(
        row_number=2,
        date=ts,
        type="Buy",
        amount=Decimal("0.001"),
        from_account="Bank",
        to_account="Exchange BTC",
        cost_basis_usd=Decimal("100.00"),
    )
    assert _csv_row(row, FIXED_BOOK)["date"] == expected


def test_autofill_fmv_warning_zero_pads_four_digit_year(test_db, monkeypatch):
    """#1217 item 1: River payout price-lookup warning pads years before 1000 on Linux."""
    monkeypatch.setattr(hourly_prices, "price_at", lambda _db, _ts: (_ for _ in ()).throw(RuntimeError("offline")))
    proposal = RiverProposal(
        row_number=2,
        timestamp=_LinuxYearDatetime(1, 1, 1, 0, 30, 0, tzinfo=UTC),
        river_tag="Interest",
        type="Deposit",
        from_account_id=99,
        to_account_id=4,
        amount=Decimal("0.00002000"),
        source="Interest",
    )
    warnings = []
    _autofill_fmv_basis([proposal], warnings, test_db)
    assert len(warnings) == 1
    assert "0001-01-01 00:00 UTC" in warnings[0].message
    assert " 1-01-01 " not in warnings[0].message


@pytest.mark.parametrize("raw, expected", [
    ("0001-01-01T00:00:00Z", "0001-01-01T00:00:00Z"),
    ("0099-05-06T07:08:09+02:00", "0099-05-06T05:08:09Z"),
    ("2025-04-01T10:30:45-05:00", "2025-04-01T15:30:45Z"),
])
def test_entry_import_normalize_date_zero_pads_four_digit_year(monkeypatch, raw, expected):
    """#1217 item 1: entry_import._normalize_date pads years before 1000 on Linux."""
    monkeypatch.setattr(entry_import, "datetime", _LinuxYearDatetime)
    assert entry_import._normalize_date(raw, UTC) == expected


@pytest.mark.parametrize("ts, expected", [
    (_LinuxYearDatetime(1, 1, 1, 0, 0, 0, tzinfo=UTC), "0001-01-01T00:00:00Z"),
    (_LinuxYearDatetime(99, 5, 6, 7, 8, 9, tzinfo=timezone(timedelta(hours=2))), "0099-05-06T05:08:09Z"),
    (datetime(2025, 4, 1, 10, 30, 45, tzinfo=timezone(timedelta(hours=-5))), "2025-04-01T15:30:45Z"),
])
def test_entry_import_normalized_view_zero_pads_four_digit_year(ts, expected):
    """#1217 item 1: entry_import.normalized_view pads years before 1000 on Linux."""
    tx_data = {
        "timestamp": ts,
        "type": "Buy",
        "amount": Decimal("0.001"),
        "from_account_id": 1,
        "to_account_id": 4,
    }
    assert entry_import.normalized_view(tx_data, FIXED_BOOK)["date"] == expected


@pytest.mark.parametrize("zone_name, bad_date, bad_iso, expected_fragment", [
    ("America/Chicago", "0001-01-01 00:00:00", "0001-01-01T00:00:00Z", "before Bitcoin existed"),
    ("Europe/Berlin", "9999-12-31 23:59:00", "9999-12-31T23:59:00Z", "future"),
])
def test_execute_still_refuses_year_0001_and_9999_rows_cleanly(
    emptied_ledger, tax_tz, zone_name, bad_date, bad_iso, expected_fragment,
):
    tax_tz(zone_name)
    body = _preview_river(
        emptied_ledger,
        [
            f"{bad_date},100.00,USD,0.00100000,BTC,,,Buy",
            "2025-04-01 10:00:00,100.00,USD,0.00100000,BTC,,,Buy",
        ],
    )
    valid_rows = [{k: p[k] for k in EXECUTE_KEYS} for p in body["proposals"]]
    assert len(valid_rows) == 1
    bad_row = {
        "row_number": 2,
        "date": bad_iso,
        "type": "Buy",
        "amount": "0.00100000",
        "from_account": "Bank",
        "to_account": "Exchange BTC",
        "cost_basis_usd": "100.00",
    }

    # Sending the out-of-range row directly to execute refuses the whole batch cleanly.
    r = emptied_ledger.post("/api/import/river/execute", json={"rows": [bad_row, *valid_rows]})
    assert r.status_code == 400
    assert expected_fragment in r.json()["detail"]
    assert "Invalid date" not in r.json()["detail"]
    assert emptied_ledger.get("/api/transactions").json() == []

    # Executing the preview's own proposals proceeds through the past-year confirmation.
    r2 = emptied_ledger.post("/api/import/river/execute", json={"rows": valid_rows})
    assert r2.status_code == 409, r2.text
    assert r2.json()["years"] == [2025]
    r3 = emptied_ledger.post(
        "/api/import/river/execute",
        params={"confirm": r2.json()["confirm"]},
        json={"rows": valid_rows},
    )
    assert r3.status_code == 200, r3.text
    assert r3.json()["imported_count"] == 1
    assert len(emptied_ledger.get("/api/transactions").json()) == 1
