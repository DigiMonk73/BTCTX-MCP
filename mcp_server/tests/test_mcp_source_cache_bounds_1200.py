"""
#1200: AI connector hardening and follow-ups from #1155 / #1159:
1. `update_transaction` enforces BTC-deposit `source` before calling PUT
   (converting a USD deposit, Buy, Transfer, Sell or Withdrawal into a BTC
   deposit, or editing a legacy blank-source BTC deposit, without `source`),
   while preserving existing sourced BTC deposits.
2. Sourceless Deposit rows in `preview_transactions` and `add_transactions`
   refresh the account cache before checking `to_account`, so an account
   deleted and recreated with the same name and another currency can't slip
   past (or be falsely refused).
3. Negative optional USD/fee fields and non-positive `update_transaction.amount`
   are rejected at the connector boundary before any HTTP call, while zero
   stays allowed on optional USD/fee fields.
"""

from decimal import Decimal
import json

import pytest
from mcp import Client
from sqlalchemy.orm import sessionmaker

from backend.models.transaction import Transaction
from backend.services import account as account_service
from btctx_mcp import server
from test_account_names_350 import Recording, add, connect, paths, rename, seen  # noqa: F401
from test_btc_deposit_source_1155 import (
    BTC_DEPOSIT_NO_SOURCE,
    EXPECTED_REFUSAL_PARTS,
    USD_DEPOSIT_NO_SOURCE,
)
from test_server import BUY, TO_COLD, backend_db, call  # noqa: F401

pytestmark = pytest.mark.anyio


@pytest.fixture
def anyio_backend():
    return "asyncio"


def _assert_refused_as_sourceless_btc_deposit(text: str) -> None:
    for part in EXPECTED_REFUSAL_PARTS:
        assert part in text, f"missing {part!r} in {text!r}"


def _json_schemas(schema: dict) -> list[dict]:
    """The non-null branches of a JSON schema property (handling anyOf)."""
    if "anyOf" in schema:
        return [branch for branch in schema["anyOf"] if branch.get("type") != "null"]
    return [schema]


@pytest.mark.parametrize("stored_source", [None, "N/A", "Income"])
@pytest.mark.parametrize("target_account", ["Wallet", "Exchange BTC", "Coldcard"])
async def test_update_usd_deposit_into_btc_deposit_without_source_is_refused(
    backend_db, seen, stored_source, target_account  # noqa: F811
):
    add(backend_db, "wallet", "Coldcard")
    added = await call(seen.mcp, "add_transactions", {"transactions": [USD_DEPOSIT_NO_SOURCE]})
    tx_id = added["created"][0]["id"]
    with sessionmaker(bind=backend_db)() as db:
        db.get(Transaction, tx_id).source = stored_source
        db.commit()

    seen.seen.clear()
    text = await call(
        seen.mcp,
        "update_transaction",
        {"transaction_id": tx_id, "to_account": target_account, "cost_basis_usd": "3000.00"},
        expect_error=True,
    )
    _assert_refused_as_sourceless_btc_deposit(text)
    assert paths(seen, "PUT") == []
    with sessionmaker(bind=backend_db)() as db:
        saved = db.get(Transaction, tx_id)
        assert saved.to_account_id == 1
        assert saved.source == stored_source

    # Explicit source (including N/A on purpose) is accepted
    explicit_source = "N/A" if stored_source is None else "MyBTC"
    updated = await call(
        seen.mcp,
        "update_transaction",
        {
            "transaction_id": tx_id,
            "to_account": target_account,
            "cost_basis_usd": "3000.00",
            "source": explicit_source,
        },
    )
    assert updated["to"] == target_account
    with sessionmaker(bind=backend_db)() as db:
        saved = db.get(Transaction, tx_id)
        assert saved.source == explicit_source


