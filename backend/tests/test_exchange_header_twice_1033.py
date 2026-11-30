"""
An exchange's file whose header names a column the import reads more than
once is refused, naming the column and where it is (#1033), as BitcoinTX's
own CSV import refuses one (#1015). It was read without a word: a mapped
file (a ready-made exchange's, Kraken's ledger, the owner's own mapping)
from the first of the two, River's from the last. Where the two columns
differ, a row's amount, date or price came from one of them and nobody was
told which. A column the import doesn't read may repeat.

All rows are synthetic.
"""

import io
import json

import pytest

from backend.services import exchange_import
from backend.services.exchange_kraken import read_ledger
from backend.services.exchange_mappings import READY_MADE, Columns, Mapping
from backend.services.river_import import parse_river_csv
from backend.tests.conftest import stub_daily_prices

OWN = Mapping(id="own-1", name="Example Exchange",
              columns=Columns(date=("When",), kind=("Type",), btc=("Coins",), usd=("Dollars",), fee=("Charge",),
                              row_id=("Ref",)),
              kinds={"bought": "buy"}, optional=frozenset({"row_id"}))
RIVER_HEADER = "Date,Sent Amount,Sent Currency,Received Amount,Received Currency,Fee Amount,Fee Currency,Tag"
KRAKEN_HEADER = '"txid","refid","time","type","subtype","aclass","asset","wallet","amount","fee","balance"'


def twice(name: str, places: str) -> str:
    return (f"The header has the column {name} more than once (columns {places}): BitcoinTX can't tell which one to "
            "read. Remove or rename the others.")


def file(*lines: str) -> bytes:
    return ("\n".join(lines) + "\n").encode()


def said(errors) -> list[tuple[int, str | None, str]]:
    return [(e.row_number, e.column, e.message) for e in errors]


@pytest.fixture(autouse=True)
def _no_network(monkeypatch):
    stub_daily_prices(monkeypatch, lambda day: 100000.0)


# A mapped file: the first of the two was read

def test_a_mapped_files_column_named_twice_refuses_the_file():
    """The bitcoin amount twice, 0.001 and 0.002: the first was imported, without a word."""
    read = exchange_import.read_file(
        file("When,Type,Coins,Dollars,Charge,Coins", "2025-01-06 15:30:00,Bought,0.001,100.00,1.00,0.002"), OWN)
    assert said(read.errors) == [(0, None, twice("Coins", "C and F"))]
    assert read.rows == [] and read.warnings == []


def test_its_name_is_compared_as_the_header_is_read():
    """Any case, spaces around it aside; said as the file first writes it."""
    read = exchange_import.read_file(
        file("When,Type,Coins,Dollars,Charge, COINS ", "2025-01-06 15:30:00,Bought,0.001,100.00,1.00,0.002"), OWN)
    assert said(read.errors) == [(0, None, twice("Coins", "C and F"))]


def test_each_column_named_twice_is_said_in_the_headers_order_and_one_named_three_times_once():
    read = exchange_import.read_file(
        file("When,Dollars,Type,Coins,Dollars,Charge,When,Dollars",
             "2025-01-06 15:30:00,100.00,Bought,0.001,200.00,1.00,2025-01-07 15:30:00,300.00"), OWN)
    assert [e.message for e in read.errors] == [twice("When", "A and G"), twice("Dollars", "B, E and H")]


def test_a_column_the_mapping_doesnt_read_may_be_named_twice():
    """Nothing is read from it; nor from a spreadsheet's empty columns at the end, which have no name."""
    read = exchange_import.read_file(
        file("When,Type,Coins,Dollars,Charge,My note,My note,,", "2025-01-06 15:30:00,Bought,0.001,100.00,1.00,a,b,,"),
        OWN)
    assert read.errors == [] and len(read.rows) == 1


