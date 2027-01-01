"""
#1217 item 2: Exchange and River import previews warn on rows with impossible
dates (before Bitcoin existed on 3 January 2009, or more than a day in the
future — matching execute's `transaction.timestamp_problem`), skip them so they
do not become proposals or appear in `past_years_dated`, and keep them from
skewing River's `covered_buys` or `_recurring_outlays` funding defaults or
triggering spurious payout FMV lookups. Import execution still refuses those
dates directly with HTTP 400.

All fixture rows are synthetic.
"""

from datetime import datetime, timedelta, timezone
from decimal import Decimal
import io
import json

import pytest

from backend.services import hourly_prices, tax_time
from backend.services.river_import import BUY, RECEIVE, SELL, SEND, FileRow, adapt_rows
from backend.tests.conftest import stub_daily_prices

pytestmark = pytest.mark.usefixtures("emptied_ledger")

UTC = timezone.utc
RIVER_HEADER = (
    "Date,Sent Amount,Sent Currency,Received Amount,Received Currency,"
    "Fee Amount,Fee Currency,Tag"
)
OWN_MAPPING = {
    "name": "Example Exchange",
    "columns": {"date": "When", "kind": "Type", "btc": "Coins", "usd": "Dollars"},
    "kinds": {"Bought": "buy", "Sold": "sell"},
    "zone": "UTC",
}
EXECUTE_KEYS = (
    "row_number", "date", "type", "amount", "from_account", "to_account",
    "cost_basis_usd", "proceeds_usd", "fee_amount", "fee_currency",
    "source", "purpose",
)
BEFORE_MSG = "The date is before Bitcoin existed (3 January 2009) — skipped."
FUTURE_MSG = "The date is in the future — skipped."


@pytest.fixture(autouse=True)
def _no_network(monkeypatch):
    stub_daily_prices(monkeypatch, lambda day: 100000.0)


def _preview_river(client, rows: list[str], via_exchange: bool = False) -> dict:
    url = "/api/import/exchange/preview" if via_exchange else "/api/import/river/preview"
    data = {"mapping_id": "river"} if via_exchange else {}
    content = ("\n".join([RIVER_HEADER, *rows]) + "\n").encode("utf-8")
    r = client.post(url, data=data, files={"file": ("river.csv", io.BytesIO(content), "text/csv")})
    assert r.status_code == 200, f"{url} failed ({r.status_code}): {r.text}"
    return r.json()


def _preview_exchange(client, csv_text: str, **form_data) -> dict:
    r = client.post(
        "/api/import/exchange/preview",
        data=form_data,
        files={"file": ("exchange.csv", io.BytesIO(csv_text.encode("utf-8")), "text/csv")},
    )
    assert r.status_code == 200, f"exchange preview failed ({r.status_code}): {r.text}"
    return r.json()


# 1. River direct and via exchange preview: all row kinds, pre-2009 and future

@pytest.mark.parametrize("via_exchange", [False, True])
@pytest.mark.parametrize("bad_date, expected_msg", [
    ("0001-01-01 00:00:00", BEFORE_MSG),
    ("2008-12-31 23:59:59", BEFORE_MSG),
    ("2009-01-02 23:59:59", BEFORE_MSG),
    ("2099-01-01 00:00:00", FUTURE_MSG),
    ("9999-12-31 23:59:00", FUTURE_MSG),
])
@pytest.mark.parametrize("row_tail", [
    "100.00,USD,0.00100000,BTC,1.00,USD,Buy",
    "100.00,USD,0.00100000,BTC,0.0001,BTC,Buy",   # mismatched fee currency: no second warning
    "0.00100000,BTC,100.00,USD,1.00,USD,Sell",
    ",,0.00002000,BTC,,,Interest",
    ",,0.00002000,BTC,,,Income",
    ",,0.00002000,BTC,,,Mining",
    "0.00100000,BTC,,,0.00001000,BTC,",            # send
    "0.00100000,BTC,,,0.00001000,BTC,Withdrawal",  # auto-withdrawal
    ",,0.00100000,BTC,,,",                         # receive: no OLDEST_FROM_THE_WALLET warning
])
def test_river_impossible_dates_are_skipped_with_warning_across_all_row_kinds(
    auth_client, via_exchange, bad_date, expected_msg, row_tail,
):
    csv_row = f"{bad_date},{row_tail}"
    data = _preview_river(auth_client, [csv_row], via_exchange=via_exchange)
    assert data["success"] is True
    assert data["total_rows"] == 1
    assert data["new_count"] == 0
    assert data["proposals"] == []
    assert data["errors"] == []
    assert data["past_years_dated"] == []
    assert len(data["warnings"]) == 1
    warn = data["warnings"][0]
    assert warn["row_number"] == 2
    assert warn["column"] == "Date"
    assert warn["severity"] == "warning"
    assert warn["message"] == expected_msg


