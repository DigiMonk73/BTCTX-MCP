"""
#1155: the AI connector's schema and guide say `source` is required on BTC
deposits, but neither was enforced — BitcoinTX accepts a blank source as N/A
once `cost_basis_usd` is given. The connector now refuses a BTC deposit
without `source` in both `preview_transactions` and `add_transactions` before
calling BitcoinTX's preview or execute endpoint, allows `"N/A"` when chosen
on purpose (explaining what N/A does in the refusal, schema, and guide), and
leaves USD deposits, every other transaction type, and BitcoinTX itself
unchanged.
"""

from decimal import Decimal
import json

import pytest
from mcp import Client
from sqlalchemy.orm import sessionmaker

from backend.models.account import Account
from backend.models.transaction import Transaction
from backend.services import account as account_service
from backend.services.transaction import DEPOSIT_SOURCES
from btctx_mcp import server
from btctx_mcp.guide import LEDGER_GUIDE
from test_account_names_350 import Recording, add, connect, paths, rename, seen  # noqa: F401
from test_server import BUY, backend_db, call  # noqa: F401

pytestmark = pytest.mark.anyio

BTC_DEPOSIT_NO_SOURCE = {
    "date": "2024-03-01T12:00:00Z",
    "type": "Deposit",
    "amount": "0.05",
    "from_account": "External",
    "to_account": "Wallet",
    "cost_basis_usd": "3000.00",
}
USD_DEPOSIT_NO_SOURCE = {
    "date": "2024-03-01T10:00:00Z",
    "type": "Deposit",
    "amount": "2000.00",
    "from_account": "External",
    "to_account": "Bank",
}
EXPECTED_REFUSAL_PARTS = (
    "A BTC deposit needs a source",
    "MyBTC, Gift, Inherited, Income, Interest, Reward, Rebate or N/A",
    "counts no income",
    "cost_basis_usd",
    "holding period",
    "acquired_at",
)


@pytest.fixture
def anyio_backend():
    return "asyncio"


@pytest.mark.parametrize("tool", ["preview_transactions", "add_transactions"])
@pytest.mark.parametrize("to_account", ["Wallet", "Exchange BTC"])
async def test_btc_deposit_without_source_is_refused_before_any_call(seen, tool, to_account):  # noqa: F811
    row = {**BTC_DEPOSIT_NO_SOURCE, "to_account": to_account}
    text = await call(seen.mcp, tool, {"transactions": [row]}, expect_error=True)
    for part in EXPECTED_REFUSAL_PARTS:
        assert part in text, f"missing {part!r} in {text!r}"
    # Preview/execute is never called on BitcoinTX
    assert paths(seen, "POST") == []

    # A second refusal refreshes accounts (for same-name currency changes, #1200)
    # and still makes zero preview/execute POST calls
    seen.seen.clear()
    again = await call(seen.mcp, tool, {"transactions": [row]}, expect_error=True)
    for part in EXPECTED_REFUSAL_PARTS:
        assert part in again, f"missing {part!r} in {again!r}"
    assert paths(seen) == ["/api/accounts/"]
    assert paths(seen, "POST") == []
    assert (await call(seen.mcp, "list_transactions"))["total_matching"] == 0


@pytest.mark.parametrize("tool", ["preview_transactions", "add_transactions"])
async def test_renamed_and_custom_btc_accounts_require_source_while_custom_usd_does_not(
    backend_db, seen, tool  # noqa: F811
):
    rename(backend_db, 2, "Coldcard")
    add(backend_db, "exchange", "River")

    for btc_account in ("Coldcard", "River BTC"):
        seen.seen.clear()
        text = await call(
            seen.mcp,
            tool,
            {"transactions": [{**BTC_DEPOSIT_NO_SOURCE, "to_account": btc_account}]},
            expect_error=True,
        )
        assert "A BTC deposit needs a source" in text
        assert paths(seen, "POST") == []

    # Custom USD account deposit without source still succeeds
    seen.seen.clear()
    res = await call(seen.mcp, tool, {"transactions": [{**USD_DEPOSIT_NO_SOURCE, "to_account": "River USD"}]})
    if tool == "preview_transactions":
        assert res["results"][0]["status"] == "ready"
    else:
        assert res["imported_count"] == 1


@pytest.mark.parametrize("status", [403, 404])
@pytest.mark.parametrize("tool", ["preview_transactions", "add_transactions"])
async def test_1x_server_btc_deposit_without_source_is_refused_and_usd_allowed(backend_db, status, tool):  # noqa: F811
    transport = Recording(answers={"/api/accounts/": (status, "Not Found")})
    btctx = await connect(backend_db, transport)
    try:
        async with Client(server.mcp) as client:
            text = await call(client, tool, {"transactions": [BTC_DEPOSIT_NO_SOURCE]}, expect_error=True)
            assert "A BTC deposit needs a source" in text
            assert paths(transport, "POST") == []

            res = await call(client, tool, {"transactions": [USD_DEPOSIT_NO_SOURCE]})
            if tool == "preview_transactions":
                assert res["results"][0]["status"] == "ready"
            else:
                assert res["imported_count"] == 1
    finally:
        server.set_client(None)
        await btctx.aclose()


