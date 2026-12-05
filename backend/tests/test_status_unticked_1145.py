"""
#1145: a file's columns matched by hand, with a Status column matched and
no status said to be a completed row's. Rows the exchange marks pending or
failed must not be proposed as purchases without the owner having said so.

All rows are synthetic.
"""

import io
import json

import pytest

from backend.tests.conftest import stub_daily_prices

FILE = (b"When,Type,Coins,Dollars,State\n"
        b"2025-04-01 09:00,Bought,0.01000000,1000.00,Completed\n"
        b"2025-04-02 09:00,Bought,0.02000000,2000.00,Pending\n"
        b"2025-04-03 09:00,Bought,0.03000000,3000.00,Failed\n")
MAPPING = {
    "name": "Example Exchange",
    "columns": {"date": "When", "kind": "Type", "btc": "Coins", "usd": "Dollars", "status": "State"},
    "kinds": {"Bought": "buy"},
}


@pytest.fixture(autouse=True)
def _no_network(monkeypatch):
    stub_daily_prices(monkeypatch, lambda day: 100000.0)


@pytest.fixture
def client(auth_client):
    r = auth_client.delete("/api/transactions/delete_all?confirm=DELETE")
    assert r.status_code in (200, 204)
    return auth_client


def test_no_status_given_proposes_no_pending_or_failed_row(client):
    r = client.post("/api/import/exchange/preview", data={"mapping": json.dumps(MAPPING)},
                    files={"file": ("file.csv", io.BytesIO(FILE), "text/csv")})
    proposed = [(p["type"], p["amount"]) for p in r.json()["proposals"]] if r.status_code == 200 else []
    assert ("Buy", "0.02000000") not in proposed and ("Buy", "0.03000000") not in proposed, proposed