def test_skipped_impossible_date_payout_does_not_attempt_fmv_price_lookup(auth_client, monkeypatch):
    """Skipping an impossible-date payout before _autofill_fmv_basis avoids both
    price lookups and a misleading 'Could not fetch the BTC price' warning."""
    calls = []

    def _boom(_db, ts):
        calls.append(ts)
        raise RuntimeError("offline")

    monkeypatch.setattr(hourly_prices, "price_at", _boom)
    data = _preview_river(auth_client, [
        "0001-01-01 00:00:00,,,0.00002000,BTC,,,Interest",
        "2099-01-01 00:00:00,,,0.00002000,BTC,,,Mining",
    ])
    assert calls == []
    assert data["proposals"] == []
    assert [(w["row_number"], w["message"]) for w in data["warnings"]] == [
        (2, BEFORE_MSG),
        (3, FUTURE_MSG),
    ]


# 2. Exact boundary dates (Bitcoin genesis and the 1-day future leeway)

def test_genesis_and_near_future_boundaries_match_execute(auth_client):
    now_utc = datetime.now(UTC)
    within_leeway = (now_utc + timedelta(hours=12)).strftime("%Y-%m-%d %H:%M:%S")
    past_leeway = (now_utc + timedelta(days=2)).strftime("%Y-%m-%d %H:%M:%S")

    data = _preview_river(auth_client, [
        "2009-01-02 23:59:59,100.00,USD,0.00100000,BTC,,,Buy",  # row 2: 1s before genesis -> skipped
        "2009-01-03 00:00:00,100.00,USD,0.00100000,BTC,,,Buy",  # row 3: exact genesis -> kept
        f"{within_leeway},100.00,USD,0.00100000,BTC,,,Buy",     # row 4: within 1-day leeway -> kept
        f"{past_leeway},100.00,USD,0.00100000,BTC,,,Buy",       # row 5: past 1-day leeway -> skipped
    ])
    assert [p["row_number"] for p in data["proposals"]] == [3, 4]
    assert [(w["row_number"], w["column"], w["message"]) for w in data["warnings"]] == [
        (2, "Date", BEFORE_MSG),
        (5, "Date", FUTURE_MSG),
    ]


def test_own_mapping_genesis_boundary_uses_utc_instant(auth_client):
    """Non-UTC timestamps are judged by their UTC instant, matching execute."""
    csv_text = (
        "When,Type,Coins,Dollars\n"
        "2009-01-03 00:00+01:00,Bought,0.001,100.00\n"  # row 2: 2009-01-02 23:00 UTC -> before genesis
        "2009-01-02 20:00-05:00,Bought,0.001,100.00\n"  # row 3: 2009-01-03 01:00 UTC -> on genesis day
    )
    data = _preview_exchange(auth_client, csv_text, mapping=json.dumps(OWN_MAPPING))
    assert [p["row_number"] for p in data["proposals"]] == [3]
    assert [(w["row_number"], w["column"], w["message"]) for w in data["warnings"]] == [
        (2, "Date", BEFORE_MSG),
    ]


# 3. past_years_dated leaves out impossible-date years even under UTC (no overflow)

