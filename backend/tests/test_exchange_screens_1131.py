"""
The exchange import offers only what has been checked (#1131): River's
ready-made mapping, the owner's own, and any other exchange's file once its
columns are matched. A ready-made mapping no real export has been checked
against keeps its code and reads a file asked for by its id, but isn't
listed, isn't named as the mapping a file looks like, and doesn't keep its
name from the owner's mappings; brought back, it and a mapping of the
owner's with its name stand side by side, neither read in place of the
other. The columns route also says how a file writes its numbers and its
dates, over every row, so the screen asks only what the file leaves unclear.

All rows are synthetic.
"""

import io
from dataclasses import replace
from datetime import datetime
from pathlib import Path

import pytest

from backend.services import exchange_mappings
from backend.services.exchange_cells import RowError, date_order, number_format, read_moment
from backend.tests.conftest import stub_daily_prices

FILES = Path(__file__).resolve().parents[2] / "testdata" / "exchange_files"
# One sample file for each ready-made mapping not on offer
HIDDEN = {
    "coinbase": "coinbase_2026.csv", "kraken": "kraken_ledgers.csv", "strike": "strike_statement.csv",
    "swan": "swan_deposits_and_purchases.csv", "swan-withdrawals": "swan_withdrawals.csv",
    "cash-app": "cash_app_bitcoin.csv",
}
OWN = {
    "name": "Coinbase",
    "columns": {"date": "When", "kind": "Type", "btc": "Coins", "usd": "Dollars"},
    "kinds": {"Bought": "buy"},
}
OWN_FILE = b"When,Type,Coins,Dollars\n2025-04-01 09:00,Bought,0.01000000,1000.00\n"


@pytest.fixture(autouse=True)
def _no_network(monkeypatch):
    stub_daily_prices(monkeypatch, lambda day: 100000.0)


@pytest.fixture
def client(auth_client):
    r = auth_client.delete("/api/transactions/delete_all?confirm=DELETE")
    assert r.status_code in (200, 204)
    _delete_own(auth_client)
    yield auth_client
    _delete_own(auth_client)


def _delete_own(client) -> None:
    for mapping in listed(client):
        if not mapping["ready_made"]:
            client.delete(f"/api/import/exchange/mappings/{mapping['id']}")


@pytest.fixture
def coinbase_back(monkeypatch):
    """Coinbase's mapping once a real export has been checked against it."""
    monkeypatch.setitem(exchange_mappings.READY_MADE, "coinbase", replace(exchange_mappings.COINBASE, checked=True))


def listed(client) -> list[dict]:
    r = client.get("/api/import/exchange/mappings")
    assert r.status_code == 200, r.text
    return r.json()["mappings"]


def columns(client, content: bytes) -> dict:
    r = client.post("/api/import/exchange/columns", files={"file": ("file.csv", io.BytesIO(content), "text/csv")})
    assert r.status_code == 200, r.text
    return r.json()


def preview(client, content: bytes, mapping_id: str) -> dict:
    r = client.post("/api/import/exchange/preview", data={"mapping_id": mapping_id},
                    files={"file": ("file.csv", io.BytesIO(content), "text/csv")})
    assert r.status_code == 200, r.text
    return r.json()


def saved(client, mapping: dict = OWN) -> str:
    r = client.post("/api/import/exchange/mappings", json=mapping)
    assert r.status_code == 200, r.text
    return r.json()["id"]


# The list

def test_river_is_the_only_ready_made_mapping_listed(client):
    assert [(m["id"], m["name"], m["ready_made"]) for m in listed(client)] == [("river", "River", True)]


def test_the_list_no_longer_says_whether_a_mapping_was_checked(client):
    assert all("checked" not in mapping for mapping in listed(client))


def test_every_mapping_not_listed_is_one_no_real_export_was_checked_against():
    assert {m.id for m in exchange_mappings.READY_MADE.values() if not m.checked} == set(HIDDEN)
    assert [m.id for m in exchange_mappings.listed()] == ["river"]


