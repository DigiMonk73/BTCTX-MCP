"""
The past-year question says one more sentence for a bitcoin Transfer dated
before 2025 that a write adds, edits or deletes (#1040). 1.x kept every wallet's and
exchange's coins in one pool, and a return for a tax year up to 2024 may
have been filed from it; 2.0 keeps each wallet's and each exchange's own
coins, so a Transfer dated back there can make BitcoinTX work an old sale
out from other coins than the filed return used (Rev. Proc. 2024-28). The
409 carries the sentence as `filed_coins`, and only then: the form's add,
edit and delete, an import's rows and the AI's. Every other 409 stays as it
was.

The ledger is B6c's (test_past_year_other_writes_353: a deposit in 2024,
sales in 2024 and 2025, a deposit in 2026; this tax year 2026).
"""

import pytest

from backend.schemas.entry_import import PastYearWarning
from backend.services import past_years
from backend.tests.test_past_year_other_writes_353 import (  # noqa: F401  (ledger: a fixture)
    BANK, EXCHANGE_BTC, EXCHANGE_USD, EXTERNAL, OLD_ROW, RIVER_OLD, WALLET, ai_import, ledger, river, save_timezone,
    stored,
)

LINE = "This can change which coins your filed returns used, so check those years against what you filed."
IN_2024, IN_2025 = "2024-03-01T12:00:00Z", "2025-02-01T12:00:00Z"


def transfer(when: str, amount: str = "0.1", **changed) -> dict:
    """A Transfer from the exchange to the wallet as the form sends it; its
    network fee is a disposal, so its year's figures change."""
    return {"type": "Transfer", "timestamp": when, "from_account_id": EXCHANGE_BTC, "to_account_id": WALLET,
            "amount": amount, "fee_amount": "0.0001", "fee_currency": "BTC", **changed}


def row(when: str, **changed) -> dict:
    """The same Transfer as an import's row."""
    return {"date": when, "type": "Transfer", "amount": "0.1", "from_account": "Exchange BTC",
            "to_account": "Wallet", "fee_amount": "0.0001", "fee_currency": "BTC", **changed}


def asked(r) -> dict:
    assert r.status_code == 409, r.text
    return r.json()


def add(client, body: dict) -> int:
    """Saved, past its question."""
    first = client.post("/api/transactions", json=body)
    r = client.post("/api/transactions", json=body, params={"confirm": asked(first)["confirm"]})
    assert r.status_code == 200, r.text
    return r.json()["id"]


# The form's add


def test_a_transfer_added_before_2025_brings_the_sentence_and_its_confirm_saves(ledger):  # noqa: F811
    client, _ = ledger
    before = stored(client)
    body = asked(client.post("/api/transactions", json=transfer(IN_2024)))
    assert body["filed_coins"] == LINE
    assert body["detail"].startswith("This changes the figures of tax year")  # the question itself, as agreed
    assert stored(client) == before
    r = client.post("/api/transactions", json=transfer(IN_2024), params={"confirm": body["confirm"]})
    assert r.status_code == 200, r.text


def test_a_transfer_added_in_2025_or_later_brings_none(ledger):  # noqa: F811
    client, _ = ledger
    assert "filed_coins" not in asked(client.post("/api/transactions", json=transfer(IN_2025)))


@pytest.mark.parametrize("body", [
    {"type": "Sell", "from_account_id": EXCHANGE_BTC, "to_account_id": EXCHANGE_USD, "amount": "0.1",
     "timestamp": IN_2024, "proceeds_usd": "6000", "fee_amount": "0"},
    {"type": "Deposit", "from_account_id": EXTERNAL, "to_account_id": EXCHANGE_BTC, "amount": "0.1",
     "timestamp": "2024-01-05T12:00:00Z", "source": "MyBTC", "cost_basis_usd": "100", "fee_amount": "0"},
    {"type": "Withdrawal", "from_account_id": EXCHANGE_BTC, "to_account_id": EXTERNAL, "amount": "0.1",
     "timestamp": IN_2024, "purpose": "Spent", "proceeds_usd": "6000", "fee_amount": "0", "fee_currency": "BTC"},
], ids=["Sell", "Deposit", "Withdrawal"])
def test_another_type_added_before_2025_brings_none(ledger, body):  # noqa: F811
    client, _ = ledger
    assert "filed_coins" not in asked(client.post("/api/transactions", json=body))


