"""
River's Account activity file is refused, by every way a file is imported
(#1130). River offers three CSV downloads; BitcoinTX reads Bitcoin activity.
Account activity has that file's eight columns among its 21 (River's help
page "How do I download my account activity?"), so by those it passes for
one, but it says a row's kind in Transaction Type and leaves Tag blank
except on interest: read by Tag, every buy and sell is left out, and an
account whose interest and receives cover its sends saves a ledger with
neither.

All rows are synthetic.
"""

import io
import json
from pathlib import Path

import pytest

from backend.services import river_import
from backend.services.exchange_mappings import READY_MADE
from backend.tests.conftest import stub_daily_prices

REFUSAL = ("This is River's Account activity file. BitcoinTX reads the Bitcoin activity file instead: on river.com, "
           "open Documents, make a custom statement, and choose Bitcoin activity as the document type.")
REFUSED = [{"row_number": 0, "column": None, "message": REFUSAL, "severity": "error"}]

BITCOIN_ACTIVITY = Path(__file__).resolve().parents[2] / "testdata" / "exchange_files" / "river_bitcoin_activity.csv"
BITCOIN_ACTIVITY_HEADER = "Date,Sent Amount,Sent Currency,Received Amount,Received Currency,Fee Amount,Fee Currency,Tag"
HEADER = ("Date,Reference Code,Transaction Type,Sent Amount,Sent Currency,Received Amount,Received Currency,"
          "Fee Amount,Fee Currency,Total Amount,Total Currency,Method,Source,Destination,Cost Basis,"
          "Cost Basis Currency,Bitcoin Price Amount,Bitcoin Price Currency,Transaction ID,Recurring,Tag")
ROWS = [
    "2025-01-02 14:00:00,RC-1,Cash Deposit,,,500.00,USD,,,500.00,USD,ACH,Bank,River,,,,,,false,",
    "2025-01-06 15:30:00,RC-2,Buy,198.00,USD,0.00200000,BTC,2.00,USD,200.00,USD,Cash,River,River,200.00,USD,"
    "99000.00,USD,,false,",
    "2025-02-03 16:00:00,RC-3,Sell,0.00100000,BTC,104.50,USD,1.50,USD,106.00,USD,Cash,River,River,99.00,USD,"
    "106000.00,USD,,false,",
    "2025-03-31 09:00:00,RC-4,Interest Payout,,,0.00001000,BTC,,,0.00001000,BTC,,River,River,1.00,USD,"
    "100000.00,USD,,false,Interest",
    "2025-05-01 10:00:00,RC-5,Send,0.00050000,BTC,,,0.00000500,BTC,0.00050500,BTC,On-chain,River,bc1qexample,,,"
    ",,txid-5,false,",
    "2025-06-02 10:00:00,RC-6,Receive,,,0.00020000,BTC,,,0.00020000,BTC,On-chain,bc1qexample,River,,,,,txid-6,"
    "false,",
    "2025-06-10 10:00:00,RC-7,Cash Withdrawal,50.00,USD,,,,,50.00,USD,ACH,River,Bank,,,,,,false,",
]
ACCOUNT_ACTIVITY = ("\n".join([HEADER, *ROWS]) + "\n").encode()
# The columns only Account activity has
OWN_COLUMNS = [name for name in HEADER.split(",") if name not in BITCOIN_ACTIVITY_HEADER.split(",")]

# The file's columns matched by hand, as the column matcher would send them
OWN_MAPPING = {
    "name": "River by hand",
    "columns": {"date": "Date", "kind": "Transaction Type", "btc": "Received Amount", "usd": "Sent Amount",
                "fee": "Fee Amount", "fee_currency": "Fee Currency", "row_id": "Reference Code"},
    "kinds": {"Buy": "buy", "Interest Payout": "interest", "Receive": "receive"},
}
# Matched by columns the Bitcoin activity file has too
BY_TAG = {
    "name": "River by its tag",
    "columns": {"date": "Date", "kind": "Tag", "btc": "Received Amount", "usd": "Sent Amount"},
    "kinds": {"Interest": "interest"},
}


@pytest.fixture(autouse=True)
def _no_network(monkeypatch):
    stub_daily_prices(monkeypatch, lambda day: 100000.0)


