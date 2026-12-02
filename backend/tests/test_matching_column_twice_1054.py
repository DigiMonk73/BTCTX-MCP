"""
The column-matching screen and a file whose header names a column twice
(#1054). The import refuses such a file once that column is matched
(#1033), but the matching screen comes first, and it said nothing: it kept
each column's words by the column's name, so the later column's words
stood under both. It now says which columns the header names more than
once, in the import's own sentence, and a name's words are those of the
first column so named, the one a mapping's name finds.

All rows are synthetic.
"""

import io
import json

import pytest

from backend.tests.conftest import stub_daily_prices
from backend.tests.test_exchange_header_twice_1033 import twice
from backend.tests.test_exchange_import_567_own import MAPPING, client, upload  # noqa: F401

# The kind of row twice: B says what happened, I is another system's word for it
TWICE = (
    "When,Type,Coins,Dollars,Charge,Charge In,Ref,State,Type\n"
    "2025-04-01 09:00,Bought,0.01000000,\"1,010.00\",10.00,USD,r-1,done,trade\n"
    "2025-04-02 09:00,Sold,0.00500000,495.00,5.00,USD,r-2,done,trade\n"
    "2025-04-03 09:00,Withdrew,0.00200000,,0.00001000,BTC,r-3,done,transfer\n"
).encode()


@pytest.fixture(autouse=True)
def _no_network(monkeypatch):
    stub_daily_prices(monkeypatch, lambda day: 100000.0)


def columns(client, content: bytes) -> dict:  # noqa: F811
    r = client.post("/api/import/exchange/columns", files=upload(content))
    assert r.status_code == 200, r.text
    return r.json()


def test_the_matching_screen_is_told_which_column_the_header_names_twice(client):  # noqa: F811
    found = columns(client, TWICE)
    assert found["twice"] == [twice("Type", "B and I")]
    assert found["columns"] == ["When", "Type", "Coins", "Dollars", "Charge", "Charge In", "Ref", "State", "Type"]


def test_a_names_words_are_the_first_such_columns(client):  # noqa: F811
    """The later column's words stood under the name; the rows shown were each column's own, as they still are."""
    found = columns(client, TWICE)
    assert found["values"]["Type"] == ["Bought", "Sold", "Withdrew"]
    assert found["samples"][0] == ["2025-04-01 09:00", "Bought", "0.01000000", "1,010.00", "10.00", "USD", "r-1",
                                   "done", "trade"]


def test_each_such_column_is_said_once_in_the_headers_order_whatever_its_case(client):  # noqa: F811
    content = ("When,Dollars,Type,Coins, DOLLARS ,When,Dollars\n"
               "2025-04-01 09:00,100.00,Bought,0.001,200.00,2025-04-02 09:00,300.00\n").encode()
    found = columns(client, content)
    assert found["twice"] == [twice("When", "A and F"), twice("Dollars", "B, E and G")]
    # The words too: one name, as the header first writes it, with its first column's (the review's finding)
    assert found["values"] == {"When": ["2025-04-01 09:00"], "Dollars": ["100.00"], "Type": ["Bought"],
                               "Coins": ["0.001"]}


def test_a_file_that_names_each_column_once_says_nothing(client):  # noqa: F811
    assert columns(client, upload()["file"][1].getvalue())["twice"] == []


def test_matched_the_file_is_refused_and_nothing_is_read_from_either_column(client):  # noqa: F811
    """What stays (#1033): display only. The wrong column's words never reach a transaction."""
    r = client.post("/api/import/exchange/preview", data={"mapping": json.dumps(MAPPING)},
                    files={"file": ("example.csv", io.BytesIO(TWICE), "text/csv")})
    assert r.status_code == 200, r.text
    answer = r.json()
    assert [e["message"] for e in answer["errors"]] == [twice("Type", "B and I")]
    assert answer["proposals"] == []