def test_only_the_name_a_role_is_read_from_counts():
    """Coinbase's dollars are read from the first of three names its files have had: an older name
    twice beside it is never read."""
    coinbase = READY_MADE["coinbase"]
    newest, older = coinbase.columns.usd[0], coinbase.columns.usd[1]
    header = f"Timestamp,Transaction Type,Asset,Quantity Transacted,Subtotal,\"{newest}\",Fees and/or Spread,Notes"
    row = "2025-01-06T15:30:00Z,Buy,BTC,0.001,100.00,101.00,1.00,"
    assert exchange_import.read_file(file(f'{header},"{older}","{older}"', row + ",1,2"), coinbase).errors == []
    read = exchange_import.read_file(file(f'{header},"{newest}"', row + ",202.00"), coinbase)
    assert [e.message for e in read.errors] == [twice(newest, "F and I")]


def test_a_column_a_leave_out_rule_or_a_converts_notes_read_counts_too():
    coinbase = READY_MADE["coinbase"]
    header = ("Timestamp,Transaction Type,Asset,Quantity Transacted,Spot Price Currency,Subtotal,"
              '"Total (inclusive of fees and/or spread)",Fees and/or Spread,Notes')
    row = "2025-01-06T15:30:00Z,Buy,BTC,0.001,USD,100.00,101.00,1.00,"
    assert exchange_import.read_file(file(header, row), coinbase).errors == []
    for name, places in (("Spot Price Currency", "E and J"), ("Notes", "I and J")):
        read = exchange_import.read_file(file(f"{header},{name}", row + ",EUR"), coinbase)
        assert [e.message for e in read.errors] == [twice(name, places)], name


def test_two_things_read_from_one_column_named_once_arent_a_repeat():
    """A mapping may read its dollars and its fee's currency, say, from one column: the header
    names it once. Named twice, it is said once."""
    both = Mapping(id="own-2", name="Example Exchange", kind="buy",
                   columns=Columns(date=("When",), btc=("Coins",), usd=("Dollars",), before_fee=("Dollars",)))
    row = "2025-01-06 15:30:00,0.001,100.00"
    assert exchange_import.read_file(file("When,Coins,Dollars", row), both).errors == []
    read = exchange_import.read_file(file("When,Coins,Dollars,Dollars", row + ",200.00"), both)
    assert [e.message for e in read.errors] == [twice("Dollars", "C and D")]


def test_a_byte_order_mark_isnt_part_of_the_first_columns_name():
    read = exchange_import.read_file(
        "\ufeffWhen,Type,Coins,Dollars,Charge,When\n2025-01-06 15:30:00,Bought,0.001,100.00,1.00,2025-01-07\n".encode(),
        OWN)
    assert [e.message for e in read.errors] == [twice("When", "A and F")]


def test_blank_names_in_the_header_and_a_header_written_again_read_as_before():
    """Empty header cells name no column; a second export joined below the first repeats the header as a row."""
    read = exchange_import.read_file(
        file("When,,Type,Coins,,Dollars,Charge", "2025-01-06 15:30:00,,Bought,0.001,,100.00,1.00",
             "When,,Type,Coins,,Dollars,Charge", "2025-01-07 15:30:00,,Bought,0.002,,200.00,2.00"), OWN)
    assert read.errors == [] and len(read.rows) == 2


@pytest.mark.parametrize(("mapping", "name"), [("strike", "Status"), ("swan-withdrawals", "Canceled At")])
def test_a_ready_made_mappings_status_or_leave_out_column_counts(mapping, name):
    """Each built from the mapping's own names, so the file is one it reads."""
    reads = READY_MADE[mapping]
    names = [names[0] for names in reads.columns.roles().values()]
    names += [rule.column for rule in reads.leave_out if rule.column not in names]
    assert name in names, names
    places = [names.index(name), len(names)]
    letters = " and ".join(chr(ord("A") + place) for place in places)
    read = exchange_import.read_file(file(",".join(f'"{n}"' for n in [*names, name]), "," * len(names)), reads)
    assert [e.message for e in read.errors] == [twice(name, letters)]