@pytest.fixture
def client(auth_client):
    r = auth_client.delete("/api/transactions/delete_all?confirm=DELETE")
    assert r.status_code in (200, 204)
    yield auth_client
    for mapping in auth_client.get("/api/import/exchange/mappings").json()["mappings"]:
        if not mapping["ready_made"]:
            auth_client.delete(f"/api/import/exchange/mappings/{mapping['id']}")


def preview(client, path: str, content: bytes, **form) -> dict:
    r = client.post(path, files={"file": ("river.csv", io.BytesIO(content), "text/csv")}, data=form)
    assert r.status_code == 200, r.text
    return r.json()


def columns(client, content: bytes) -> dict:
    r = client.post("/api/import/exchange/columns", files={"file": ("river.csv", io.BytesIO(content), "text/csv")})
    assert r.status_code == 200, r.text
    return r.json()


def without_column(content: bytes, name: str) -> bytes:
    """The file with one column cut out of every row."""
    rows = [line.split(",") for line in content.decode().splitlines()]
    place = rows[0].index(name)
    return ("\n".join(",".join(cells[:place] + cells[place + 1:]) for cells in rows) + "\n").encode()


def assert_refused_unread(answer: dict) -> None:
    """The file refused by its header alone: no row proposed, counted or warned about."""
    assert answer["errors"] == REFUSED
    assert (answer["success"], answer["proposals"], answer["warnings"]) == (False, [], [])
    assert (answer["total_rows"], answer["new_count"], answer["matched_count"]) == (0, 0, 0)


def test_rivers_import_refuses_the_account_activity_file_before_any_row(client):
    assert_refused_unread(preview(client, "/api/import/river/preview", ACCOUNT_ACTIVITY))


def test_the_river_mapping_refuses_it_in_the_same_words(client):
    assert_refused_unread(preview(client, "/api/import/exchange/preview", ACCOUNT_ACTIVITY, mapping_id="river"))


def test_the_columns_route_doesnt_call_it_rivers_file_and_says_the_refusal(client):
    """The column matcher's first read of a file: called River's, the card
    would offer "Read it as River's", the misreading itself."""
    found = columns(client, ACCOUNT_ACTIVITY)
    assert found["looks_like"] is None
    assert found["refused"] == REFUSAL


def test_columns_matched_by_hand_dont_read_it_either(client):
    """Unsaved, as the matcher previews, and saved as one of the owner's
    mappings: the matcher takes one bitcoin column, so the file's sells
    (their bitcoin under Sent Amount) can't be matched right."""
    assert_refused_unread(preview(client, "/api/import/exchange/preview", ACCOUNT_ACTIVITY,
                                  mapping=json.dumps(OWN_MAPPING)))
    saved = client.post("/api/import/exchange/mappings", json=OWN_MAPPING)
    assert saved.status_code == 200, saved.text
    assert_refused_unread(preview(client, "/api/import/exchange/preview", ACCOUNT_ACTIVITY,
                                  mapping_id=saved.json()["id"]))


@pytest.mark.parametrize("mapping_id", [m for m in READY_MADE if m != "river"])
def test_no_other_ready_made_mapping_reads_it(client, mapping_id):
    assert_refused_unread(preview(client, "/api/import/exchange/preview", ACCOUNT_ACTIVITY, mapping_id=mapping_id))


@pytest.mark.parametrize("content", [
    ACCOUNT_ACTIVITY.replace(HEADER.encode(), HEADER.upper().encode()),
    ACCOUNT_ACTIVITY.replace(HEADER.encode(), HEADER.replace(",", " , ").encode()),
    b"\xef\xbb\xbf" + ACCOUNT_ACTIVITY,
    (HEADER + "\n").encode(),
], ids=["capitals", "spaces around the names", "a byte-order mark", "no rows"])
def test_it_is_known_by_its_columns_however_the_header_is_written(client, content):
    assert_refused_unread(preview(client, "/api/import/river/preview", content))


