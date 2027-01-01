"""
#1202: River import preview warnings for negative payouts and negative fees,
and explicit completed-status allowlist for Cash App's ready-made mapping:
1. River payout rows (Interest, Income, Mining) with a negative or zero BTC
   amount are skipped with a warning in preview instead of producing a
   negative-amount proposal that execute rejects.
2. River Buy, Sell, and Send rows with a negative Fee Amount are skipped
   with a warning in preview (and never distort Sell gross proceeds,
   covered_buys, or recurring-buy counts) instead of producing a negative-fee
   proposal that execute rejects.
3. Cash App's ready-made mapping (checked=False, hidden in UI until #1112)
   uses an explicit `done` allowlist (complete / completed) instead of a
   `not_done` denylist, so unexpected non-completed statuses (EXPIRED,
   VOIDED, blank, etc.) are left out with a warning.

All fixture rows are synthetic.
"""

from datetime import datetime, timezone
from decimal import Decimal
import io

import pytest

from backend.services.exchange_mappings import CASH_APP, READY_MADE
from backend.services.river_import import FileRow, adapt_rows
from backend.tests.conftest import stub_daily_prices

pytestmark = pytest.mark.usefixtures("emptied_ledger")

RIVER_HEADER = (
    "Date,Sent Amount,Sent Currency,Received Amount,Received Currency,"
    "Fee Amount,Fee Currency,Tag"
)
CASH_APP_ACTIVITY_HEADER = (
    "Date,Transaction ID,Transaction Type,Currency,Amount,Fee,Net Amount,"
    "Asset Type,Asset Price,Asset Amount,Status,Notes,Name of sender/receiver,Account"
)
CASH_APP_BITCOIN_HEADER = (
    "Transaction ID,Date,Transaction Type,Currency,Amount,Fee,Net Amount,"
    "Asset Type,Asset Price,Asset Amount"
)
EXECUTE_KEYS = (
    "row_number", "date", "type", "amount", "from_account", "to_account",
    "cost_basis_usd", "proceeds_usd", "fee_amount", "fee_currency",
    "source", "purpose",
)


@pytest.fixture(autouse=True)
def _no_network(monkeypatch):
    stub_daily_prices(monkeypatch, lambda day: 100000.0)


def _river_bytes(rows: list[str]) -> bytes:
    return ("\n".join([RIVER_HEADER, *rows]) + "\n").encode("utf-8")


def _preview_river(client, rows: list[str], via_exchange: bool = False) -> dict:
    url = "/api/import/exchange/preview" if via_exchange else "/api/import/river/preview"
    data = {"mapping_id": "river"} if via_exchange else {}
    r = client.post(url, data=data, files={"file": ("river.csv", io.BytesIO(_river_bytes(rows)), "text/csv")})
    assert r.status_code == 200, f"{url} failed ({r.status_code}): {r.text}"
    return r.json()


def _preview_cash_app(client, rows: list[str], header: str = CASH_APP_ACTIVITY_HEADER) -> dict:
    content = ("\n".join([header, *rows]) + "\n").encode("utf-8")
    r = client.post(
        "/api/import/exchange/preview",
        data={"mapping_id": "cash-app"},
        files={"file": ("cash_app.csv", io.BytesIO(content), "text/csv")},
    )
    assert r.status_code == 200, f"cash-app preview failed ({r.status_code}): {r.text}"
    return r.json()


# 1. Negative / zero River payouts

@pytest.mark.parametrize("via_exchange", [False, True])
@pytest.mark.parametrize("tag", ["Interest", "Income", "Mining"])
def test_negative_river_payout_is_skipped_with_warning_in_preview(auth_client, tag, via_exchange):
    data = _preview_river(auth_client, [f"2026-02-01 09:00:00,,,-0.00100000,BTC,,,{tag}"], via_exchange)
    assert data["success"] is True
    assert data["total_rows"] == 1
    assert data["proposals"] == []
    assert len(data["warnings"]) == 1
    warn = data["warnings"][0]
    assert warn["row_number"] == 2
    assert "negative" in warn["message"].lower()