async def test_update_buy_transfer_sell_or_withdrawal_into_btc_deposit_without_source_is_refused(
    backend_db, seen  # noqa: F811
):
    rows = [
        {**BUY, "fee_amount": "0"},
        {**TO_COLD, "amount": "0.005"},
        {
            "date": "2024-02-01T12:00:00Z",
            "type": "Sell",
            "amount": "0.002",
            "from_account": "Exchange BTC",
            "to_account": "Exchange USD",
            "proceeds_usd": "100.00",
        },
        {
            "date": "2024-02-02T12:00:00Z",
            "type": "Withdrawal",
            "amount": "0.001",
            "from_account": "Wallet",
            "to_account": "External",
            "purpose": "Spent",
            "proceeds_usd": "50.00",
        },
    ]
    created = (await call(seen.mcp, "add_transactions", {"transactions": rows}))["created"]
    buy_id, transfer_id, sell_id, withdrawal_id = [row["id"] for row in created]

    # Give the Buy a leftover stored source to verify conversions still check
    # the original type rather than blindly keeping any stored source (#1217 item 7).
    with sessionmaker(bind=backend_db)() as db:
        db.get(Transaction, buy_id).source = "Income"
        db.commit()

    cases = [
        # Buy & Transfer already have a BTC to_account, so omitting to_account still targets BTC
        (buy_id, {"type": "Deposit", "from_account": "External"}),
        (transfer_id, {"type": "Deposit", "from_account": "External", "cost_basis_usd": "200.00"}),
        (sell_id, {"type": "Deposit", "from_account": "External", "to_account": "Wallet", "cost_basis_usd": "100.00"}),
        (
            withdrawal_id,
            {"type": "Deposit", "from_account": "External", "to_account": "Wallet", "cost_basis_usd": "50.00"},
        ),
    ]
    for tx_id, edit in cases:
        seen.seen.clear()
        text = await call(seen.mcp, "update_transaction", {"transaction_id": tx_id, **edit}, expect_error=True)
        _assert_refused_as_sourceless_btc_deposit(text)
        assert paths(seen, "PUT") == []

    # Converting the Buy with an explicit source succeeds
    updated = await call(
        seen.mcp,
        "update_transaction",
        {"transaction_id": buy_id, "type": "Deposit", "from_account": "External", "source": "MyBTC"},
    )
    assert updated["type"] == "Deposit" and updated["source"] == "MyBTC"


@pytest.mark.parametrize("existing_source", ["MyBTC", "N/A", "mining"])
async def test_update_existing_sourced_btc_deposit_without_resending_source_still_succeeds(
    backend_db, seen, existing_source  # noqa: F811
):
    add(backend_db, "wallet", "Coldcard")
    seed_source = "MyBTC" if existing_source == "mining" else existing_source
    dep = {**BTC_DEPOSIT_NO_SOURCE, "source": seed_source}
    tx_id = (await call(seen.mcp, "add_transactions", {"transactions": [dep]}))["created"][0]["id"]
    if existing_source == "mining":
        with sessionmaker(bind=backend_db)() as db:
            db.get(Transaction, tx_id).source = "mining"
            db.commit()

    # Editing amount alone keeps existing source
    updated = await call(seen.mcp, "update_transaction", {"transaction_id": tx_id, "amount": "0.06"})
    assert Decimal(updated["amount"]) == Decimal("0.06")
    # Moving to another BTC wallet without resending source also succeeds
    moved = await call(seen.mcp, "update_transaction", {"transaction_id": tx_id, "to_account": "Coldcard"})
    assert moved["to"] == "Coldcard"
    with sessionmaker(bind=backend_db)() as db:
        assert db.get(Transaction, tx_id).source == existing_source


