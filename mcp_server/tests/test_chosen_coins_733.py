"""
The connector chooses coins (#711, step C5 #733; the owner's Q4): a row
leaving one of the user's wallets may name the coins the user says they
chose by the time they left (chosen_coins: each Buy or Deposit by its
transaction id, and the BTC from it), the preview says which coins each
such row takes and which the wallet holds then, list_transactions shows a
choice and when it was saved, update_transaction changes it ([] for oldest
first), and get_coins_moved shows the coins a saved transaction moves. An
edit that changes what leaves a row with a choice, without the coins, is
the tool's answer (saved: false, what to send), never an error.
"""

import pytest
from sqlalchemy.orm import sessionmaker

from backend.services import account as account_service
from test_server import backend_db, call, mcp_client  # noqa: F401  (fixtures)

pytestmark = pytest.mark.anyio

OLD = {"date": "2023-01-10T12:00:00Z", "type": "Deposit", "amount": "0.3", "from_account": "External",
       "to_account": "Wallet", "source": "MyBTC", "cost_basis_usd": "300", "acquired_at": "2017-03-01"}
NEW = {**OLD, "date": "2025-01-15T12:00:00Z", "amount": "0.5", "cost_basis_usd": "45000", "acquired_at": None}
SPENT = {"date": "2025-07-01T12:00:00Z", "type": "Withdrawal", "amount": "0.01", "from_account": "Wallet",
         "to_account": "External", "purpose": "Spent", "proceeds_usd": "1000", "fee_amount": "0.0001",
         "fee_currency": "BTC", "fee_usd": "5"}


@pytest.fixture
def anyio_backend():
    return "asyncio"


async def _acquired(mcp_client) -> tuple[int, int]:  # noqa: F811
    added = await call(mcp_client, "add_transactions", {"transactions": [OLD, {k: v for k, v in NEW.items() if v}]})
    return tuple(c["id"] for c in added["created"])


async def test_a_spend_of_the_coins_the_user_chose_is_previewed_added_and_listed(mcp_client):  # noqa: F811
    old, new = await _acquired(mcp_client)
    spent = {**SPENT, "chosen_coins": [{"acquired_txn_id": new, "btc": "0.0101"}]}
    preview = await call(mcp_client, "preview_transactions", {"transactions": [spent]})
    seen = preview["results"][0]["simulated"]["coins"]
    assert [(line["acquired_txn_id"], line["btc"]) for line in seen["takes"]] == [(new, "0.01010000")]
    assert [(line["acquired_txn_id"], line["acquired"], line["term"]) for line in seen["held"]] == [
        (old, "2017-03-01", "LONG"), (new, "2025-01-15", "SHORT")]

    added = await call(mcp_client, "add_transactions", {"transactions": [spent]})
    spent_id = added["created"][0]["id"]
    assert added["created"][0]["holding_period"] == "SHORT"  # the 2025 coins, not the 2017 ones
    [listed] = (await call(mcp_client, "list_transactions", {"type": "Withdrawal"}))["transactions"]
    assert listed["id"] == spent_id
    assert listed["chosen_coins"] == [{"acquired_txn_id": new, "btc": "0.01010000"}]
    assert listed["coins_chosen_at"]


async def test_an_edit_changes_the_coins_and_sets_them_back_to_oldest_first(mcp_client):  # noqa: F811
    old, new = await _acquired(mcp_client)
    spent = {**SPENT, "chosen_coins": [{"acquired_txn_id": new, "btc": "0.0101"}]}
    spent_id = (await call(mcp_client, "add_transactions", {"transactions": [spent]}))["created"][0]["id"]

    updated = await call(mcp_client, "update_transaction", {
        "transaction_id": spent_id, "chosen_coins": [{"acquired_txn_id": old, "btc": "0.0101"}]})
    assert updated["chosen_coins"] == [{"acquired_txn_id": old, "btc": "0.01010000"}]
    assert updated["holding_period"] == "LONG"

    updated = await call(mcp_client, "update_transaction", {"transaction_id": spent_id, "chosen_coins": []})
    assert "chosen_coins" not in updated and "coins_chosen_at" not in updated


# The past-year question's line about a choice (#711, 6.2) reaches the user
# through the AI too (#1095): the tool's answer carries it, with a word to
# show it

COINS_CHOSEN = "A choice of coins counts only if you made it by the time they left and your records show it."
FILED_COINS = "This can change which coins your filed returns used, so check those years against what you filed."


async def test_a_choice_made_in_an_earlier_tax_year_brings_bitcointxs_line_to_show(mcp_client, tax_year):  # noqa: F811
    _, new = await _acquired(mcp_client)
    spent_id = (await call(mcp_client, "add_transactions", {"transactions": [SPENT]}))["created"][0]["id"]
    tax_year(2026)
    change = {"transaction_id": spent_id, "chosen_coins": [{"acquired_txn_id": new, "btc": "0.0101"}]}
    asked = await call(mcp_client, "update_transaction", change)
    assert asked["saved"] is False and asked["coins_chosen"] == COINS_CHOSEN
    assert "filed_coins" not in asked
    assert asked["to_confirm"].endswith("Show the user coins_chosen too, word for word.")
    updated = await call(mcp_client, "update_transaction", {**change, "confirm": asked["confirm"]})
    assert updated["chosen_coins"] == [{"acquired_txn_id": new, "btc": "0.01010000"}]


