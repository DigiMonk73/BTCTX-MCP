"""
Account-direction rules run before amount, fee, proceeds and type-field
checks (#1154).

Editing a Buy to a Sell with only `type` sent (or creating a Sell with its
accounts swapped) used to fail with "A USD amount can have at most 2 decimal
places." because `_validate_transaction` counted a Sell's amount in its From
account before `_enforce_transaction_type_rules` checked which accounts a
Sell allows. Checks that come before accounts (type, timestamp, unknown
account ids, storable money limits) keep their order, and an edit that
leaves `type`, `from_account_id` and `to_account_id` untouched keeps its
guard for older rows.
"""

from datetime import datetime, timezone
from decimal import Decimal

import pytest
from fastapi import HTTPException
from fastapi.testclient import TestClient
from sqlalchemy import text
from sqlalchemy.orm import Session

from backend.main import app
from backend.services.transaction import (
    BUY_PAID_FROM,
    DEPOSIT_FROM,
    SELL_FROM,
    TRANSFER_ONE_CURRENCY,
    WITHDRAWAL_TO,
    create_transaction_record,
)

BANK, WALLET, EXCH_USD, EXCH_BTC, BTC_FEES, EXTERNAL = 1, 2, 3, 4, 5, 99
TS = "2024-05-01T12:00:00Z"
SELL_INTO_EXCH_USD = "A Sell from Exchange BTC goes into Exchange USD."


@pytest.fixture(autouse=True)
def funded(auth_client):
    auth_client.delete("/api/transactions/delete_all?confirm=DELETE")
    for body in (
        dict(type="Deposit", timestamp="2024-01-02T12:00:00Z", from_account_id=EXTERNAL, to_account_id=BANK,
             amount="100000", fee_amount="0", fee_currency="USD", source="N/A"),
        dict(type="Deposit", timestamp="2024-01-02T13:00:00Z", from_account_id=EXTERNAL, to_account_id=EXCH_USD,
             amount="100000", fee_amount="0", fee_currency="USD", source="N/A"),
        dict(type="Deposit", timestamp="2024-01-02T14:00:00Z", from_account_id=EXTERNAL, to_account_id=WALLET,
             amount="1", fee_amount="0", fee_currency="BTC", source="MyBTC", cost_basis_usd="40000"),
        dict(type="Buy", timestamp="2024-01-03T12:00:00Z", from_account_id=BANK, to_account_id=EXCH_BTC,
             amount="1", cost_basis_usd="40000", fee_amount="0", fee_currency="USD"),
    ):
        r = auth_client.post("/api/transactions", json=body)
        assert r.status_code == 200, r.text
    yield
    auth_client.delete("/api/transactions/delete_all?confirm=DELETE")


def _post(client, **body):
    return client.post("/api/transactions", json={"timestamp": TS, "fee_amount": "0", **body})


@pytest.mark.parametrize("from_id", [BANK, EXCH_USD], ids=["from_bank", "from_exchange_usd"])
def test_editing_8_decimal_buy_to_sell_names_the_accounts(auth_client, from_id):
    buy = _post(auth_client, type="Buy", from_account_id=from_id, to_account_id=EXCH_BTC,
                amount="0.00123456", cost_basis_usd="100", fee_currency="USD")
    assert buy.status_code == 200, buy.text
    r = auth_client.put(f"/api/transactions/{buy.json()['id']}", json={"type": "Sell"})
    assert (r.status_code, r.json()["detail"]) == (400, SELL_FROM)


def test_editing_2_decimal_buy_to_sell_names_the_accounts(auth_client):
    buy = _post(auth_client, type="Buy", from_account_id=BANK, to_account_id=EXCH_BTC,
                amount="0.01", cost_basis_usd="1000", fee_currency="USD")
    assert buy.status_code == 200, buy.text
    r = auth_client.put(f"/api/transactions/{buy.json()['id']}", json={"type": "Sell"})
    assert (r.status_code, r.json()["detail"]) == (400, SELL_FROM)


