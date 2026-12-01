"""
backend/tests/test_shortage_names_row_1044.py

A save that would leave a sale, a withdrawal or a transfer without its coins
is refused, and the refusal names the transaction left short: what it is,
its wallet or exchange and its date in the tax timezone (#1044). It is often
not the row being saved: someone splitting two exchanges kept together in
1.x moves a 2023 purchase and is refused for a 2025 sale. Before, the words
were "Not enough BTC to sell 1.00000000 BTC", with no date and no account.

The ledger is the guide's example (docs/USING.md, "Splitting wallets or
exchanges you kept together in 1.x"): 1 BTC bought in 2020 and 1 BTC in
2023, sold in 2024 and 2025, all recorded on the one exchange 1.x had (A,
"Exchange"), while the 2023 coin and the 2024 sale were another exchange's
(B, "Kraken").
"""

import pytest

from backend.tests.two_exchanges import (  # noqa: F401
    BANK, EXCHANGE_BTC, EXCHANGE_USD, EXTERNAL, KRAKEN_BTC, KRAKEN_USD, WALLET, ledger,
)

A_BTC, A_USD, B_BTC, B_USD = EXCHANGE_BTC, EXCHANGE_USD, KRAKEN_BTC, KRAKEN_USD


def save(client, **row) -> int:
    r = client.post("/api/transactions", json=row)
    assert r.status_code == 200, r.text
    return r.json()["id"]


def buy(client, day, amount="1", cost="6000", to=A_BTC) -> int:
    return save(client, type="Buy", timestamp=f"{day}T12:00:00Z", from_account_id=BANK, to_account_id=to,
                amount=amount, cost_basis_usd=cost)


def sell(client, when, amount="1", gross="60000") -> int:
    when = when if "T" in when else f"{when}T12:00:00Z"
    return save(client, type="Sell", timestamp=when, from_account_id=A_BTC, to_account_id=A_USD, amount=amount,
                gross_proceeds_usd=gross)


def refusal(r) -> str:
    assert r.status_code == 400, r.text
    return r.json()["detail"]


@pytest.fixture
def kept_together(ledger):  # noqa: F811
    """The guide's example, and its rows' ids by name."""
    c = ledger.client
    return ledger, {"buy2020": buy(c, "2020-03-01"), "buy2023": buy(c, "2023-03-01", cost="27000"),
                    "sell2024": sell(c, "2024-06-01"), "sell2025": sell(c, "2025-06-01", gross="100000")}


def test_an_edit_is_refused_for_the_later_sale_it_leaves_short_by_name(kept_together):
    ledger, rows = kept_together  # noqa: F811
    before = (ledger.form_8949(2024), ledger.form_8949(2025))
    # The 2023 purchase moved to B: A keeps one coin for two sales, and the one left short is 2025's
    r = ledger.client.put(f"/api/transactions/{rows['buy2023']}", json={"to_account_id": B_BTC})
    assert refusal(r) == "Not enough BTC to sell 1.00000000 BTC from Exchange BTC on 2025-06-01"
    assert (ledger.form_8949(2024), ledger.form_8949(2025)) == before  # nothing saved


def test_the_row_being_edited_is_named_the_same_way(kept_together):
    ledger, rows = kept_together  # noqa: F811
    r = ledger.client.put(f"/api/transactions/{rows['sell2024']}",
                          json={"from_account_id": B_BTC, "to_account_id": B_USD})
    assert refusal(r) == "Not enough BTC to sell 1.00000000 BTC from Kraken BTC on 2024-06-01"


def test_an_add_and_a_delete_keep_their_own_words_before_it(kept_together):
    ledger, rows = kept_together  # noqa: F811
    c = ledger.client
    # The Transfer of A's oldest coin to B, added alone: A keeps one coin for two sales
    r = c.post("/api/transactions", json=dict(
        type="Transfer", timestamp="2024-05-01T12:00:00Z", from_account_id=A_BTC, to_account_id=B_BTC, amount="1"))
    assert refusal(r) == ("Not saved: with it, the account would lack BTC on its date or later. "
                          "Not enough BTC to sell 1.00000000 BTC from Exchange BTC on 2025-06-01")
    r = c.delete(f"/api/transactions/{rows['buy2020']}")
    assert refusal(r) == ("Not deleted: later transactions depend on this one. "
                          "Not enough BTC to sell 1.00000000 BTC from Exchange BTC on 2025-06-01")


