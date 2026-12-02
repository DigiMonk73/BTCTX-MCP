"""
A date at the edge of the calendar, where the connector reads a date itself
(#1056): update_transaction's date and acquired_at, and get_btc_price's
date. A time in year 1 or 9999 can leave the years a date holds once it is
in UTC. Turning it raised an OverflowError, and the AI was shown "Error
executing tool update_transaction" with no reason. It is now refused in
the words BitcoinTX refuses the same text in when add_transactions sends
it in a row.

list_transactions' start_date and end_date raised it too. A filter isn't
a transaction's date, so a bound that leaves the calendar is read as the
calendar's edge: "to 9999-12-31" lists everything in every tax timezone,
where it listed everything in UTC and Tokyo and failed in Chicago.

And the ISO 8601 forms the connector reads, which Python 3.11, 3.12 and
3.13 read alike (CI runs these tests on 3.11 and 3.13). Left out, since a
newer Python differs on them (seen on 3.15): a time written 24:00, read
there as the next day's midnight, and a fraction after the minutes
(01:30.5), not read there.
"""

import pytest

from backend.services import tax_time
from btctx_mcp import server
from test_server import BUY, anyio_backend, backend_db, mcp_client, tax_timezone  # noqa: F401  (fixtures)
from test_unclear_dates_1034 import OWN_COINS, added, call

pytestmark = pytest.mark.anyio

OUT_OF_RANGE = "The date is out of range: BitcoinTX takes dates from 3 January 2009 to the present."
# (the tax timezone, a date that leaves the calendar once it is in UTC)
PAST_THE_EDGE = [
    ("America/Chicago", "9999-12-31T23:59:59"),   # west of UTC: year 10000 there
    ("Asia/Tokyo", "0001-01-01T00:00:00"),        # east of UTC: the year before year 1
    ("UTC", "9999-12-31T23:59:59-05:00"),         # its own offset takes it out, whatever the tax timezone
    ("UTC", "0001-01-01T00:00:00+09:00"),
]


def test_the_connectors_words_are_bitcointxs():
    assert server.OUT_OF_RANGE.format(what="The date") == tax_time.DATE_OUT_OF_RANGE == OUT_OF_RANGE
    assert server.OUT_OF_RANGE.format(what="x") == tax_time.date_out_of_range("x")


@pytest.mark.parametrize("zone, given", PAST_THE_EDGE)
async def test_update_transaction_refuses_the_date_in_add_transactions_words(mcp_client, backend_db, zone, given):  # noqa: F811
    tax_timezone(backend_db, zone)
    preview, failed = await call(mcp_client, "preview_transactions", {"transactions": [dict(BUY, date=given)]})
    assert not failed, preview
    assert preview["results"][0]["errors"] == [OUT_OF_RANGE]
    tx_id = await added(mcp_client, BUY)
    answer, failed = await call(mcp_client, "update_transaction", {"transaction_id": tx_id, "date": given})
    assert failed and answer.endswith(OUT_OF_RANGE), answer
    after, _ = await call(mcp_client, "list_transactions")
    assert [tx["date"] for tx in after["transactions"]] == ["2024-01-15T14:00:00Z"]


@pytest.mark.parametrize("zone, given", PAST_THE_EDGE)
async def test_update_transaction_refuses_such_an_acquired_at(mcp_client, backend_db, zone, given):  # noqa: F811
    tax_timezone(backend_db, zone)
    tx_id = await added(mcp_client, OWN_COINS)
    answer, failed = await call(mcp_client, "update_transaction", {"transaction_id": tx_id, "acquired_at": given})
    assert failed, answer
    assert answer.endswith("acquired_at is out of range: BitcoinTX takes dates from 3 January 2009 to the present.")


@pytest.mark.parametrize("zone, given", PAST_THE_EDGE)
async def test_get_btc_price_refuses_the_date(mcp_client, backend_db, zone, given):  # noqa: F811
    tax_timezone(backend_db, zone)
    answer, failed = await call(mcp_client, "get_btc_price", {"date": given})
    assert failed and answer.endswith(OUT_OF_RANGE), answer


@pytest.mark.parametrize("zone, given", [
    ("Pacific/Tongatapu", "0001-01-01"),  # its midday is the day before, in UTC (twelve hours and more ahead then)
    ("Etc/GMT+12", "9999-12-31"),         # its midday is the next day's midnight in UTC
])
async def test_a_date_alone_whose_midday_leaves_the_calendar_is_refused_too(mcp_client, backend_db, zone, given):  # noqa: F811
    tax_timezone(backend_db, zone)
    tx_id = await added(mcp_client, BUY)
    answer, failed = await call(mcp_client, "update_transaction", {"transaction_id": tx_id, "date": given})
    assert failed and answer.endswith(OUT_OF_RANGE), answer