@pytest.mark.parametrize("tag", ["Interest", "Income", "Mining"])
def test_zero_river_payout_is_skipped_with_missing_amount_warning(auth_client, tag):
    data = _preview_river(auth_client, [f"2026-02-01 09:00:00,,,0,BTC,,,{tag}"])
    assert data["success"] is True
    assert data["proposals"] == []
    assert len(data["warnings"]) == 1
    assert data["warnings"][0]["row_number"] == 2
    assert "missing its bitcoin amount" in data["warnings"][0]["message"]


def test_blank_river_payout_amount_is_skipped_with_warning(auth_client):
    data = _preview_river(auth_client, ["2026-02-01 09:00:00,,,,BTC,,,Interest"])
    assert data["success"] is True
    assert data["proposals"] == []
    assert len(data["warnings"]) == 1
    assert data["warnings"][0]["row_number"] == 2
    assert "Unrecognized row pattern" in data["warnings"][0]["message"]


@pytest.mark.parametrize("kind", ["income", "interest", "reward", "rebate"])
@pytest.mark.parametrize("btc", [Decimal("-0.001"), Decimal("0")])
def test_adapt_rows_skips_non_positive_payout_with_warning(kind, btc):
    row = FileRow(
        row_number=5,
        timestamp=datetime(2026, 2, 1, 9, tzinfo=timezone.utc),
        kind=kind,
        btc=btc,
    )
    proposals, errors, warnings = adapt_rows([row])
    assert proposals == [] and errors == []
    assert len(warnings) == 1 and warnings[0].row_number == 5
    if btc < 0:
        assert "negative" in warnings[0].message.lower()
    else:
        assert "missing its bitcoin amount" in warnings[0].message


# 2. Negative River Fee Amount on Buy, Sell, and Send

@pytest.mark.parametrize("via_exchange", [False, True])
@pytest.mark.parametrize("csv_row", [
    # Buy: USD fee, blank fee currency, mismatched BTC fee currency
    "2026-02-03 15:30:00,100.00,USD,0.00100000,BTC,-5.00,USD,Buy",
    "2026-02-03 15:30:00,100.00,USD,0.00100000,BTC,-5.00,,Buy",
    "2026-02-03 15:30:00,100.00,USD,0.00100000,BTC,-0.0001,BTC,Buy",
    # Sell: received > abs(fee), received < abs(fee), blank currency, BTC currency
    "2026-02-10 16:00:00,0.01000000,BTC,500.00,USD,-5.00,USD,Sell",
    "2026-02-10 16:00:00,0.00010000,BTC,3.00,USD,-5.00,USD,Sell",
    "2026-02-10 16:00:00,0.01000000,BTC,500.00,USD,-5.00,,Sell",
    "2026-02-10 16:00:00,0.01000000,BTC,500.00,USD,-0.0001,BTC,Sell",
    # Send (untagged and Withdrawal auto-withdrawal): BTC fee, blank, mismatched USD
    "2026-02-15 10:00:00,0.00100000,BTC,,,-0.00010000,BTC,",
    "2026-02-15 10:00:00,0.00100000,BTC,,,-0.00010000,,",
    "2026-02-15 10:00:00,0.00100000,BTC,,,-5.00,USD,",
    "2026-02-15 10:00:00,0.00100000,BTC,,,-0.00010000,BTC,Withdrawal",
])
def test_negative_river_fee_is_skipped_with_warning_in_preview(auth_client, csv_row, via_exchange):
    data = _preview_river(auth_client, [csv_row], via_exchange)
    assert data["success"] is True
    assert data["total_rows"] == 1
    assert data["proposals"] == []
    # Exactly one warning naming Fee Amount (no spurious Fee Currency warning)
    assert len(data["warnings"]) == 1
    warn = data["warnings"][0]
    assert warn["row_number"] == 2
    assert warn["column"] == "Fee Amount"
    assert "negative fee" in warn["message"].lower()