@pytest.mark.parametrize("content", [
    b"River Financial\n\n" + ACCOUNT_ACTIVITY,
    b"River Financial\n\xef\xbb\xbf" + ACCOUNT_ACTIVITY,
    b"\xef\xbb\xbf\xef\xbb\xbf" + ACCOUNT_ACTIVITY,
], ids=["lines above the header", "lines above a file with its byte-order mark", "a byte-order mark twice"])
def test_nothing_before_the_header_hides_it_from_the_matcher(client, content):
    """The matcher looks for a header under an exchange's opening lines,
    and a mark kept in the first name (\ufeffDate) could be matched by hand
    as a column of its own."""
    found = columns(client, content)
    assert (found["looks_like"], found["refused"]) == (None, REFUSAL)
    by_hand = {**OWN_MAPPING, "columns": {**OWN_MAPPING["columns"], "date": found["columns"][0]}}
    assert found["columns"][0].endswith("Date")
    assert_refused_unread(preview(client, "/api/import/exchange/preview", content, mapping=json.dumps(by_hand)))


def test_its_columns_are_the_21_of_rivers_help_page():
    assert river_import.ACCOUNT_ACTIVITY_COLUMNS == {name.lower() for name in HEADER.split(",")}
    assert len(river_import.ACCOUNT_ACTIVITY_COLUMNS) == 21


def said(answer: dict) -> list[str]:
    return [error["message"] for error in answer["errors"]]


def edited(name: str) -> tuple[bytes, bytes]:
    """The file with one column renamed, and with it cut out."""
    names = HEADER.split(",")
    names[names.index(name)] = f"Other {name}"
    return ACCOUNT_ACTIVITY.replace(HEADER.encode(), ",".join(names).encode()), without_column(ACCOUNT_ACTIVITY, name)


@pytest.mark.parametrize("name", HEADER.split(","))
def test_without_any_one_of_its_21_names_it_isnt_taken_for_that_file(client, name):
    """The line the owner chose (2026-12-04): all 21 names. Fewer are names
    another exchange's file has too, so a file with one renamed or removed
    is read as any file is, never refused in River's words."""
    for content in edited(name):
        assert REFUSAL not in said(preview(client, "/api/import/river/preview", content))
        assert columns(client, content).get("refused") is None
        by_hand = preview(client, "/api/import/exchange/preview", content, mapping=json.dumps(BY_TAG))
        assert REFUSAL not in said(by_hand)


def test_an_account_activity_file_edited_first_is_read_as_it_always_was(client):
    """What that line costs, accepted with it: without its Reference Code
    the file is River's by its eight columns again, read by Tag, its buy
    and its sale left out with a warning each, its cash rows too."""
    content = without_column(ACCOUNT_ACTIVITY, "Reference Code")
    assert columns(client, content)["looks_like"] == "river"
    answer = preview(client, "/api/import/river/preview", content)
    assert (answer["success"], answer["errors"], answer["total_rows"]) == (True, [], 7)
    assert [(p["row_number"], p["type"]) for p in answer["proposals"]] == [
        (5, "Deposit"), (6, "Transfer"), (7, "Transfer")]
    assert [w["row_number"] for w in answer["warnings"] if "Unrecognized row pattern" in w["message"]] == [2, 3, 4, 8]


OTHER_EXCHANGE = (
    "Date,Transaction Type,Transaction ID,Total Amount,Total Currency,Fee Amount,Fee Currency,Method,Source,"
    "Destination,Asset,Quantity\n"
    "2025-01-06 15:30:00,Buy,T-1,400.00,USD,2.00,USD,Card,Bank,Exchange,BTC,0.00400000\n"
    "2025-02-03 16:00:00,Buy,T-2,100.00,USD,0.50,USD,Card,Bank,Exchange,BTC,0.00100000\n").encode()
OTHER_MAPPING = {
    "name": "Another exchange",
    "columns": {"date": "Date", "kind": "Transaction Type", "btc": "Quantity", "usd": "Total Amount",
                "fee": "Fee Amount", "fee_currency": "Fee Currency", "row_id": "Transaction ID"},
    "kinds": {"Buy": "buy"},
}