@pytest.mark.parametrize("mapping_id, name", HIDDEN.items())
def test_a_mapping_not_listed_still_reads_its_file_by_its_id(client, mapping_id, name):
    answer = preview(client, (FILES / name).read_bytes(), mapping_id)
    assert answer["proposals"] and answer["errors"] == []


@pytest.mark.parametrize("name", HIDDEN.values())
def test_a_file_isnt_said_to_look_like_a_mapping_not_listed(client, name):
    assert columns(client, (FILES / name).read_bytes())["looks_like"] is None


# A hidden mapping's name, and the day it comes back

def test_an_own_mapping_may_take_the_name_of_a_mapping_not_listed(client):
    mapping_id = saved(client)
    assert [(m["id"], m["name"]) for m in listed(client) if not m["ready_made"]] == [(mapping_id, "Coinbase")]


def test_an_own_mapping_still_cant_take_rivers_name(client):
    r = client.post("/api/import/exchange/mappings", json={**OWN, "name": "river"})
    assert r.status_code == 409 and r.json()["detail"] == "A ready-made mapping has that name."


def test_a_mapping_brought_back_doesnt_replace_the_owners_of_its_name(client, monkeypatch):
    mapping_id = saved(client)
    monkeypatch.setitem(exchange_mappings.READY_MADE, "coinbase", replace(exchange_mappings.COINBASE, checked=True))
    mine = next(m for m in listed(client) if m["id"] == mapping_id)
    assert (mine["name"], mine["ready_made"], mine["mapping"]["columns"]["date"]) == ("Coinbase", False, "When")
    # Read by the owner's columns, which Coinbase's own mapping doesn't find in the file
    answer = preview(client, OWN_FILE, mapping_id)
    assert [(p["type"], p["amount"]) for p in answer["proposals"]] == [("Buy", "0.01000000")]
    assert "does not look like" in preview(client, OWN_FILE, "coinbase")["errors"][0]["message"]


def test_the_owners_mapping_doesnt_replace_the_one_brought_back(client, monkeypatch):
    content = (FILES / HIDDEN["coinbase"]).read_bytes()
    before = preview(client, content, "coinbase")
    mapping_id = saved(client)
    monkeypatch.setitem(exchange_mappings.READY_MADE, "coinbase", replace(exchange_mappings.COINBASE, checked=True))
    assert [(m["id"], m["name"], m["ready_made"]) for m in listed(client)] == [
        ("river", "River", True), ("coinbase", "Coinbase", True), (mapping_id, "Coinbase", False)]
    # Coinbase's file by Coinbase's id is read as before the owner's mapping had its name, never by the owner's
    assert preview(client, content, "coinbase") == before
    assert columns(client, content)["looks_like"] == "coinbase"
    assert "does not look like" in preview(client, content, mapping_id)["errors"][0]["message"]


def test_a_name_is_kept_from_new_mappings_once_its_mapping_is_back(client, coinbase_back):
    r = client.post("/api/import/exchange/mappings", json=OWN)
    assert r.status_code == 409 and r.json()["detail"] == "A ready-made mapping has that name."


def test_the_owners_mapping_keeps_its_name_when_saved_again_once_its_names_mapping_is_back(client, monkeypatch):
    """Its name was its own before the ready-made one came back: an edit is saved under it, and only a
    mapping taking the name anew is refused."""
    mine, other = saved(client), saved(client, {**OWN, "name": "Elsewhere"})
    monkeypatch.setitem(exchange_mappings.READY_MADE, "coinbase", replace(exchange_mappings.COINBASE, checked=True))
    edited = {**OWN, "name": "coinbase", "zone": "America/Chicago"}
    r = client.put(f"/api/import/exchange/mappings/{mine}", json=edited)
    assert r.status_code == 200, r.text
    assert next(m for m in listed(client) if m["id"] == mine)["mapping"]["zone"] == "America/Chicago"
    r = client.put(f"/api/import/exchange/mappings/{other}", json={**OWN, "name": "Coinbase"})
    assert r.status_code == 409 and r.json()["detail"] == "A ready-made mapping has that name."
    assert next(m for m in listed(client) if m["id"] == other)["name"] == "Elsewhere"