@pytest.mark.parametrize("blank_source", [None, "", "   "])
async def test_update_legacy_blank_source_btc_deposit_without_source_is_refused(
    backend_db, seen, blank_source  # noqa: F811
):
    add(backend_db, "wallet", "Coldcard")
    dep = {**BTC_DEPOSIT_NO_SOURCE, "source": "N/A"}
    tx_id = (await call(seen.mcp, "add_transactions", {"transactions": [dep]}))["created"][0]["id"]
    with sessionmaker(bind=backend_db)() as db:
        db.get(Transaction, tx_id).source = blank_source
        db.commit()

    for edit in ({"amount": "0.06"}, {"to_account": "Coldcard"}):
        seen.seen.clear()
        text = await call(seen.mcp, "update_transaction", {"transaction_id": tx_id, **edit}, expect_error=True)
        _assert_refused_as_sourceless_btc_deposit(text)
        assert paths(seen, "PUT") == []

    # Converting a legacy blank-source BTC deposit into a Buy needs no source
    as_buy = await call(
        seen.mcp,
        "update_transaction",
        {
            "transaction_id": tx_id,
            "type": "Buy",
            "from_account": "Bank",
            "to_account": "Exchange BTC",
            "cost_basis_usd": "3000.00",
        },
    )
    assert as_buy["type"] == "Buy"

    # Converting a legacy blank-source BTC deposit into a USD deposit needs no source
    with sessionmaker(bind=backend_db)() as db:
        row = db.get(Transaction, tx_id)
        row.type = "Deposit"
        row.from_account_id = 99
        row.to_account_id = 2
        row.source = blank_source
        db.commit()
    as_usd = await call(seen.mcp, "update_transaction", {"transaction_id": tx_id, "to_account": "Bank"})
    assert as_usd["to"] == "Bank"
    # Converting it back to BTC with an explicit source succeeds
    as_btc = await call(
        seen.mcp,
        "update_transaction",
        {"transaction_id": tx_id, "to_account": "Wallet", "cost_basis_usd": "3000.00", "source": "N/A"},
    )
    assert as_btc["to"] == "Wallet"
    with sessionmaker(bind=backend_db)() as db:
        assert db.get(Transaction, tx_id).source == "N/A"


@pytest.mark.parametrize("status", [403, 404])
async def test_update_on_1x_server_refuses_sourceless_btc_deposit_conversion(
    backend_db, status  # noqa: F811
):
    transport = Recording(answers={"/api/accounts/": (status, "Not Found")})
    btctx = await connect(backend_db, transport)
    try:
        async with Client(server.mcp) as client:
            tx_id = (await call(client, "add_transactions", {"transactions": [USD_DEPOSIT_NO_SOURCE]}))["created"][0][
                "id"
            ]
            transport.seen.clear()
            text = await call(
                client,
                "update_transaction",
                {"transaction_id": tx_id, "to_account": "Wallet", "cost_basis_usd": "3000.00"},
                expect_error=True,
            )
            _assert_refused_as_sourceless_btc_deposit(text)
            assert paths(transport, "PUT") == []

            # USD-to-USD update still needs no source
            moved_usd = await call(client, "update_transaction", {"transaction_id": tx_id, "to_account": "Exchange USD"})
            assert moved_usd["to"] == "Exchange USD"

            # Explicit source to BTC succeeds
            moved_btc = await call(
                client,
                "update_transaction",
                {"transaction_id": tx_id, "to_account": "Wallet", "cost_basis_usd": "3000.00", "source": "MyBTC"},
            )
            assert moved_btc["to"] == "Wallet" and moved_btc["source"] == "MyBTC"
    finally:
        server.set_client(None)
        await btctx.aclose()


async def test_update_legacy_blank_source_deposit_in_newly_added_btc_account_refreshes_cache(
    backend_db, seen  # noqa: F811
):
    # Warm the account cache before River exists
    await call(seen.mcp, "preview_transactions", {"transactions": [USD_DEPOSIT_NO_SOURCE]})
    [_river_usd, river_btc] = add(backend_db, "exchange", "River")

    # Add a legacy blank-source deposit into River BTC behind the connector's back
    dep = {**BTC_DEPOSIT_NO_SOURCE, "source": "N/A"}
    tx_id = (await call(seen.mcp, "add_transactions", {"transactions": [dep]}))["created"][0]["id"]
    with sessionmaker(bind=backend_db)() as db:
        row = db.get(Transaction, tx_id)
        row.to_account_id = river_btc
        row.source = None
        db.commit()

    # Cache is still the stale 2.0 list from before River was added
    assert not server._accounts["names"].is_btc(river_btc)
    seen.seen.clear()
    text = await call(seen.mcp, "update_transaction", {"transaction_id": tx_id, "amount": "0.06"}, expect_error=True)
    _assert_refused_as_sourceless_btc_deposit(text)
    assert paths(seen, "PUT") == []
    assert "/api/accounts/" in paths(seen, "GET")