def test_lines_above_the_header_dont_move_its_columns():
    """An exchange may write its name above its header (Coinbase, Swan)."""
    read = exchange_import.read_file(
        file("Example Exchange", "Statement for a made-up account", "When,Type,Coins,Dollars,Charge,Coins",
             "2025-01-06 15:30:00,Bought,0.001,100.00,1.00,0.002"), OWN)
    assert said(read.errors) == [(0, None, twice("Coins", "C and F"))]


# Kraken's ledger

def test_krakens_ledger_with_a_column_named_twice_is_refused():
    line = '"L1","R1","2025-01-06 15:30:00","deposit","","currency","XXBT","spot / main",0.0010000000,0,0.001'
    assert read_ledger(exchange_import.records(file(KRAKEN_HEADER, line))).errors == []
    read = read_ledger(exchange_import.records(file(KRAKEN_HEADER + ',"amount"', line + ",0.0020000000")))
    assert said(read.errors) == [(0, None, twice("amount", "I and L"))]
    assert read.rows == []
    read = read_ledger(exchange_import.records(file(KRAKEN_HEADER + ',"subtype"', line + ',"spotfromfutures"')))
    assert [e.message for e in read.errors] == [twice("subtype", "E and L")]
    assert read_ledger(exchange_import.records(file(KRAKEN_HEADER + ',"balance"', line + ",5"))).errors == []


# River's file: the last of the two was read

def test_rivers_file_with_a_column_named_twice_is_refused():
    """Received Amount twice, 0.0025 and 0.0050: the last was imported, without a word."""
    rows, errors = parse_river_csv(file(RIVER_HEADER + ",Received Amount",
                                        "2024-01-01 10:00:00,100.00,USD,0.0025,BTC,,,Buy,0.0050"))
    assert said(errors) == [(0, None, twice("Received Amount", "D and I"))]
    assert rows == []


def test_rivers_columns_are_compared_in_any_case_and_said_as_first_written():
    rows, errors = parse_river_csv(file(RIVER_HEADER + ",date", "2024-01-01 10:00:00,100.00,USD,0.0025,BTC,,,Buy,2024-02-02"))
    assert said(errors) == [(0, None, twice("Date", "A and I"))]


def test_rivers_file_may_repeat_a_column_river_doesnt_read():
    rows, errors = parse_river_csv(file(RIVER_HEADER + ",Memo,Memo", "2024-01-01 10:00:00,100.00,USD,0.0025,BTC,,,Buy,a,b"))
    assert errors == [] and len(rows) == 1


# Through the import's own routes

def preview(client, content: bytes, **form) -> dict:
    r = client.post("/api/import/exchange/preview", data=form, files={"file": ("f.csv", io.BytesIO(content), "text/csv")})
    assert r.status_code == 200, r.text
    return r.json()


@pytest.fixture
def client(auth_client):
    assert auth_client.delete("/api/transactions/delete_all?confirm=DELETE").status_code in (200, 204)
    return auth_client


def test_the_preview_says_it_and_proposes_nothing(client):
    own = {"name": "Example Exchange", "kinds": {"Bought": "buy"},
           "columns": {"date": "When", "kind": "Type", "btc": "Coins", "usd": "Dollars", "fee": "Charge"}}
    answer = preview(client, file("When,Type,Coins,Dollars,Charge,Coins", "2025-01-06 15:30:00,Bought,0.001,100.00,1.00,0.002"),
                     mapping=json.dumps(own))
    assert [(e["row_number"], e["message"]) for e in answer["errors"]] == [(0, twice("Coins", "C and F"))]
    assert answer["proposals"] == []
    answer = preview(client, file(RIVER_HEADER + ",Tag", "2024-01-01 10:00:00,100.00,USD,0.0025,BTC,,,Buy,Sell"),
                     mapping_id="river")
    assert [(e["row_number"], e["message"]) for e in answer["errors"]] == [(0, twice("Tag", "H and I"))]
    assert answer["proposals"] == []