def test_ai_key_edit_buy_to_sell_names_the_accounts(auth_client, ai_key_headers):
    buy = _post(auth_client, type="Buy", from_account_id=BANK, to_account_id=EXCH_BTC,
                amount="0.00123456", cost_basis_usd="100", fee_currency="USD")
    assert buy.status_code == 200, buy.text
    r = TestClient(app).put(
        f"/api/transactions/{buy.json()['id']}",
        json={"type": "Sell"},
        headers=ai_key_headers,
    )
    assert (r.status_code, r.json()["detail"]) == (400, SELL_FROM)


def test_past_year_edit_buy_to_sell_names_the_accounts(auth_client, tax_year):
    buy = _post(auth_client, type="Buy", from_account_id=BANK, to_account_id=EXCH_BTC,
                amount="0.00123456", cost_basis_usd="100", fee_currency="USD")
    assert buy.status_code == 200, buy.text
    tax_year(2026)
    r = auth_client.put(f"/api/transactions/{buy.json()['id']}", json={"type": "Sell"})
    assert (r.status_code, r.json()["detail"]) == (400, SELL_FROM)


def test_coins_moved_edit_buy_to_sell_names_the_accounts(auth_client):
    buy = _post(auth_client, type="Buy", from_account_id=BANK, to_account_id=EXCH_BTC,
                amount="0.00123456", cost_basis_usd="100", fee_currency="USD")
    assert buy.status_code == 200, buy.text
    r = auth_client.post(f"/api/transactions/{buy.json()['id']}/coins-moved", json={"type": "Sell"})
    assert (r.status_code, r.json()["detail"]) == (400, SELL_FROM)


@pytest.mark.parametrize("from_id", [BANK, EXCH_USD], ids=["from_bank", "from_exchange_usd"])
def test_new_sell_with_swapped_accounts_names_the_accounts(auth_client, from_id):
    r = _post(auth_client, type="Sell", from_account_id=from_id, to_account_id=EXCH_BTC,
              amount="0.00123456", gross_proceeds_usd="100", fee_currency="USD")
    assert (r.status_code, r.json()["detail"]) == (400, SELL_FROM)


def test_new_sell_with_wrong_destination_names_the_destination(auth_client):
    r = _post(auth_client, type="Sell", from_account_id=EXCH_BTC, to_account_id=BANK,
              amount="0.00123456", fee_currency="USD")
    assert (r.status_code, r.json()["detail"]) == (400, SELL_INTO_EXCH_USD)


def test_editing_transfer_from_exchange_btc_to_sell_names_the_destination(auth_client):
    transfer = _post(auth_client, type="Transfer", from_account_id=EXCH_BTC, to_account_id=WALLET,
                     amount="0.01", fee_currency="BTC")
    assert transfer.status_code == 200, transfer.text
    r = auth_client.put(f"/api/transactions/{transfer.json()['id']}", json={"type": "Sell"})
    assert (r.status_code, r.json()["detail"]) == (400, SELL_INTO_EXCH_USD)


def test_new_cross_currency_transfer_with_8_decimals_names_the_accounts(auth_client):
    r = _post(auth_client, type="Transfer", from_account_id=BANK, to_account_id=EXCH_BTC,
              amount="0.00123456")
    assert (r.status_code, r.json()["detail"]) == (400, TRANSFER_ONE_CURRENCY)


def test_new_deposit_from_wrong_account_with_wrong_fee_currency_names_the_accounts(auth_client):
    r = _post(auth_client, type="Deposit", from_account_id=BANK, to_account_id=WALLET,
              amount="0.01", fee_amount="1", fee_currency="USD", source="MyBTC", cost_basis_usd="500")
    assert (r.status_code, r.json()["detail"]) == (400, DEPOSIT_FROM)


def test_new_withdrawal_to_wrong_account_without_purpose_names_the_accounts(auth_client):
    r = _post(auth_client, type="Withdrawal", from_account_id=WALLET, to_account_id=BANK,
              amount="0.01", fee_currency="BTC")
    assert (r.status_code, r.json()["detail"]) == (400, WITHDRAWAL_TO)