def test_before_2025_is_read_in_the_tax_timezone(ledger):  # noqa: F811
    """03:00 UTC on 1 January 2025 is still 2024 in Chicago."""
    client, _ = ledger
    new_years_night = "2025-01-01T03:00:00Z"
    assert "filed_coins" not in asked(client.post("/api/transactions", json=transfer(new_years_night)))
    r = save_timezone(client, "America/Chicago")
    if r.status_code == 409:
        r = save_timezone(client, "America/Chicago", {"confirm": r.json()["confirm"]})
    assert r.status_code == 200, r.text
    assert asked(client.post("/api/transactions", json=transfer(new_years_night)))["filed_coins"] == LINE


def test_past_the_budget_the_question_by_date_says_it_too_and_its_confirm_saves(ledger, monkeypatch):  # noqa: F811
    client, _ = ledger
    monkeypatch.setattr(past_years, "DRY_RUN_SECONDS", 0)
    assert "filed_coins" not in asked(client.post("/api/transactions", json=transfer(IN_2025)))
    assert asked(ai_import(client, [row(IN_2024)]))["filed_coins"] == LINE
    body = asked(client.post("/api/transactions", json=transfer(IN_2024)))
    assert (body["exact"], body["filed_coins"]) == (False, LINE)
    r = client.post("/api/transactions", json=transfer(IN_2024), params={"confirm": body["confirm"]})
    assert r.status_code == 200, r.text  # the save works the sentence out as the question did


# The form's edit


@pytest.fixture
def transfers(ledger):  # noqa: F811
    """The ledger with a Transfer saved in 2024 and one in 2025."""
    client, rows = ledger
    return client, {**rows, "2024": add(client, transfer(IN_2024)), "2025": add(client, transfer(IN_2025))}


@pytest.mark.parametrize("which, change", [
    ("2024", {"amount": "0.2"}),  # one dated before 2025, edited
    ("2025", {"timestamp": "2024-05-01T12:00:00Z"}),  # moved back before 2025
    ("2024", {"timestamp": "2025-05-01T12:00:00Z"}),  # it was one before 2025
    ("2024", {"type": "Withdrawal", "to_account_id": EXTERNAL, "purpose": "Spent", "proceeds_usd": "6000"}),
], ids=["its amount", "moved back", "moved out", "no longer a Transfer"])
def test_a_transfer_before_2025_edited_brings_the_sentence(transfers, which, change):
    client, rows = transfers
    assert asked(client.put(f"/api/transactions/{rows[which]}", json=change))["filed_coins"] == LINE


def test_a_row_made_a_transfer_before_2025_brings_the_sentence(ledger):  # noqa: F811
    client, _ = ledger
    spent = add(client, {"type": "Withdrawal", "from_account_id": EXCHANGE_BTC, "to_account_id": EXTERNAL,
                         "amount": "0.1", "timestamp": IN_2024, "purpose": "Spent", "proceeds_usd": "6000",
                         "fee_amount": "0.0001", "fee_currency": "BTC"})
    body = asked(client.put(f"/api/transactions/{spent}", json={
        "type": "Transfer", "to_account_id": WALLET, "purpose": None, "proceeds_usd": None}))
    assert body["filed_coins"] == LINE


def test_other_edits_bring_none(transfers):
    client, rows = transfers
    assert "filed_coins" not in asked(client.put(f"/api/transactions/{rows['2025']}", json={"amount": "0.2"}))
    assert "filed_coins" not in asked(client.put(f"/api/transactions/{rows['deposit 2024']}",
                                                 json={"cost_basis_usd": "2000"}))


# A delete (the owner, 2026-12-02: a deleted one too)


def test_a_transfer_before_2025_deleted_brings_the_sentence_and_its_confirm_deletes(transfers):
    client, rows = transfers
    body = asked(client.delete(f"/api/transactions/{rows['2024']}"))
    assert body["filed_coins"] == LINE
    r = client.delete(f"/api/transactions/{rows['2024']}", params={"confirm": body["confirm"]})
    assert r.status_code == 204, r.text
    assert client.get(f"/api/transactions/{rows['2024']}").status_code == 404