def test_skipped_negative_fee_sell_does_not_fund_later_buy_in_covered_buys(auth_client):
    """A Sell skipped for a negative fee must not credit Exchange USD in
    covered_buys and flip a later valid Buy away from Bank."""
    data = _preview_river(auth_client, [
        "2026-02-10 16:00:00,0.01000000,BTC,500.00,USD,-5.00,USD,Sell",
        "2026-02-11 15:30:00,100.00,USD,0.00100000,BTC,1.00,USD,Buy",
    ])
    assert len(data["proposals"]) == 1
    buy = data["proposals"][0]
    assert buy["row_number"] == 3 and buy["type"] == "Buy"
    assert buy["from_account"] == "Bank"
    assert [w["row_number"] for w in data["warnings"]] == [2]


def test_skipped_negative_fee_buy_does_not_consume_covered_buys_cash(auth_client):
    """A Buy skipped for a negative fee must not drain Exchange USD in
    covered_buys and force a later valid Buy onto Bank."""
    data = _preview_river(auth_client, [
        "2026-02-01 12:00:00,0.01000000,BTC,100.00,USD,0.00,USD,Sell",
        "2026-02-02 12:00:00,100.00,USD,0.00100000,BTC,-5.00,USD,Buy",
        "2026-02-03 12:00:00,100.00,USD,0.00100000,BTC,0.00,USD,Buy",
    ])
    buys = [p for p in data["proposals"] if p["type"] == "Buy"]
    assert len(buys) == 1 and buys[0]["row_number"] == 4
    assert buys[0]["from_account"] == "Exchange USD"
    assert [w["row_number"] for w in data["warnings"]] == [3]


def test_skipped_negative_fee_buys_do_not_trigger_recurring_buy_heuristic(auth_client):
    """Skipped negative-fee Buys must not count toward RECURRING_BUY_THRESHOLD
    and push a covered valid Buy from Exchange USD onto Bank."""
    data = _preview_river(auth_client, [
        "2026-02-01 12:00:00,0.01000000,BTC,500.00,USD,5.00,USD,Sell",
        # Three negative-fee buys whose sent + fee == $100 (must not count)
        "2026-02-02 12:00:00,105.00,USD,0.00100000,BTC,-5.00,USD,Buy",
        "2026-02-03 12:00:00,105.00,USD,0.00100000,BTC,-5.00,USD,Buy",
        "2026-02-04 12:00:00,105.00,USD,0.00100000,BTC,-5.00,USD,Buy",
        # One valid no-fee $100 buy covered by the earlier Sell
        "2026-02-05 12:00:00,100.00,USD,0.00100000,BTC,,,Buy",
    ])
    buys = [p for p in data["proposals"] if p["type"] == "Buy"]
    assert len(buys) == 1 and buys[0]["row_number"] == 6
    assert buys[0]["from_account"] == "Exchange USD"
    assert [w["row_number"] for w in data["warnings"]] == [3, 4, 5]


def test_skipped_non_positive_amount_buys_do_not_trigger_recurring_buy_heuristic(auth_client):
    """Skipped Buys with zero or negative BTC or USD amounts must not count
    toward RECURRING_BUY_THRESHOLD either."""
    data = _preview_river(auth_client, [
        "2026-02-01 12:00:00,0.01000000,BTC,500.00,USD,5.00,USD,Sell",
        "2026-02-02 12:00:00,100.00,USD,0,BTC,,,Buy",
        "2026-02-03 12:00:00,100.00,USD,-0.00100000,BTC,,,Buy",
        "2026-02-04 12:00:00,100.00,USD,0,BTC,,,Buy",
        "2026-02-05 12:00:00,100.00,USD,0.00100000,BTC,,,Buy",
    ])
    buys = [p for p in data["proposals"] if p["type"] == "Buy"]
    assert len(buys) == 1 and buys[0]["row_number"] == 6
    assert buys[0]["from_account"] == "Exchange USD"
    assert [w["row_number"] for w in data["warnings"]] == [3, 4, 5]

    # Non-positive Sent Amount (USD) rows whose sent + fee == $100 must not count either (#1217 item 5).
    data_usd = _preview_river(auth_client, [
        "2026-02-01 12:00:00,0.01000000,BTC,500.00,USD,5.00,USD,Sell",
        "2026-02-02 12:00:00,-5.00,USD,0.00100000,BTC,105.00,USD,Buy",
        "2026-02-03 12:00:00,0,USD,0.00100000,BTC,100.00,USD,Buy",
        "2026-02-04 12:00:00,-5.00,USD,0.00100000,BTC,105.00,USD,Buy",
        "2026-02-05 12:00:00,100.00,USD,0.00100000,BTC,,,Buy",
    ])
    buys_usd = [p for p in data_usd["proposals"] if p["type"] == "Buy"]
    assert len(buys_usd) == 1 and buys_usd[0]["row_number"] == 6
    assert buys_usd[0]["from_account"] == "Exchange USD"
    assert [w["row_number"] for w in data_usd["warnings"]] == [3, 4, 5]