@pytest.mark.parametrize("said, shown", [
    ({}, ""),
    ({"filed_coins": FILED_COINS}, " Show the user filed_coins too, word for word."),
    ({"coins_chosen": COINS_CHOSEN}, " Show the user coins_chosen too, word for word."),
    ({"coins_chosen": COINS_CHOSEN, "filed_coins": FILED_COINS},
     " Show the user filed_coins and coins_chosen too, word for word."),
    ({"coins_chosen": None, "filed_coins": ""}, ""),  # an older BitcoinTX, or a key with nothing in it
], ids=["neither", "the Transfer's", "the choice's", "both", "empty"])
def test_the_answer_carries_each_sentence_only_when_the_warning_has_it(said, shown):
    from btctx_mcp import server

    warning = {"detail": "This changes…", "years": [2025], "changes": [], "pending": [], "recalc_error": None,
               "exact": True, "why_not_exact": None, "timezone": "UTC", "confirm": "f" * 64, **said}
    asked = server._asks(warning, "update_transaction")
    plain = server._asks({k: v for k, v in warning.items() if k not in said}, "update_transaction")
    assert {k: v for k, v in asked.items() if k not in plain} == {k: v for k, v in said.items() if v}
    assert asked["to_confirm"] == plain["to_confirm"] + shown
    assert list(asked) == ["saved", "detail", "years", "changes", "pending", "recalc_error", "exact",
                           "why_not_exact", "timezone", "confirm",
                           *(k for k in ("filed_coins", "coins_chosen") if said.get(k)), "to_confirm"]


def test_the_guide_says_to_show_the_choices_line():
    from btctx_mcp.guide import LEDGER_GUIDE

    assert "coins_chosen, about when a choice of coins counts" in " ".join(LEDGER_GUIDE.split())


async def test_an_edit_that_changes_what_leaves_says_to_choose_the_coins_again(mcp_client):  # noqa: F811
    _, new = await _acquired(mcp_client)
    spent = {**SPENT, "chosen_coins": [{"acquired_txn_id": new, "btc": "0.0101"}]}
    spent_id = (await call(mcp_client, "add_transactions", {"transactions": [spent]}))["created"][0]["id"]

    answer = await call(mcp_client, "update_transaction", {"transaction_id": spent_id, "amount": "0.02"})
    assert answer["saved"] is False
    assert answer["detail"].startswith(f"Transaction {spent_id} has coins chosen for 0.01010000 BTC leaving Wallet")
    assert "chosen_coins" in answer["to_go_on"]
    # One spelling for oldest first, the one the tool can send (#797)
    for words in (answer["detail"], answer["to_go_on"]):
        assert "set it back to oldest first (chosen_coins: [])" in words and "null" not in words, words

    updated = await call(mcp_client, "update_transaction", {
        "transaction_id": spent_id, "amount": "0.02", "chosen_coins": [{"acquired_txn_id": new, "btc": "0.0201"}]})
    assert updated["amount"].startswith("0.02") and updated["chosen_coins"][0]["btc"] == "0.02010000"


async def test_get_coins_moved_shows_what_a_saved_transfer_moves(mcp_client, backend_db):  # noqa: F811
    with sessionmaker(bind=backend_db)() as db:
        account_service.add_account(db, "wallet", "Cold Storage")
    _, new = await _acquired(mcp_client)
    move = {"date": "2025-06-01T12:00:00Z", "type": "Transfer", "amount": "0.05", "from_account": "Wallet",
            "to_account": "Cold Storage", "fee_amount": "0", "fee_currency": "BTC",
            "chosen_coins": [{"acquired_txn_id": new, "btc": "0.05"}]}
    move_id = (await call(mcp_client, "add_transactions", {"transactions": [move]}))["created"][0]["id"]
    moved = await call(mcp_client, "get_coins_moved", {"transaction_id": move_id})
    assert [(c["acquired"][:10], c["btc"]) for c in moved["coins"]] == [("2025-01-15", "0.05000000")]
    # Where each purchase was made, never where its coins are now (#797)
    assert [(h["kind"], h["acquired_in"]) for h in moved["held"]] == [("Deposit", "Wallet"), ("Deposit", "Wallet")]
    assert all("account" not in h for h in moved["held"])


async def test_the_guide_says_when_coins_may_be_chosen():
    """Q4: what the user chose at the time, never a choice suggested after
    the fact to lower tax; exchanges oldest first."""
    from btctx_mcp.guide import LEDGER_GUIDE

    flat = " ".join(LEDGER_GUIDE.split())
    assert "can't record coins the user identified" not in flat
    for words in ("chosen_coins", "they chose those coins by the time they left", "Never pick coins for them",
                  "Never suggest choosing coins after the fact to lower their tax", "Never on an exchange",
                  "get_coins_moved", "acquired_in: the account it was bought or deposited into"):
        assert words in flat, words