def test_a_withdrawal_left_short_is_named(ledger):  # noqa: F811
    c = ledger.client
    bought = buy(c, "2020-03-01")
    save(c, type="Withdrawal", timestamp="2025-06-01T12:00:00Z", from_account_id=A_BTC, to_account_id=EXTERNAL,
         amount="1", purpose="Gift")
    r = c.put(f"/api/transactions/{bought}", json={"to_account_id": B_BTC})
    assert refusal(r) == "Not enough BTC to withdraw 1.00000000 BTC from Exchange BTC on 2025-06-01"


def test_a_transfer_left_short_is_named(ledger):  # noqa: F811
    c = ledger.client
    bought = buy(c, "2020-03-01")
    save(c, type="Transfer", timestamp="2025-06-01T12:00:00Z", from_account_id=A_BTC, to_account_id=WALLET,
         amount="1", fee_amount="0.0001", fee_currency="BTC")
    r = c.put(f"/api/transactions/{bought}", json={"to_account_id": B_BTC})
    # One sentence whether the fee or the amount runs out first: with no coin
    # at all it said only "Not enough BTC to cover fee 0.00010000"
    assert refusal(r) == ("Not enough BTC to transfer 1.00000000 (including fee 0.00010000) "
                          "from Exchange BTC on 2025-06-01")


def test_a_new_transfers_own_shortage_names_it(ledger):  # noqa: F811
    c = ledger.client
    save(c, type="Deposit", timestamp="2020-03-01T12:00:00Z", from_account_id=EXTERNAL, to_account_id=WALLET,
         amount="1", source="MyBTC", cost_basis_usd="6000")
    r = c.post("/api/transactions", json=dict(
        type="Transfer", timestamp="2025-06-01T12:00:00Z", from_account_id=WALLET, to_account_id=A_BTC,
        amount="2", fee_amount="0.0001", fee_currency="BTC"))
    # The amounts as the save wrote them, as before
    assert refusal(r) == "Not enough BTC to transfer 2 (including fee 0.0001) from Wallet on 2025-06-01"


def test_a_move_within_one_wallet_left_short_is_named(ledger):  # noqa: F811
    c = ledger.client
    save(c, type="Deposit", timestamp="2020-03-01T12:00:00Z", from_account_id=EXTERNAL, to_account_id=WALLET,
         amount="1", source="MyBTC", cost_basis_usd="6000")
    r = c.post("/api/transactions", json=dict(
        type="Transfer", timestamp="2025-06-01T12:00:00Z", from_account_id=WALLET, to_account_id=WALLET,
        amount="2", fee_amount="0.0001", fee_currency="BTC"))
    assert refusal(r) == "Not enough BTC to transfer 2 (including fee 0.0001) from Wallet on 2025-06-01"


def test_the_date_is_the_tax_timezones(ledger):  # noqa: F811
    ledger.set_tax_timezone("America/New_York")
    c = ledger.client
    bought = buy(c, "2020-03-01")
    sell(c, "2025-01-01T02:00:00Z")  # 9 pm on 31 December in New York
    r = c.put(f"/api/transactions/{bought}", json={"to_account_id": B_BTC})
    assert refusal(r) == "Not enough BTC to sell 1.00000000 BTC from Exchange BTC on 2024-12-31"


def test_the_account_is_named_as_it_is_called_now(kept_together):
    ledger, rows = kept_together  # noqa: F811
    c = ledger.client
    r = c.put(f"/api/accounts/{A_BTC}", json={"name": "River"})
    assert r.status_code == 200, r.text
    r = c.put(f"/api/transactions/{rows['buy2023']}", json={"to_account_id": B_BTC})
    assert refusal(r) == "Not enough BTC to sell 1.00000000 BTC from River BTC on 2025-06-01"


def test_the_ai_imports_preview_names_it_before_its_hint_about_row_order(ledger):  # noqa: F811
    row = {"date": "2025-06-01T12:00:00Z", "type": "Sell", "amount": "1", "from_account": "Exchange BTC",
           "to_account": "Exchange USD", "proceeds_usd": "60000"}
    result = ledger.client.post("/api/import/entries/preview", json={"rows": [row]}).json()["results"][0]
    assert result["status"] != "ready", result
    assert any("Not enough BTC to sell 1.00000000 BTC from Exchange BTC on 2025-06-01. Rows are saved by date"
               in error for error in result["errors"]), result