async def test_update_with_stale_usd_account_replaced_by_btc_account_is_refused(
    backend_db, seen  # noqa: F811
):
    """Cached USD account deleted and recreated as a BTC wallet with the same
    name: update_transaction refreshes accounts and refuses sourceless Deposit."""
    [old_stash] = add(backend_db, "bank", "Stash")
    tx_id = (await call(seen.mcp, "add_transactions", {"transactions": [USD_DEPOSIT_NO_SOURCE]}))["created"][0]["id"]
    # Warm cache while Stash is a USD bank
    await call(seen.mcp, "preview_transactions", {"transactions": [{**USD_DEPOSIT_NO_SOURCE, "to_account": "Stash"}]})

    with sessionmaker(bind=backend_db)() as db:
        account_service.delete_account(db, old_stash)
    add(backend_db, "wallet", "Stash")

    seen.seen.clear()
    text = await call(
        seen.mcp,
        "update_transaction",
        {"transaction_id": tx_id, "to_account": "Stash", "cost_basis_usd": "3000.00"},
        expect_error=True,
    )
    _assert_refused_as_sourceless_btc_deposit(text)
    assert paths(seen, "PUT") == []


@pytest.mark.parametrize("tool", ["preview_transactions", "add_transactions"])
async def test_stale_usd_account_replaced_by_btc_account_with_same_name_is_refused(
    backend_db, seen, tool  # noqa: F811
):
    """Cached USD account deleted and recreated as a BTC wallet with the same
    name: a sourceless Deposit must refresh the account list and refuse."""
    [old_stash] = add(backend_db, "bank", "Stash")
    # Warm cache while Stash is a USD bank
    await call(seen.mcp, "preview_transactions", {"transactions": [{**USD_DEPOSIT_NO_SOURCE, "to_account": "Stash"}]})

    with sessionmaker(bind=backend_db)() as db:
        account_service.delete_account(db, old_stash)
    add(backend_db, "wallet", "Stash")

    seen.seen.clear()
    text = await call(
        seen.mcp,
        tool,
        {"transactions": [{**BTC_DEPOSIT_NO_SOURCE, "to_account": "Stash"}]},
        expect_error=True,
    )
    _assert_refused_as_sourceless_btc_deposit(text)
    assert paths(seen, "POST") == []
    assert "/api/accounts/" in paths(seen, "GET")
    assert (await call(seen.mcp, "list_transactions"))["total_matching"] == 0

    # Also when the sourceless deposit is row 2 after an earlier valid row (#1217 item 7):
    # re-warm with a fresh USD bank replaced by a BTC wallet so cache is stale again.
    [old_stash2] = add(backend_db, "bank", "StashTwo")
    await call(seen.mcp, "preview_transactions", {"transactions": [{**USD_DEPOSIT_NO_SOURCE, "to_account": "StashTwo"}]})
    with sessionmaker(bind=backend_db)() as db:
        account_service.delete_account(db, old_stash2)
    add(backend_db, "wallet", "StashTwo")

    seen.seen.clear()
    text_batch = await call(
        seen.mcp,
        tool,
        {
            "transactions": [
                {**BUY, "fee_amount": "0"},
                {**BTC_DEPOSIT_NO_SOURCE, "date": "2024-02-01T12:00:00Z", "to_account": "StashTwo"},
            ],
        },
        expect_error=True,
    )
    assert "Row 2:" in text_batch
    _assert_refused_as_sourceless_btc_deposit(text_batch)
    assert paths(seen, "POST") == []
    assert "/api/accounts/" in paths(seen, "GET")
    assert (await call(seen.mcp, "list_transactions"))["total_matching"] == 0

    # With an explicit source it succeeds
    res = await call(
        seen.mcp,
        tool,
        {"transactions": [{**BTC_DEPOSIT_NO_SOURCE, "to_account": "Stash", "source": "MyBTC"}]},
    )
    if tool == "preview_transactions":
        assert res["results"][0]["status"] == "ready"
    else:
        assert res["imported_count"] == 1