# How a column writes its numbers

@pytest.mark.parametrize("cells, expected", [
    (["0.005"], "point"), (["0,005"], "comma"), (["1,234.56"], "point"), (["1.234,56"], "comma"),
    (["$1,010.00"], "point"), (["(1.50)"], "point"), (["0.01 BTC"], "point"), (["12.345.678"], "comma"),
    (["1,234"], "unclear"), (["1.234"], "unclear"), (["-1,234"], "unclear"),
    (["100"], None), ([""], None), (["Bought"], None), (["2025-04-01 09:00"], None), (["a.b"], None),
    (["1,234", "0.50"], "point"), (["1.234", "0,50"], "comma"), (["0.5", "0,5"], "unclear"),
    (["1,234", "100", ""], "unclear"), ([], None),
])
def test_a_columns_number_format_is_what_its_cells_can_only_be(cells, expected):
    assert number_format(cells) == expected


# How a column writes its dates

@pytest.mark.parametrize("cells, expected", [
    (["04/13/2025 10:00"], "month"), (["13/04/2025 10:00"], "day"), (["04/01/2025 10:00"], "unclear"),
    (["4/1/2025"], "unclear"), (["05/05/2025 10:00"], None), (["13/13/2025 10:00"], None),
    (["2025-04-01 10:00"], None), (["Jan 5 2025 10:00"], None), (["5 Jan 2025 10:00"], None), ([""], None),
    (["04/01/2025", "04/13/2025"], "month"), (["04/01/2025", "13/04/2025"], "day"),
    (["04/13/2025", "13/04/2025"], "unclear"), (["04/01/20251"], None), ([], None),
    # Strict ASCII, spacing, calendar validity and readable-time checks (#1147)
    (["04/01/２０２５ 10:00"], None), (["04/01/２０２５"], None), (["4/ 1/2025 10:00"], None), (["4/ 1/2025"], None),
    (["02/29/2025"], None), (["02/29/2024"], "month"), (["29/02/2024"], "day"),
    (["04/31/2025"], None), (["00/13/2025"], None), (["04/01/0000"], None),
    (["04/01/2025 foo"], None), (["04/01/2025T10:00:00Z"], None),
    (["04 /01/2025"], None), (["04/01 /2025"], None), (["04/01/ 2025"], None), ([" 04/13/2025 "], "month"),
    (["04/01/2025 10:00", "02/29/2025 10:00"], "unclear"), (["04/01/2025 10:00", "13/04/2025 foo"], "unclear"),
    (["04/13/2025 badtime", "13/04/2025 10:00"], "day"),
    (["04/13/2025 10:00", *(["04/01/2025 10:00"] * 40), "13/04/2025 10:00"], "unclear"),
])
def test_a_columns_date_order_is_what_its_cells_can_only_be(cells, expected):
    assert date_order(cells) == expected


def _moment(text: str, day_first: bool) -> datetime | None:
    try:
        return read_moment(text, "UTC", day_first)
    except RowError:
        return None