def test_past_years_dated_excludes_impossible_date_years_under_utc(auth_client, monkeypatch):
    monkeypatch.setattr(tax_time, "current_tax_year", lambda _tz: 2026)

    only_bad = _preview_river(auth_client, [
        "0001-01-01 00:00:00,100.00,USD,0.00100000,BTC,,,Buy",
        "2008-12-31 23:59:59,100.00,USD,0.00100000,BTC,,,Buy",
        "2099-01-01 00:00:00,100.00,USD,0.00100000,BTC,,,Buy",
    ])
    assert only_bad["proposals"] == []
    assert only_bad["past_years_dated"] == []
    assert [w["row_number"] for w in only_bad["warnings"]] == [2, 3, 4]

    mixed = _preview_river(auth_client, [
        "0001-01-01 00:00:00,100.00,USD,0.00100000,BTC,,,Buy",
        "2008-06-15 12:00:00,100.00,USD,0.00100000,BTC,,,Buy",
        "2025-04-01 10:00:00,100.00,USD,0.00100000,BTC,,,Buy",
        "2099-01-01 00:00:00,100.00,USD,0.00100000,BTC,,,Buy",
    ])
    assert [p["row_number"] for p in mixed["proposals"]] == [4]
    assert mixed["past_years_dated"] == [2025]
    assert [w["row_number"] for w in mixed["warnings"]] == [2, 3, 5]


# 4. Skipped impossible-date rows never skew covered_buys or recurring-buy funding

def test_skipped_impossible_date_sell_does_not_fund_later_buy_in_covered_buys(auth_client):
    data = _preview_river(auth_client, [
        "2008-12-31 12:00:00,0.01000000,BTC,500.00,USD,5.00,USD,Sell",
        "2026-02-05 12:00:00,100.00,USD,0.00100000,BTC,1.00,USD,Buy",
    ])
    assert [p["row_number"] for p in data["proposals"]] == [3]
    assert data["proposals"][0]["from_account"] == "Bank"
    assert [(w["row_number"], w["message"]) for w in data["warnings"]] == [(2, BEFORE_MSG)]


def test_skipped_impossible_date_buys_do_not_trigger_recurring_buy_heuristic(auth_client):
    data = _preview_river(auth_client, [
        "2026-02-01 12:00:00,0.01000000,BTC,500.00,USD,5.00,USD,Sell",
        "2008-12-29 12:00:00,100.00,USD,0.00100000,BTC,,,Buy",
        "2008-12-30 12:00:00,100.00,USD,0.00100000,BTC,,,Buy",
        "2099-01-01 12:00:00,100.00,USD,0.00100000,BTC,,,Buy",
        "2026-02-05 12:00:00,100.00,USD,0.00100000,BTC,,,Buy",
    ])
    buys = [p for p in data["proposals"] if p["type"] == "Buy"]
    assert len(buys) == 1 and buys[0]["row_number"] == 6
    assert buys[0]["from_account"] == "Exchange USD"
    assert [(w["row_number"], w["message"]) for w in data["warnings"]] == [
        (3, BEFORE_MSG),
        (4, BEFORE_MSG),
        (5, FUTURE_MSG),
    ]


# 5. Ready-made exchange mappings, own mappings, and direct adapt_rows()