@pytest.mark.parametrize("sent_ccy, recv_ccy", [
    ("EUR", "BTC"),
    ("USD", "ETH"),
])
def test_skipped_unrecognized_buys_do_not_trigger_recurring_buy_heuristic(auth_client, sent_ccy, recv_ccy):
    """#1217 item 4: rows tagged Buy that are skipped as Unrecognized (non-USD/BTC
    currencies) must not count toward RECURRING_BUY_THRESHOLD and force a covered
    valid Buy onto Bank."""
    data = _preview_river(auth_client, [
        "2026-02-01 12:00:00,0.01000000,BTC,500.00,USD,5.00,USD,Sell",
        f"2026-02-02 12:00:00,100.00,{sent_ccy},0.00100000,{recv_ccy},,,Buy",
        f"2026-02-03 12:00:00,100.00,{sent_ccy},0.00100000,{recv_ccy},,,Buy",
        f"2026-02-04 12:00:00,100.00,{sent_ccy},0.00100000,{recv_ccy},,,Buy",
        "2026-02-05 12:00:00,100.00,USD,0.00100000,BTC,,,Buy",
    ])
    buys = [p for p in data["proposals"] if p["type"] == "Buy"]
    assert len(buys) == 1 and buys[0]["row_number"] == 6
    assert buys[0]["from_account"] == "Exchange USD"
    assert [w["row_number"] for w in data["warnings"]] == [3, 4, 5]
    assert all("Unrecognized row pattern" in w["message"] for w in data["warnings"])


def test_recurring_buys_with_explicit_zero_fee_still_default_to_bank(auth_client):
    """#1217 item 5: valid recurring buys with an explicit 0.00 Fee Amount
    (not blank) still count toward RECURRING_BUY_THRESHOLD and default to Bank."""
    data = _preview_river(auth_client, [
        "2026-02-01 12:00:00,0.01000000,BTC,500.00,USD,5.00,USD,Sell",
        "2026-02-02 12:00:00,100.00,USD,0.00100000,BTC,0.00,USD,Buy",
        "2026-02-03 12:00:00,100.00,USD,0.00100000,BTC,0.00,USD,Buy",
        "2026-02-04 12:00:00,100.00,USD,0.00100000,BTC,0.00,USD,Buy",
        "2026-02-05 12:00:00,100.00,USD,0.00100000,BTC,0.00,USD,Buy",
    ])
    buys = [p for p in data["proposals"] if p["type"] == "Buy"]
    assert len(buys) == 4
    assert [b["from_account"] for b in buys] == ["Bank", "Bank", "Bank", "Bank"]
    assert data["warnings"] == []


def test_mixed_river_file_with_bad_rows_imports_remaining_valid_rows_cleanly(auth_client):
    data = _preview_river(auth_client, [
        "2026-01-05 12:00:00,100.00,USD,0.00100000,BTC,0.00,USD,Buy",       # row 2: valid (zero fee)
        "2026-01-06 12:00:00,,,-0.00050000,BTC,,,Interest",                  # row 3: negative payout
        "2026-01-07 12:00:00,100.00,USD,0.00100000,BTC,-1.00,USD,Buy",       # row 4: negative buy fee
        "2026-01-08 12:00:00,0.00050000,BTC,50.00,USD,-1.00,USD,Sell",       # row 5: negative sell fee
        "2026-01-09 12:00:00,0.00050000,BTC,,,-0.00001000,BTC,",             # row 6: negative send fee
        "2026-01-10 12:00:00,0.00040000,BTC,40.00,USD,0.40,USD,Sell",        # row 7: valid sell
        "2026-01-11 12:00:00,0.00020000,BTC,,,0.00000500,BTC,",              # row 8: valid send
    ])
    assert data["total_rows"] == 7
    assert [p["row_number"] for p in data["proposals"]] == [2, 7, 8]
    assert [w["row_number"] for w in data["warnings"]] == [3, 4, 5, 6]

    execute_rows = [{k: p[k] for k in EXECUTE_KEYS} for p in data["proposals"]]
    r = auth_client.post("/api/import/river/execute", json={"rows": execute_rows})
    assert r.status_code == 200, r.text
    assert r.json()["imported_count"] == 3