def test_editing_sell_to_buy_names_the_accounts(auth_client):
    sell = _post(auth_client, type="Sell", from_account_id=EXCH_BTC, to_account_id=EXCH_USD,
                 amount="0.01", gross_proceeds_usd="1000", fee_currency="USD")
    assert sell.status_code == 200, sell.text
    r = auth_client.put(f"/api/transactions/{sell.json()['id']}", json={"type": "Buy"})
    assert (r.status_code, r.json()["detail"]) == (400, BUY_PAID_FROM)


def test_editing_usd_deposit_to_buy_names_the_accounts(auth_client):
    dep = _post(auth_client, type="Deposit", from_account_id=EXTERNAL, to_account_id=BANK,
                amount="500", fee_currency="USD", source="N/A")
    assert dep.status_code == 200, dep.text
    r = auth_client.put(f"/api/transactions/{dep.json()['id']}", json={"type": "Buy"})
    assert (r.status_code, r.json()["detail"]) == (400, BUY_PAID_FROM)


def test_http_checks_before_accounts_keep_their_order(auth_client):
    cases = (
        (dict(timestamp="2008-06-01T00:00:00Z", from_account_id=BANK, amount="0.00123456"), "before Bitcoin"),
        (dict(from_account_id=999, amount="0.00123456"), "Unknown account id 999"),
        (dict(from_account_id=BTC_FEES, amount="0.00123456"), "Unknown account id 5"),
        # Passes Pydantic's 10-digit/8-decimal schema check and hits _check_money_limits inside _validate_transaction.
        (dict(from_account_id=BANK, amount="9999999999.99999999"), "too large"),
    )
    for overrides, expected in cases:
        r = _post(auth_client, type="Sell", to_account_id=EXCH_BTC, gross_proceeds_usd="100", **overrides)
        detail = r.json()["detail"]
        assert r.status_code == 422 and isinstance(detail, str) and expected in detail, (r.status_code, detail)


def test_service_checks_before_accounts_keep_their_order(test_engine):
    base = dict(
        type="Sell",
        timestamp=datetime(2024, 5, 1, 12, tzinfo=timezone.utc),
        from_account_id=BANK,
        to_account_id=EXCH_BTC,
        amount=Decimal("0.00123456"),
        fee_amount=Decimal("0"),
        gross_proceeds_usd=Decimal("100"),
    )
    cases = (
        ({**base, "type": "Swap"}, "Unknown transaction type: Swap."),
        ({**base, "amount": Decimal("1E-9")}, "8 decimal places"),
        ({**base, "amount": Decimal("1000000000000")}, "too large"),
    )
    with Session(test_engine) as db:
        for payload, expected in cases:
            with pytest.raises(HTTPException) as exc:
                create_transaction_record(dict(payload), db, auto_commit=False)
            assert exc.value.status_code == 422 and expected in str(exc.value.detail)


def test_editing_other_fields_on_legacy_row_keeps_account_guard(auth_client, test_engine):
    with test_engine.begin() as con:
        con.execute(text(
            "INSERT INTO transactions (id, type, timestamp, from_account_id, to_account_id, amount,"
            " fee_amount, fee_currency, gross_proceeds_usd, proceeds_usd)"
            " VALUES (960, 'Sell', '2024-05-01 12:00:00', :frm, :to, '0.01', '0', 'USD', '600', '600')"
        ), {"frm": WALLET, "to": EXCH_USD})

    keep = auth_client.put("/api/transactions/960", json={"gross_proceeds_usd": "650"})
    assert keep.status_code == 200 and Decimal(str(keep.json()["gross_proceeds_usd"])) == Decimal("650"), keep.text

    touch_acct = auth_client.put("/api/transactions/960", json={"to_account_id": BANK})
    assert (touch_acct.status_code, touch_acct.json()["detail"]) == (400, SELL_FROM)