@pytest.mark.parametrize("tool", ["preview_transactions", "add_transactions"])
async def test_stale_btc_account_replaced_by_usd_account_with_same_name_is_allowed(
    backend_db, seen, tool  # noqa: F811
):
    """Cached BTC wallet deleted and recreated as a USD bank with the same
    name: a sourceless Deposit must refresh and allow the USD deposit."""
    [old_stash] = add(backend_db, "wallet", "Stash")
    # Warm cache while Stash is a BTC wallet
    await call(
        seen.mcp,
        "preview_transactions",
        {"transactions": [{**BTC_DEPOSIT_NO_SOURCE, "to_account": "Stash", "source": "MyBTC"}]},
    )

    with sessionmaker(bind=backend_db)() as db:
        account_service.delete_account(db, old_stash)
    add(backend_db, "bank", "Stash")

    seen.seen.clear()
    res = await call(seen.mcp, tool, {"transactions": [{**USD_DEPOSIT_NO_SOURCE, "to_account": "Stash"}]})
    assert "/api/accounts/" in paths(seen, "GET")
    if tool == "preview_transactions":
        assert res["results"][0]["status"] == "ready"
    else:
        assert res["imported_count"] == 1


@pytest.mark.parametrize("tool", ["preview_transactions", "add_transactions"])
async def test_stale_renamed_btc_account_sourceless_deposit_reports_rename(
    backend_db, seen, tool  # noqa: F811
):
    await call(seen.mcp, "preview_transactions", {"transactions": [USD_DEPOSIT_NO_SOURCE]})
    rename(backend_db, 2, "Coldcard")

    seen.seen.clear()
    text = await call(seen.mcp, tool, {"transactions": [BTC_DEPOSIT_NO_SOURCE]}, expect_error=True)
    assert "'Wallet' is now called 'Coldcard'. Use that name." in text
    assert paths(seen, "POST") == []


@pytest.mark.parametrize("tool, args", [
    ("preview_transactions", {"transactions": [{**BUY, "cost_basis_usd": "-0.01"}]}),
    ("add_transactions", {"transactions": [{**BUY, "cost_basis_usd": "-100"}]}),
    ("preview_transactions", {"transactions": [{**BUY, "proceeds_usd": "-0.01"}]}),
    ("add_transactions", {"transactions": [{**BUY, "fee_amount": "-0.00000001"}]}),
    ("preview_transactions", {"transactions": [{**BUY, "fmv_usd": "-0.01"}]}),
    ("add_transactions", {"transactions": [{**TO_COLD, "fee_usd": "-0.01"}]}),
    ("preview_transactions", {"transactions": [{**BUY, "amount": "0"}]}),
    ("add_transactions", {"transactions": [{**BUY, "amount": "-0.01"}]}),
    ("preview_transactions", {"transactions": [{**TO_COLD, "chosen_coins": [{"acquired_txn_id": 1, "btc": "0"}]}]}),
    ("add_transactions", {"transactions": [{**TO_COLD, "chosen_coins": [{"acquired_txn_id": 1, "btc": "-0.001"}]}]}),
    ("update_transaction", {"transaction_id": 1, "amount": "0"}),
    ("update_transaction", {"transaction_id": 1, "amount": "-0.00000001"}),
    ("update_transaction", {"transaction_id": 1, "cost_basis_usd": "-0.01"}),
    ("update_transaction", {"transaction_id": 1, "proceeds_usd": "-0.01"}),
    ("update_transaction", {"transaction_id": 1, "fee_amount": "-0.00000001"}),
    ("update_transaction", {"transaction_id": 1, "fmv_usd": "-0.01"}),
    ("update_transaction", {"transaction_id": 1, "fee_usd": "-0.01"}),
    ("update_transaction", {"transaction_id": 1, "chosen_coins": [{"acquired_txn_id": 1, "btc": "0"}]}),
    ("update_transaction", {"transaction_id": 1, "chosen_coins": [{"acquired_txn_id": 1, "btc": "-0.001"}]}),
])
async def test_negative_usd_fee_and_non_positive_amounts_refused_before_any_request(seen, tool, args):  # noqa: F811
    seen.seen.clear()
    text = await call(seen.mcp, tool, args, expect_error=True)
    assert "greater than" in text, text
    assert seen.seen == []