# 3. Cash App status allowlist

def test_cash_app_uses_explicit_done_allowlist_and_stays_hidden_in_ui(auth_client):
    assert CASH_APP.checked is False
    assert CASH_APP.done == frozenset({"complete", "completed"})
    assert not hasattr(CASH_APP, "not_done")
    for mapping in READY_MADE.values():
        if mapping.columns and mapping.columns.status:
            assert mapping.done, f"{mapping.id} has a Status column without a done allowlist"
    listed_ids = {m["id"] for m in auth_client.get("/api/import/exchange/mappings").json()["mappings"]}
    assert "cash-app" not in listed_ids


@pytest.mark.parametrize("status", ["COMPLETE", "Complete", "complete", "COMPLETED", "Completed", "completed", " COMPLETE "])
def test_cash_app_completed_statuses_are_accepted(auth_client, status):
    row = f'2025-08-01 10:00:00 CDT,tx001,Bitcoin Buy,USD,"-$1,000.00",-$10.00,"-$1,010.00",BTC,"$100,000.00",0.01,{status},,,Cash Balance'
    data = _preview_cash_app(auth_client, [row])
    assert len(data["proposals"]) == 1
    p = data["proposals"][0]
    assert p["type"] == "Buy" and Decimal(p["amount"]) == Decimal("0.01") and Decimal(p["fee_amount"]) == Decimal("10.00")
    assert data["warnings"] == []


@pytest.mark.parametrize("status, expected_label", [
    ("EXPIRED", "EXPIRED"),
    ("VOIDED", "VOIDED"),
    ("PROCESSING", "PROCESSING"),
    ("IN_PROGRESS", "IN_PROGRESS"),
    ("INCOMPLETE", "INCOMPLETE"),
    ("NOT COMPLETE", "NOT COMPLETE"),
    ("COMPLETE_REVERSED", "COMPLETE_REVERSED"),
    ("ON_HOLD", "ON_HOLD"),
    ("FAILED", "FAILED"),
    ("PENDING", "PENDING"),
    ("CANCELED", "CANCELED"),
    ("CANCELLED", "CANCELLED"),
    ("REVERSED", "REVERSED"),
    ("REFUNDED", "REFUNDED"),
    ("DECLINED", "DECLINED"),
    ("", "no status"),
])
def test_cash_app_non_completed_and_unexpected_statuses_are_left_out(auth_client, status, expected_label):
    row = f'2025-08-01 10:00:00 CDT,tx001,Bitcoin Buy,USD,"-$1,000.00",-$10.00,"-$1,010.00",BTC,"$100,000.00",0.01,{status},,,Cash Balance'
    data = _preview_cash_app(auth_client, [row])
    assert data["proposals"] == []
    assert len(data["warnings"]) == 1
    msg = data["warnings"][0]["message"]
    assert f"Row 2 is {expected_label}, not completed" in msg


def test_cash_app_bitcoin_csv_without_status_column_still_reads_cleanly(auth_client):
    row = 'aaa001,2025-01-10 09:15:00 EST,Bitcoin Buy,USD,-$98.15,-$2.00,-$100.15,BTC,"$98,150.00",0.001 BTC'
    data = _preview_cash_app(auth_client, [row], header=CASH_APP_BITCOIN_HEADER)
    assert len(data["proposals"]) == 1
    p = data["proposals"][0]
    assert p["type"] == "Buy"
    assert Decimal(p["cost_basis_usd"]) == Decimal("98.15")
    assert Decimal(p["fee_amount"]) == Decimal("2.00")
    assert data["warnings"] == []