async def test_a_date_inside_the_calendar_still_gets_bitcointxs_own_answer(mcp_client, backend_db):  # noqa: F811
    """What stays: the connector refuses only what it can't turn into UTC."""
    tax_timezone(backend_db, "America/Chicago")
    tx_id = await added(mcp_client, BUY)
    answer, failed = await call(mcp_client, "update_transaction",
                                {"transaction_id": tx_id, "date": "9999-12-31T10:00:00"})
    assert failed and answer.endswith("The date is in the future."), answer


# list_transactions' filter dates

ZONES = ["UTC", "Asia/Tokyo", "America/Chicago"]  # the tax timezone: UTC, east of it, west of it
BOTH = ["2024-02-01T14:00:00Z", "2024-01-15T14:00:00Z"]  # OWN_COINS' date and BUY's, newest first


async def listed(mcp_client, **dates) -> list[str]:  # noqa: F811
    answer, failed = await call(mcp_client, "list_transactions", dates)
    assert not failed, answer
    return [tx["date"] for tx in answer["transactions"]]


@pytest.mark.parametrize("zone", ZONES)
@pytest.mark.parametrize("dates", [
    {"start_date": "0001-01-01"},                             # its start is before year 1 in UTC, east of UTC
    {"end_date": "9999-12-31"},                               # its end is year 10000 in UTC, west of UTC
    {"start_date": "0001-01-01", "end_date": "9999-12-31"},
    {"start_date": "0001-01-01T00:00:00+09:00"},              # by its own offset, whatever the tax timezone
    {"end_date": "9999-12-31T23:59:59-05:00"},
], ids=["start", "end", "both", "start-with-offset", "end-with-offset"])
async def test_a_filter_from_the_first_day_or_to_the_last_lists_everything_in_every_zone(mcp_client, backend_db, zone, dates):  # noqa: F811
    """On the old code: an error with no reason for the start east of UTC,
    the end west of it and the two with offsets; everything elsewhere."""
    tax_timezone(backend_db, zone)
    await added(mcp_client, BUY)
    await added(mcp_client, OWN_COINS)
    assert await listed(mcp_client, **dates) == BOTH


@pytest.mark.parametrize("zone", ZONES)
@pytest.mark.parametrize("dates", [
    {"start_date": "9999-12-31T23:59:59-05:00"},   # from past the calendar's end
    {"end_date": "0001-01-01T00:00:00+09:00"},     # to before its beginning
], ids=["from-past-the-end", "to-before-the-beginning"])
async def test_a_filter_from_past_the_end_or_to_before_the_beginning_lists_nothing(mcp_client, backend_db, zone, dates):  # noqa: F811
    tax_timezone(backend_db, zone)
    await added(mcp_client, BUY)
    assert await listed(mcp_client, **dates) == []


async def test_a_filter_inside_the_calendar_filters_as_before(mcp_client, backend_db):  # noqa: F811
    tax_timezone(backend_db, "America/Chicago")
    await added(mcp_client, BUY)
    await added(mcp_client, OWN_COINS)
    assert await listed(mcp_client, start_date="2024-02-01") == BOTH[:1]
    assert await listed(mcp_client, end_date="2024-01-31") == BOTH[1:]
    assert await listed(mcp_client, start_date="2024-01-15", end_date="2024-01-15") == BOTH[1:]


@pytest.mark.parametrize("field", ["start_date", "end_date"])
async def test_a_filter_that_isnt_a_date_is_still_refused(mcp_client, backend_db, field):  # noqa: F811
    tax_timezone(backend_db, "America/Chicago")
    answer, failed = await call(mcp_client, "list_transactions", {field: "10000-01-01"})
    assert failed and answer.endswith("Invalid date '10000-01-01'. Use YYYY-MM-DD."), answer


# The forms of ISO 8601 the connector reads, on every Python it runs on (the docstring's two apart)

@pytest.mark.parametrize("text, read, date_alone", [
    ("2024-11-03T01:30", "2024-11-03T01:30:00", False),
    ("20241103T0130", "2024-11-03T01:30:00", False),            # the basic form
    ("20241103T013000", "2024-11-03T01:30:00", False),
    ("2024-W44-7T01:30", "2024-11-03T01:30:00", False),         # a week date
    ("2024-11-03 01:30", "2024-11-03T01:30:00", False),
    ("2024-11-03T01", "2024-11-03T01:00:00", False),
    ("2024-11-03T01:30:00,5", "2024-11-03T01:30:00.500000", False),
    ("2024-11-03T01:30:00+0530", "2024-11-03T01:30:00+05:30", False),
    ("2024-11-03T01:30:00Z", "2024-11-03T01:30:00+00:00", False),
    ("2024-11-03", "2024-11-03T00:00:00", True),
    ("20241103", "2024-11-03T00:00:00", True),
    ("2024-W44-7", "2024-11-03T00:00:00", True),
])
def test_the_iso_forms_the_connector_reads(text, read, date_alone):
    parsed, alone = server._parse_date_text(text)
    assert (parsed.isoformat(), alone) == (read, date_alone)


@pytest.mark.parametrize("text", ["2024-308", "2024-11", "2024-11-03T25:00", "not a date"])
def test_what_it_doesnt_read_is_no_date(text):
    assert server._parse_date_text(text) is None
