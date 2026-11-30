"""
The connector refuses the two kinds of date BitcoinTX refuses in a row
add_transactions sends (#1034), where it reads a date itself:
update_transaction's date and acquired_at, and get_btc_price's date. Each
was read without a note: a time in the hour the tax timezone's clocks
change as the first of its two readings, and a date with slashes that
reads two ways (05/03/2024) month first. The same text is refused in the
same words by every tool, and the guide tells the AI what to do then.
"""

import json

import pytest

from backend.services import csv_import, entry_import
from btctx_mcp import server
from btctx_mcp.guide import LEDGER_GUIDE
from test_server import BUY, anyio_backend, backend_db, mcp_client, tax_timezone  # noqa: F401  (fixtures)

pytestmark = pytest.mark.anyio

OWN_COINS = {
    "date": "2024-02-01T14:00:00Z", "type": "Deposit", "amount": "0.01", "from_account": "External",
    "to_account": "Wallet", "source": "MyBTC", "cost_basis_usd": "300.00",
}
SKIPPED = ("Date '2024-03-10T02:30:00' is when the clocks change in America/Chicago, so its time is unclear: write it "
           "with its offset (2024-03-10T02:30:00-06:00 or 2024-03-10T02:30:00-05:00).")
TWO_WAYS = ("Date '05/03/2024' reads two ways, May 3, 2024 or March 5, 2024: send it year first (2024-05-03 or "
            "2024-03-05). If the source doesn't say which it is, ask the user.")


async def call(client, name, args=None) -> tuple[dict | str, bool]:
    """(the tool's answer, or its error's text; whether it failed)."""
    result = await client.call_tool(name, args or {})
    text = "".join(getattr(c, "text", "") for c in result.content)
    return (text if result.is_error else json.loads(text)), bool(result.is_error)


async def added(mcp_client, row) -> int:  # noqa: F811
    answer, failed = await call(mcp_client, "add_transactions", {"transactions": [row]})
    assert not failed, answer
    return answer["created"][0]["id"]


def test_the_connectors_words_are_bitcointxs():
    assert server.CLOCK_CHANGE == csv_import.CLOCK_CHANGE
    assert server.TWO_WAYS == entry_import.TWO_WAYS


@pytest.mark.parametrize("given", [
    "2024-03-10T02:30:00", "2024-11-03 01:30:00", "2024-11-03T01:30", "05/03/2024", "05/03/2024 10:15:00",
    "11/03/2024 01:30:00", "03/14/2021 02:30:00",
])
async def test_update_transaction_refuses_a_date_in_add_transactions_words(mcp_client, backend_db, given):  # noqa: F811
    """It read them as the first reading and month first, as add_transactions did."""
    tax_timezone(backend_db, "America/Chicago")
    preview, failed = await call(mcp_client, "preview_transactions", {"transactions": [dict(BUY, date=given)]})
    assert not failed, preview
    [refusal] = preview["results"][0]["errors"]
    tx_id = await added(mcp_client, BUY)
    answer, failed = await call(mcp_client, "update_transaction", {"transaction_id": tx_id, "date": given})
    assert failed and refusal in answer, answer
    listed, _ = await call(mcp_client, "list_transactions")
    assert [tx["date"] for tx in listed["transactions"]] == ["2024-01-15T14:00:00Z"]  # nothing moved


async def test_the_refusals_in_full(mcp_client, backend_db):  # noqa: F811
    tax_timezone(backend_db, "America/Chicago")
    tx_id = await added(mcp_client, BUY)
    for given, said in (("2024-03-10T02:30:00", SKIPPED), ("05/03/2024", TWO_WAYS)):
        answer, failed = await call(mcp_client, "update_transaction", {"transaction_id": tx_id, "date": given})
        assert failed and said in answer, answer
        answer, failed = await call(mcp_client, "get_btc_price", {"date": given})
        assert failed and said in answer, answer


@pytest.mark.parametrize("given, stored", [
    ("2024-11-03T01:30:00-05:00", "2024-11-03T06:30:00Z"),  # it says which
    ("2024-11-03T01:30:00-06:00", "2024-11-03T07:30:00Z"),
    ("2024-11-03T02:30:00", "2024-11-03T08:30:00Z"),  # after the change
    ("2024-11-03", "2024-11-03T18:00:00Z"),  # a date alone: midday there
    ("05/13/2024", "2024-05-13T17:00:00Z"),  # one reading
    ("05/05/2024", "2024-05-05T17:00:00Z"),  # the same both ways
])
async def test_every_other_date_reads_as_it_did(mcp_client, backend_db, given, stored):  # noqa: F811
    tax_timezone(backend_db, "America/Chicago")
    tx_id = await added(mcp_client, BUY)
    answer, failed = await call(mcp_client, "update_transaction", {"transaction_id": tx_id, "date": given})
    assert not failed and answer["date"] == stored, answer


async def test_a_date_acquired_is_refused_when_it_reads_two_ways_or_its_readings_are_two_days(mcp_client, backend_db):  # noqa: F811
    tax_timezone(backend_db, "America/Havana")
    tx_id = await added(mcp_client, OWN_COINS)
    for given, said in (
        ("05/03/2021", "acquired_at '05/03/2021' reads two ways, May 3, 2021 or March 5, 2021: send it year first "
                       "(2021-05-03 or 2021-03-05). If the source doesn't say which it is, ask the user."),
        # Havana's clocks change at midnight: 00:30 is 01:30 that day or 23:30 the day before
        ("2021-03-14 00:30:00", "Date '2021-03-14 00:30:00' is when the clocks change in America/Havana, so its time "
                                "is unclear: write it with its offset (2021-03-14T00:30:00-05:00 or "
                                "2021-03-14T00:30:00-04:00)."),
    ):
        answer, failed = await call(mcp_client, "update_transaction", {"transaction_id": tx_id, "acquired_at": given})
        assert failed and said in answer, answer
    answer, failed = await call(mcp_client, "update_transaction", {"transaction_id": tx_id, "acquired_at": "2021-03-14"})
    assert not failed and answer["acquired_at"] == "2021-03-14", answer
    # In Chicago both readings of 02:30 are the same day: its date, as before
    tax_timezone(backend_db, "America/Chicago")
    answer, failed = await call(
        mcp_client, "update_transaction", {"transaction_id": tx_id, "acquired_at": "2021-03-14T02:30:00"})
    assert not failed and answer["acquired_at"] == "2021-03-14", answer


async def test_a_list_filter_is_no_transactions_date(mcp_client, backend_db):  # noqa: F811
    """Filtering a list by day moves nothing: its dates are read as before."""
    tax_timezone(backend_db, "America/Chicago")
    await added(mcp_client, BUY)
    listed, failed = await call(mcp_client, "list_transactions", {"start_date": "01/02/2024", "end_date": "2024-12-31"})
    assert not failed and listed["total_matching"] == 1, listed


def test_the_guide_says_what_to_do_with_each():
    said = " ".join(LEDGER_GUIDE.split())
    assert ("A time without a timezone in the hour the tax timezone's clocks change (02:30 on the day daylight saving "
            "time starts, 01:30 on the day it ends) is refused with its two readings: ask the user which, then send "
            "it with that offset.") in said
    assert ("Write dates year first: one with slashes that reads two ways (05/03/2024) is refused. If the source "
            "doesn't say whether the day or the month comes first, ask the user.") in said