@pytest.mark.parametrize("bad", ["NaN", "Infinity", "-Infinity"])
@pytest.mark.parametrize("tool, args_fn", [
    ("preview_transactions", lambda bad: {"transactions": [{**BUY, "cost_basis_usd": bad}]}),
    ("add_transactions", lambda bad: {"transactions": [{**BUY, "fee_amount": bad}]}),
    ("update_transaction", lambda bad: {"transaction_id": 1, "amount": bad}),
    ("update_transaction", lambda bad: {"transaction_id": 1, "fee_usd": bad}),
])
async def test_non_finite_amounts_and_usd_values_refused_before_any_request(seen, bad, tool, args_fn):  # noqa: F811
    seen.seen.clear()
    await call(seen.mcp, tool, args_fn(bad), expect_error=True)
    assert seen.seen == []


async def test_zero_remains_allowed_for_optional_usd_and_fee_fields(seen):  # noqa: F811
    rows = [
        {**BTC_DEPOSIT_NO_SOURCE, "date": "2024-01-10T12:00:00Z", "source": "MyBTC", "cost_basis_usd": "0"},
        {**BUY, "date": "2024-01-15T12:00:00Z", "fee_amount": "0"},
        {
            "date": "2024-01-20T12:00:00Z",
            "type": "Transfer",
            "amount": "0.005",
            "from_account": "Exchange BTC",
            "to_account": "Wallet",
            "fee_amount": "0",
            "fee_currency": "BTC",
            "fee_usd": "0",
        },
        {
            "date": "2024-01-25T12:00:00Z",
            "type": "Sell",
            "amount": "0.001",
            "from_account": "Exchange BTC",
            "to_account": "Exchange USD",
            "proceeds_usd": "0",
            "fee_amount": "0",
            "fee_currency": "USD",
        },
        {
            "date": "2024-01-30T12:00:00Z",
            "type": "Withdrawal",
            "amount": "0.001",
            "from_account": "Wallet",
            "to_account": "External",
            "purpose": "Gift",
            "fmv_usd": "0",
        },
    ]
    preview = await call(seen.mcp, "preview_transactions", {"transactions": rows})
    assert [r["status"] for r in preview["results"]] == ["ready"] * len(rows)
    created = (await call(seen.mcp, "add_transactions", {"transactions": rows}))["created"]
    dep_id, buy_id, transfer_id, sell_id, gift_id = [r["id"] for r in created]

    await call(seen.mcp, "update_transaction", {"transaction_id": dep_id, "cost_basis_usd": "0"})
    await call(seen.mcp, "update_transaction", {"transaction_id": buy_id, "fee_amount": "0"})
    await call(seen.mcp, "update_transaction", {"transaction_id": transfer_id, "fee_usd": "0"})
    await call(seen.mcp, "update_transaction", {"transaction_id": sell_id, "proceeds_usd": "0"})
    await call(seen.mcp, "update_transaction", {"transaction_id": gift_id, "fmv_usd": "0"})


async def test_tool_input_schemas_advertise_non_negative_and_positive_bounds(seen):  # noqa: F811
    tools = {t.name: t for t in (await seen.mcp.list_tools()).tools}
    for name in ("preview_transactions", "add_transactions"):
        defs = tools[name].input_schema["$defs"]
        tx_props = defs["TransactionInput"]["properties"]
        coin_props = defs["ChosenCoinInput"]["properties"]
        for positive in (tx_props["amount"], coin_props["btc"]):
            assert any(b.get("exclusiveMinimum") == 0 for b in _json_schemas(positive)), json.dumps(positive)
        for field in ("cost_basis_usd", "proceeds_usd", "fee_amount", "fmv_usd", "fee_usd"):
            assert any(b.get("minimum") == 0 for b in _json_schemas(tx_props[field])), json.dumps(tx_props[field])

    upd_props = tools["update_transaction"].input_schema["properties"]
    assert any(b.get("exclusiveMinimum") == 0 for b in _json_schemas(upd_props["amount"])), json.dumps(
        upd_props["amount"]
    )
    for field in ("cost_basis_usd", "proceeds_usd", "fee_amount", "fmv_usd", "fee_usd"):
        assert any(b.get("minimum") == 0 for b in _json_schemas(upd_props[field])), json.dumps(upd_props[field])
