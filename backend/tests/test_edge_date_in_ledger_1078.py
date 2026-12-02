"""
A ledger that holds a transaction dated at the very edge of Python's years
(#1078). The app never saves one (dates run from 2009 to today), so it is
hand-made or damaged. Where its day can't be worked out in the tax
timezone (a sale at the end of year 9999, in a timezone ahead of UTC), a
save on top of it is refused. The refusal is the plain one of a date out
of range (#211), from each way in: the AI import's preview said "Unexpected
error" for the row previewed, and the River import answered a server
error. Nothing is saved either way.
"""

from datetime import datetime

import pytest

from backend.models.transaction import Transaction
from backend.services.tax_time import DATE_OUT_OF_RANGE
from backend.tests.test_imports_do_not_block import RIVER_ROW
from backend.tests.two_exchanges import BANK, EXCHANGE_BTC, EXCHANGE_USD, ledger  # noqa: F401

DEPOSIT = dict(date="2025-06-01", type="Deposit", amount="1", from_account="External", to_account="Wallet",
               source="MyBTC", cost_basis_usd="100")
REFUSED = (422, {"detail": DATE_OUT_OF_RANGE})


@pytest.fixture
def edge(ledger):  # noqa: F811
    """A Tokyo ledger whose sale is dated 9999-12-31 23:00 UTC by hand: the next year there."""
    ledger.set_tax_timezone("Asia/Tokyo")
    ledger.save("Buy", "2024-01-01", BANK, EXCHANGE_BTC, "1", cost_basis_usd="40000")
    sale = ledger.save("Sell", "2024-06-01", EXCHANGE_BTC, EXCHANGE_USD, "0.1", gross_proceeds_usd="6000")
    with ledger.Session() as db:
        db.query(Transaction).filter(Transaction.id == sale["id"]).update({"timestamp": datetime(9999, 12, 31, 23)})
        db.commit()
    return ledger.client


def _saved(client) -> int:
    return len(client.get("/api/transactions").json())


def test_the_ai_imports_preview_refuses_the_date_plainly(edge, caplog):
    with caplog.at_level("INFO"):
        r = edge.post("/api/import/entries/preview", json={"rows": [DEPOSIT, {**DEPOSIT, "date": "2025-07-01"}]})
    assert r.status_code == 200, r.text
    first, second = r.json()["results"]
    assert (first["status"], first["errors"]) == ("rejected", [DATE_OUT_OF_RANGE])
    assert second["status"] == "not_simulated"
    assert "failed" not in caplog.text  # a refusal, not an unexpected error for the log
    assert _saved(edge) == 2


def test_as_the_add_and_the_form_do(edge):
    """What stays: the two that already refused it plainly."""
    add = edge.post("/api/import/entries/execute", json={"rows": [DEPOSIT]})
    form = edge.post("/api/transactions", json=dict(
        type="Deposit", timestamp="2025-06-01T12:00:00Z", from_account_id=99, to_account_id=2, amount="1",
        source="MyBTC", cost_basis_usd="100"))
    assert (add.status_code, add.json()) == REFUSED and (form.status_code, form.json()) == REFUSED
    assert _saved(edge) == 2


def test_the_river_import_refuses_it_too(edge):
    r = edge.post("/api/import/river/execute", json={"rows": [RIVER_ROW]})
    assert (r.status_code, r.json()) == (422, {"detail": f"Import failed: {DATE_OUT_OF_RANGE} No transactions were saved."})
    assert _saved(edge) == 2