@pytest.mark.parametrize("tool", ["preview_transactions", "add_transactions"])
async def test_multi_row_batch_refuses_missing_btc_deposit_source_without_saving_earlier_rows(
    seen, tool  # noqa: F811
):
    text = await call(seen.mcp, tool, {"transactions": [BUY, BTC_DEPOSIT_NO_SOURCE]}, expect_error=True)
    assert "Row 2:" in text
    assert "A BTC deposit needs a source" in text
    assert paths(seen, "POST") == []
    assert (await call(seen.mcp, "list_transactions"))["total_matching"] == 0


@pytest.mark.parametrize("tool", ["preview_transactions", "add_transactions"])
async def test_stale_account_cache_refresh_mid_batch_still_refuses_sourceless_btc_deposit(
    backend_db, seen, tool  # noqa: F811
):
    """If a wallet is deleted and recreated with the same name and a later row
    in the same batch refreshes the account cache, row 1 is still checked
    against the refreshed account list rather than its stale id."""
    [old_jade] = add(backend_db, "wallet", "Jade")
    # Warm the connector's account cache with Jade's old id
    await call(seen.mcp, "preview_transactions", {"transactions": [USD_DEPOSIT_NO_SOURCE]})
    with sessionmaker(bind=backend_db)() as db:
        account_service.delete_account(db, old_jade)
    add(backend_db, "wallet", "Jade")
    add(backend_db, "wallet", "Coldcard")

    seen.seen.clear()
    rows = [
        {**BTC_DEPOSIT_NO_SOURCE, "to_account": "Jade"},
        {**BTC_DEPOSIT_NO_SOURCE, "date": "2024-03-02T12:00:00Z", "to_account": "Coldcard", "source": "MyBTC"},
    ]
    text = await call(seen.mcp, tool, {"transactions": rows}, expect_error=True)
    assert "Row 1:" in text
    assert "A BTC deposit needs a source" in text
    assert paths(seen, "POST") == []
    assert (await call(seen.mcp, "list_transactions"))["total_matching"] == 0


@pytest.mark.parametrize("tool", ["preview_transactions", "add_transactions"])
async def test_hidden_btc_account_deposit_without_source_is_refused(backend_db, seen, tool):  # noqa: F811
    [hidden_id] = add(backend_db, "wallet", "Old Wallet")
    with sessionmaker(bind=backend_db)() as db:
        db.get(Account, hidden_id).hidden = True
        db.commit()

    seen.seen.clear()
    text = await call(
        seen.mcp,
        tool,
        {"transactions": [{**BTC_DEPOSIT_NO_SOURCE, "to_account": "Old Wallet"}]},
        expect_error=True,
    )
    assert "A BTC deposit needs a source" in text
    assert paths(seen, "POST") == []