@pytest.mark.parametrize("text", [
    "04/13/2025 10:00", "13/04/2025 10:00", "04/01/2025 10:00", "4/1/2025 10:00", "05/05/2025 10:00",
    "13/13/2025 10:00", "2025-04-01 10:00", "2025-04-01T10:00:00Z", "Jan 5 2025 10:00", "5 Jan 2025 10:00",
    "April 1, 2025 10:00 AM", "04/01/2025 10:00:00 PST", "04/01/25 10:00",
    "2025/04/01 10:00", "2025/04/13 10:00", "2025/13/04 10:00", "2025/4/1 10:00",  # its year first (#1141)
    # Non-ASCII digits, leading-space %d/%H, invalid calendar dates/times/offsets (#1147)
    "04/01/２０２５ 10:00", "04/01/٢٠٢٥ 10:00", "04/1２/2025 10:00", "1２/04/2025 10:00", "04/01/2025 1０:00",
    "4/ 1/2025 10:00", "04/ 1/2025 10:00", "2025/04/ 1 10:00", "2025-04- 1 10:00", "2025-04-01T 9:00:00Z",
    "04/01/2025T10:00:00Z", "04/01/2025 foo", "02/29/2025 10:00", "02/29/2024 10:00", "02/30/2025 10:00",
    "04/31/2025 10:00", "00/15/2025 10:00", "04/01/0000 10:00", "04/01/2025 10:00+25:00",
    "04/01/2025 10:00+00:99", "01/01/0001 00:00+05:00",
    # Valid whitespace and negative offsets that stay accepted
    "04/01/2025\xa010:00", "April\xa01, 2025 10:00\u202fAM", "04/01/2025 10:00 -05:00",
    "04/01/2025 10:00 +05:00", "4/1/2025 9:05:07 pm", "Jan  5 2025 10:00",
])
def test_the_date_order_found_is_the_one_the_importer_reads_by(text):
    month_first, day_first = _moment(text, False), _moment(text, True)
    if month_first is not None and day_first is not None:
        expected = "unclear" if month_first != day_first else None
    else:
        expected = "month" if month_first is not None else "day" if day_first is not None else None
    assert date_order([text]) == expected


# The columns route

FILE = (
    "When,Type,Coins,Dollars,Charge\n"
    "2025-04-01 09:00,Bought,0.01000000,\"1,010.00\",10.00\n"
    "2025-04-02 09:00,Sold,0.00500000,495,5\n"
).encode()


def test_the_columns_route_says_how_a_file_writes_its_numbers(client):
    found = columns(client, FILE)
    assert found["numbers"] == {"Coins": "point", "Dollars": "point", "Charge": "point"}
    assert found["date_orders"] == {}


def test_the_columns_route_says_when_a_files_values_leave_it_unclear(client):
    found = columns(client, b"When,Type,Coins,Dollars\n04/01/2025 09:00,Bought,1,\"1,234\"\n")
    assert found["numbers"] == {"Dollars": "unclear"}
    assert found["date_orders"] == {"When": "unclear"}


def test_a_decimal_comma_and_a_day_first_date_are_found(client):
    found = columns(client, b"When,Type,Coins,Dollars\n13/04/2025 09:00,Bought,\"0,01000000\",\"1.010,00\"\n")
    assert found["numbers"] == {"Coins": "comma", "Dollars": "comma"}
    assert found["date_orders"] == {"When": "day"}


def test_every_row_counts_not_only_the_first_ones_shown(client):
    """The words shown for a column stop at thirty: the cell that settles a
    file's dates or numbers may come after them."""
    unclear = "".join(f"04/{day:02d}/2025 09:{minute:02d},Bought,1,\"1,{minute:03d}\"\n"
                      for day in range(1, 13) for minute in range(4))
    settled = columns(client, ("When,Type,Coins,Dollars\n" + unclear + "04/13/2025 09:00,Bought,1,10.50\n").encode())
    assert (settled["date_orders"], settled["numbers"]) == ({"When": "month"}, {"Dollars": "point"})
    left = columns(client, ("When,Type,Coins,Dollars\n" + unclear).encode())
    assert (left["date_orders"], left["numbers"]) == ({"When": "unclear"}, {"Dollars": "unclear"})


def test_a_file_under_its_exchanges_lines_is_judged_by_its_rows_alone(client):
    found = columns(client, b"Exported 04/01/2025\n\n" + FILE)
    assert found["header_row"] == 3 and found["date_orders"] == {}