READY_MADE_FILES = [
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


@pytest.mark.parametrize("mapping_id, template", READY_MADE_FILES, ids=[m for m, _ in READY_MADE_FILES])
@pytest.mark.parametrize("bad_date, expected_msg", [
    ("2008-12-31 12:00:00", BEFORE_MSG),
    ("2099-01-01 12:00:00", FUTURE_MSG),
])
def test_ready_made_exchange_previews_skip_impossible_dates(
    auth_client, monkeypatch, mapping_id, template, bad_date, expected_msg,
):
    monkeypatch.setattr(tax_time, "current_tax_year", lambda _tz: 2026)
    bad = bad_date.replace(" ", "T") if mapping_id == "coinbase" else bad_date
    data = _preview_exchange(auth_client, template.format(bad=bad), mapping_id=mapping_id)
    assert data["success"] is True
    assert len(data["proposals"]) == 1
    assert data["proposals"][0]["date"].startswith("2025-04-01")
    assert data["past_years_dated"] == [2025]
    assert len(data["warnings"]) == 1
    assert data["warnings"][0]["column"] == "Date"
    assert data["warnings"][0]["message"] == expected_msg


@pytest.mark.parametrize("kind", [BUY, SELL, SEND, RECEIVE, "income", "interest", "reward", "rebate"])
@pytest.mark.parametrize("ts, expected_msg", [
    (datetime(2008, 12, 31, 23, 59, 59, tzinfo=UTC), BEFORE_MSG),
    (datetime(2008, 12, 31, 23, 59, 59), BEFORE_MSG),  # naive treated as UTC
    (datetime(2099, 1, 1, 0, 0, 0, tzinfo=UTC), FUTURE_MSG),
    (datetime(2099, 1, 1, 0, 0, 0), FUTURE_MSG),
])
def test_adapt_rows_directly_skips_impossible_dates(kind, ts, expected_msg):
    row = FileRow(
        row_number=7,
        timestamp=ts,
        kind=kind,
        btc=Decimal("0.001"),
        usd=Decimal("100.00") if kind in (BUY, SELL) else None,
    )
    proposals, errors, warnings = adapt_rows([row])
    assert proposals == [] and errors == []
    assert len(warnings) == 1
    assert (warnings[0].row_number, warnings[0].column, warnings[0].message) == (7, "Date", expected_msg)


# 6. Mixed file imports cleanly, and execute still refuses impossible dates directly

def test_mixed_file_with_impossible_dates_imports_valid_rows_cleanly(auth_client):
    data = _preview_river(auth_client, [
        "2008-01-01 12:00:00,100.00,USD,0.00100000,BTC,,,Buy",       # row 2: before genesis -> skipped
        "2026-01-05 12:00:00,100.00,USD,0.00100000,BTC,1.00,USD,Buy",  # row 3: valid
        "2099-06-01 12:00:00,0.00050000,BTC,50.00,USD,0.50,USD,Sell",  # row 4: future -> skipped
        "2026-01-10 12:00:00,0.00050000,BTC,55.00,USD,0.50,USD,Sell",  # row 5: valid
    ])
    assert data["total_rows"] == 4
    assert [p["row_number"] for p in data["proposals"]] == [3, 5]
    assert [(w["row_number"], w["message"]) for w in data["warnings"]] == [
        (2, BEFORE_MSG),
        (4, FUTURE_MSG),
    ]

    execute_rows = [{k: p[k] for k in EXECUTE_KEYS} for p in data["proposals"]]
    r = auth_client.post("/api/import/river/execute", json={"rows": execute_rows})
    assert r.status_code == 200, r.text
    assert r.json()["imported_count"] == 2
    assert len(auth_client.get("/api/transactions").json()) == 2


@pytest.mark.parametrize("endpoint", ["/api/import/river/execute", "/api/import/exchange/execute"])
@pytest.mark.parametrize("bad_iso, expected_fragment", [
    ("0001-01-01T00:00:00Z", "before Bitcoin existed"),
    ("2008-12-31T23:59:59Z", "before Bitcoin existed"),
    ("2099-01-01T00:00:00Z", "future"),
    ("9999-12-31T23:59:00Z", "future"),
])
def test_execute_still_refuses_impossible_dates_directly(auth_client, endpoint, bad_iso, expected_fragment):
    payload = {
        "rows": [
            {
                "row_number": 2,
                "date": bad_iso,
                "type": "Buy",
                "amount": "0.00100000",
                "from_account": "Bank",
                "to_account": "Exchange BTC",
                "cost_basis_usd": "100.00",
            },
            {
                "row_number": 3,
                "date": "2026-01-05T12:00:00Z",
                "type": "Buy",
                "amount": "0.00100000",
                "from_account": "Bank",
                "to_account": "Exchange BTC",
                "cost_basis_usd": "100.00",
            },
        ]
    }
    r = auth_client.post(endpoint, json=payload)
    assert r.status_code == 400
    assert expected_fragment in r.json()["detail"]
    assert "Invalid date" not in r.json()["detail"]
    assert auth_client.get("/api/transactions").json() == []