async def test_btc_deposit_with_na_source_is_accepted_and_saved_as_today(backend_db, seen):  # noqa: F811
    na_row = {**BTC_DEPOSIT_NO_SOURCE, "source": "N/A"}

    preview = await call(seen.mcp, "preview_transactions", {"transactions": [na_row]})
    row_result = preview["results"][0]
    assert row_result["status"] == "ready"
    assert Decimal(row_result["simulated"]["cost_basis_usd"]) == Decimal("3000.00")
    assert row_result["simulated"].get("from_price") is None

    added = await call(seen.mcp, "add_transactions", {"transactions": [na_row]})
    assert added["imported_count"] == 1
    tx_id = added["created"][0]["id"]
    with sessionmaker(bind=backend_db)() as db:
        saved = db.get(Transaction, tx_id)
        assert saved is not None
        assert saved.type == "Deposit"
        assert saved.source == "N/A"
        assert saved.cost_basis_usd == Decimal("3000.00")
        assert saved.acquired_at is None

    # BitcoinTX's own N/A rules stay unchanged: missing cost_basis_usd is refused
    no_basis = {k: v for k, v in na_row.items() if k != "cost_basis_usd"}
    basis_preview = await call(seen.mcp, "preview_transactions", {"transactions": [no_basis]})
    assert basis_preview["results"][0]["status"] == "invalid"
    assert "cost basis" in " ".join(basis_preview["results"][0]["errors"]).lower()

    # BitcoinTX's own N/A rules stay unchanged: acquired_at isn't allowed on N/A
    with_acq = {**na_row, "acquired_at": "2021-03-14"}
    acq_preview = await call(seen.mcp, "preview_transactions", {"transactions": [with_acq]})
    assert acq_preview["results"][0]["status"] == "invalid"
    assert "originally acquired" in " ".join(acq_preview["results"][0]["errors"]).lower()

    # Re-previewing the same N/A deposit detects it as a duplicate
    dup_preview = await call(seen.mcp, "preview_transactions", {"transactions": [na_row]})
    assert dup_preview["results"][0]["status"] == "duplicate"
    assert dup_preview["results"][0]["matched_transaction_id"] == tx_id

    # A pre-existing BTC deposit stored with blank source (None) still matches source="N/A" as duplicate
    with sessionmaker(bind=backend_db)() as db:
        db.get(Transaction, tx_id).source = None
        db.commit()
    blank_dup = await call(seen.mcp, "preview_transactions", {"transactions": [na_row]})
    assert blank_dup["results"][0]["status"] == "duplicate"
    assert blank_dup["results"][0]["matched_transaction_id"] == tx_id

    # update_transaction also accepts source="N/A"
    mybtc = {**BTC_DEPOSIT_NO_SOURCE, "date": "2024-03-02T12:00:00Z", "source": "MyBTC"}
    mybtc_id = (await call(seen.mcp, "add_transactions", {"transactions": [mybtc]}))["created"][0]["id"]
    await call(seen.mcp, "update_transaction", {"transaction_id": mybtc_id, "source": "N/A"})
    with sessionmaker(bind=backend_db)() as db:
        assert db.get(Transaction, mybtc_id).source == "N/A"


async def test_usd_deposits_and_other_types_are_unaffected(seen):  # noqa: F811
    usd_rows = [
        USD_DEPOSIT_NO_SOURCE,
        {**USD_DEPOSIT_NO_SOURCE, "date": "2024-03-01T11:00:00Z", "to_account": "Exchange USD"},
    ]
    for row in usd_rows:
        p = await call(seen.mcp, "preview_transactions", {"transactions": [row]})
        assert p["results"][0]["status"] == "ready"
    added_usd = await call(seen.mcp, "add_transactions", {"transactions": usd_rows})
    assert added_usd["imported_count"] == 2

    other_rows = [
        BUY,
        {
            "date": "2024-03-02T12:00:00Z",
            "type": "Transfer",
            "amount": "0.005",
            "from_account": "Exchange BTC",
            "to_account": "Wallet",
            "fee_amount": "0.00001",
            "fee_currency": "BTC",
            "fee_usd": "0.50",
        },
        {
            "date": "2024-03-03T12:00:00Z",
            "type": "Sell",
            "amount": "0.002",
            "from_account": "Exchange BTC",
            "to_account": "Exchange USD",
            "proceeds_usd": "120.00",
            "fee_amount": "1.00",
            "fee_currency": "USD",
        },
        {
            "date": "2024-03-04T12:00:00Z",
            "type": "Withdrawal",
            "amount": "0.001",
            "from_account": "Wallet",
            "to_account": "External",
            "purpose": "Spent",
            "proceeds_usd": "60.00",
        },
    ]
    preview = await call(seen.mcp, "preview_transactions", {"transactions": other_rows})
    assert [r["status"] for r in preview["results"]] == ["ready"] * len(other_rows)
    added = await call(seen.mcp, "add_transactions", {"transactions": other_rows})
    assert added["imported_count"] == len(other_rows)


async def test_schema_and_guide_allow_na_and_explain_what_it_does(seen):  # noqa: F811
    assert server.DepositSource.__args__ == DEPOSIT_SOURCES

    tools = {t.name: t for t in (await seen.mcp.list_tools()).tools}
    for name in ("preview_transactions", "add_transactions"):
        source_schema = tools[name].input_schema["$defs"]["TransactionInput"]["properties"]["source"]
        schema_text = json.dumps(source_schema)
        assert '"N/A"' in schema_text
        desc = source_schema["description"]
        assert "Required for BTC deposits" in desc
        assert "N/A" in desc
        assert "no income" in desc
        assert "cost_basis_usd" in desc
        assert "holding period" in desc
        assert "acquired_at" in desc
    assert '"N/A"' in json.dumps(tools["update_transaction"].input_schema["properties"]["source"])

    flat_guide = " ".join(LEDGER_GUIDE.split())
    assert "N/A = none of the above, chosen only on purpose" in flat_guide
    assert "refuses a BTC deposit without a source" in flat_guide
    assert "Counts no income, interest, reward or rebate" in flat_guide
    assert "cost_basis_usd is REQUIRED as given" in flat_guide
    assert "holding period starts on the deposit's date (acquired_at isn't allowed)" in flat_guide