def test_another_exchanges_file_with_ten_of_those_names_is_matched_and_read(client):
    """Ten of the 21 are words any exchange uses, and none of these is one
    of River's sent and received columns: the file isn't River's, and its
    columns matched by hand read both of its buys."""
    names = {name.lower() for name in OTHER_EXCHANGE.decode().splitlines()[0].split(",")}
    assert len(names & {name.lower() for name in HEADER.split(",")}) == 10
    found = columns(client, OTHER_EXCHANGE)
    assert (found["looks_like"], found.get("refused")) == (None, None)
    answer = preview(client, "/api/import/exchange/preview", OTHER_EXCHANGE, mapping=json.dumps(OTHER_MAPPING))
    assert (answer["success"], answer["errors"]) == (True, [])
    assert [(p["row_number"], p["type"], p["amount"]) for p in answer["proposals"]] == [
        (2, "Buy", "0.00400000"), (3, "Buy", "0.00100000")]


def test_a_bitcoin_activity_file_is_read_as_before(client):
    """The file BitcoinTX reads keeps its answer on every route: River's
    sample, each kind of row it has."""
    content = BITCOIN_ACTIVITY.read_bytes()
    found = columns(client, content)
    assert (found["looks_like"], found.get("refused")) == ("river", None)
    answer = preview(client, "/api/import/river/preview", content)
    assert answer == preview(client, "/api/import/exchange/preview", content, mapping_id="river")
    assert (answer["success"], answer["errors"], answer["total_rows"]) == (True, [], 14)
    assert [(p["row_number"], p["type"]) for p in answer["proposals"]] == [
        (2, "Buy"), (3, "Sell"), (4, "Buy"), (5, "Buy"), (6, "Buy"), (7, "Buy"), (8, "Buy"), (9, "Deposit"),
        (10, "Deposit"), (11, "Deposit"), (12, "Transfer"), (13, "Transfer"), (14, "Transfer")]


def widened(*extra: str) -> bytes:
    """River's Bitcoin activity sample with empty columns added at its end."""
    rows = BITCOIN_ACTIVITY.read_text().splitlines()
    assert rows[0] == BITCOIN_ACTIVITY_HEADER
    return "\n".join([",".join([rows[0], *extra]), *(row + "," * len(extra) for row in rows[1:])]).encode() + b"\n"


@pytest.mark.parametrize("extra", [*OWN_COLUMNS, "Notes", "Type"])
def test_a_bitcoin_activity_file_with_one_more_column_is_still_read(client, extra):
    """One more column doesn't make a Bitcoin activity file Account
    activity, even one Account activity has: a column a spreadsheet added,
    or River adds one day, leaves the file read as it was."""
    content = widened(extra)
    answer = preview(client, "/api/import/river/preview", content)
    plain = preview(client, "/api/import/river/preview", BITCOIN_ACTIVITY.read_bytes())
    assert answer == plain
    found = columns(client, content)
    assert (found["looks_like"], found.get("refused")) == ("river", None)


@pytest.mark.parametrize("left_out", OWN_COLUMNS)
def test_a_bitcoin_activity_file_with_twelve_of_the_thirteen_is_still_read(client, left_out):
    content = widened(*(name for name in OWN_COLUMNS if name != left_out))
    assert preview(client, "/api/import/river/preview", content) == preview(
        client, "/api/import/river/preview", BITCOIN_ACTIVITY.read_bytes())
    found = columns(client, content)
    assert (found["looks_like"], found.get("refused")) == ("river", None)


def turned_round(content: bytes) -> bytes:
    """The file with its columns in the opposite order."""
    return ("\n".join(",".join(reversed(line.split(","))) for line in content.decode().splitlines()) + "\n").encode()


@pytest.mark.parametrize("order", ["River's", "the Bitcoin activity file's first", "back to front"])
def test_all_21_names_are_that_file_in_any_order_and_among_others(client, order):
    """Where the line is: every one of the 21 names in the header, wherever
    each stands and whatever else is beside them."""
    content = {
        "River's": ACCOUNT_ACTIVITY.replace(HEADER.encode(), (HEADER + ",Notes").encode()),
        "the Bitcoin activity file's first": widened(*OWN_COLUMNS, "Notes"),
        "back to front": turned_round(ACCOUNT_ACTIVITY),
    }[order]
    assert_refused_unread(preview(client, "/api/import/river/preview", content))
    assert columns(client, content)["refused"] == REFUSAL
    assert_refused_unread(preview(client, "/api/import/exchange/preview", content, mapping=json.dumps(BY_TAG)))