def test_past_the_budget_a_delete_says_it_too_and_its_confirm_deletes(transfers, monkeypatch):
    client, rows = transfers
    monkeypatch.setattr(past_years, "DRY_RUN_SECONDS", 0)
    body = asked(client.delete(f"/api/transactions/{rows['2024']}"))
    assert (body["exact"], body["filed_coins"]) == (False, LINE)
    r = client.delete(f"/api/transactions/{rows['2024']}", params={"confirm": body["confirm"]})
    assert r.status_code == 204, r.text
    assert client.get(f"/api/transactions/{rows['2024']}").status_code == 404


def test_another_delete_brings_none(transfers):
    client, rows = transfers
    assert "filed_coins" not in asked(client.delete(f"/api/transactions/{rows['2025']}"))
    assert "filed_coins" not in asked(client.delete(f"/api/transactions/{rows['sale 2024']}"))


def test_a_dollar_transfer_before_2025_is_deleted_at_once(ledger):  # noqa: F811
    """No coins move: it saves and goes with no question at all."""
    client, _ = ledger
    r = client.post("/api/transactions", json={
        "type": "Transfer", "timestamp": IN_2024, "from_account_id": BANK, "to_account_id": EXCHANGE_USD,
        "amount": "500", "fee_amount": "0"})
    assert r.status_code == 200, r.text
    assert client.delete(f"/api/transactions/{r.json()['id']}").status_code == 204


# An import's rows: the AI's batch, River's file


def test_an_import_with_a_transfer_before_2025_brings_the_sentence(ledger):  # noqa: F811
    client, _ = ledger
    body = asked(ai_import(client, [row(IN_2024)]))
    assert body["filed_coins"] == LINE
    assert ai_import(client, [row(IN_2024)], step="preview").json()["past_years"] == body
    assert asked(ai_import(client, [OLD_ROW, row(IN_2024), row(IN_2025)]))["filed_coins"] == LINE
    r = ai_import(client, [row(IN_2024)], {"confirm": body["confirm"]})
    assert r.status_code == 200, r.text


def test_the_previews_schema_still_names_every_field():
    """What the API describes of the preview's question (the review's
    find: a serializer of the model's own emptied it)."""
    properties = PastYearWarning.model_json_schema(mode="serialization")["properties"]
    assert {"detail", "years", "changes", "pending", "recalc_error", "exact", "why_not_exact", "timezone",
            "filed_coins", "confirm"} == set(properties)


def test_an_import_without_one_brings_none(ledger):  # noqa: F811
    client, _ = ledger
    assert "filed_coins" not in asked(ai_import(client, [OLD_ROW]))
    assert "filed_coins" not in asked(ai_import(client, [OLD_ROW, row(IN_2025)]))


def test_a_dollar_transfer_before_2025_brings_none(ledger):  # noqa: F811
    """Dollars from the bank to the exchange are no one's coins."""
    client, _ = ledger
    dollars = {"date": IN_2024, "type": "Transfer", "amount": "500", "from_account": "Bank",
               "to_account": "Exchange USD"}
    assert "filed_coins" not in asked(ai_import(client, [OLD_ROW, dollars]))


def test_a_transfer_the_duplicate_check_leaves_out_brings_none(ledger):  # noqa: F811
    """A Transfer already in the ledger isn't saved again: nothing of it changes."""
    client, _ = ledger
    saved = ai_import(client, [row(IN_2024)], {"confirm": asked(ai_import(client, [row(IN_2024)]))["confirm"]})
    assert saved.status_code == 200, saved.text
    assert "filed_coins" not in asked(ai_import(client, [OLD_ROW, row(IN_2024)]))


def test_rivers_file_with_a_transfer_before_2025_brings_the_sentence(ledger):  # noqa: F811
    client, _ = ledger
    moved = {"row_number": 3, **row(IN_2024)}
    assert asked(river(client, [RIVER_OLD, moved]))["filed_coins"] == LINE
    assert "filed_coins" not in asked(river(client, [RIVER_OLD]))
