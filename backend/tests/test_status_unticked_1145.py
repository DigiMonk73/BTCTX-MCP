"""
#1145: a file's columns matched by hand, with a Status column matched and
no status said to be a completed row's, read every row: a purchase the
exchange marked pending or failed was proposed as a buy, unasked. Such a
mapping is refused wherever it is used or saved; one saved before the
rule stays listed (the screen asks its question) and reads no file by its
id until a status is given. A mapping with a status given, or with no
Status column matched, reads as it did.

All rows are synthetic.
"""

import io
import json

import pytest

from backend.schemas.exchange_import import OwnMapping
from backend.services import exchange_mappings
from backend.services.exchange_mappings import STATUS_NOT_ASKED
from backend.tests.conftest import stub_daily_prices

FILE = (b"When,Type,Coins,Dollars,State\n"
        b"2025-04-01 09:00,Bought,0.01000000,1000.00,Completed\n"
        b"2025-04-02 09:00,Bought,0.02000000,2000.00,Pending\n"
        b"2025-04-03 09:00,Bought,0.03000000,3000.00,Failed\n")
NO_STATUS_COLUMN = {
    "name": "Example Exchange",
    "columns": {"date": "When", "kind": "Type", "btc": "Coins", "usd": "Dollars"},
    "kinds": {"Bought": "buy"},
}
UNANSWERED = {**NO_STATUS_COLUMN, "columns": {**NO_STATUS_COLUMN["columns"], "status": "State"}}
ANSWERED = {**UNANSWERED, "done": ["Completed"]}
URL = "/api/import/exchange"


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
    for mapping in client.get(f"{URL}/mappings").json()["mappings"]:
        if not mapping["ready_made"]:
            client.delete(f"{URL}/mappings/{mapping['id']}")


def preview(client, **how):
    return client.post(f"{URL}/preview", data=how, files={"file": ("file.csv", io.BytesIO(FILE), "text/csv")})


def refused(response) -> bool:
    """Whether the answer is the refusal, in its words."""
    assert response.status_code == 422, response.text
    return response.json()["detail"] == STATUS_NOT_ASKED


def bought(response) -> list[str]:
    assert response.status_code == 200, response.text
    return [p["amount"] for p in response.json()["proposals"] if p["type"] == "Buy"]


@pytest.fixture
def saved_before(client, monkeypatch):
    """The id of a mapping saved before the rule: a Status column, no status."""
    with monkeypatch.context() as before:
        before.setattr(exchange_mappings, "refuse_status_unasked", lambda own: None)
        r = client.post(f"{URL}/mappings", json=UNANSWERED)
    assert r.status_code == 200, r.text
    return r.json()["id"]


def test_the_refusal_says_what_to_do():
    assert STATUS_NOT_ASKED == (
        "The mapping can't be used: its Status column is matched, but no status is ticked as a completed row's. "
        "Tick each status that means a row completed, or match no Status column to read every row.")


def test_an_unsaved_mapping_with_no_status_given_reads_no_row(client):
    r = preview(client, mapping=json.dumps(UNANSWERED))
    assert refused(r)


def test_no_status_given_as_an_empty_list_is_refused_too(client):
    r = preview(client, mapping=json.dumps({**UNANSWERED, "done": []}))
    assert refused(r)


def test_it_isn_t_saved(client):
    r = client.post(f"{URL}/mappings", json=UNANSWERED)
    assert refused(r)
    assert all(m["ready_made"] for m in client.get(f"{URL}/mappings").json()["mappings"])


def test_a_saved_mapping_isn_t_replaced_by_one(client):
    saved = client.post(f"{URL}/mappings", json=ANSWERED).json()["id"]
    r = client.put(f"{URL}/mappings/{saved}", json=UNANSWERED)
    assert refused(r)
    assert exchange_mappings_of(client)[saved]["done"] == ["Completed"]


def exchange_mappings_of(client) -> dict[str, dict]:
    return {m["id"]: m["mapping"] for m in client.get(f"{URL}/mappings").json()["mappings"] if not m["ready_made"]}


def test_with_a_status_given_the_other_rows_are_left_out(client):
    assert bought(preview(client, mapping=json.dumps(ANSWERED))) == ["0.01000000"]


def test_with_no_status_column_matched_every_row_is_read(client):
    assert bought(preview(client, mapping=json.dumps(NO_STATUS_COLUMN))) == ["0.01000000", "0.02000000", "0.03000000"]


# A mapping saved before the rule

def test_one_saved_before_stays_listed_as_it_was_saved(client, saved_before):
    stored = exchange_mappings_of(client)[saved_before]
    assert (stored["columns"]["status"], stored["done"]) == ("State", [])


def test_one_saved_before_reads_no_file_by_its_id(client, saved_before):
    r = preview(client, mapping_id=saved_before)
    assert refused(r)


def test_one_saved_before_isn_t_saved_again_unanswered(client, saved_before):
    r = client.put(f"{URL}/mappings/{saved_before}", json=UNANSWERED)
    assert refused(r)


def test_one_saved_before_reads_its_file_once_a_status_is_given(client, saved_before):
    assert client.put(f"{URL}/mappings/{saved_before}", json=ANSWERED).status_code == 200
    assert bought(preview(client, mapping_id=saved_before)) == ["0.01000000"]


def test_one_saved_with_a_status_reads_by_its_id_as_it_did(client):
    saved = client.post(f"{URL}/mappings", json=ANSWERED).json()["id"]
    assert exchange_mappings_of(client)[saved]["done"] == ["Completed"]
    assert bought(preview(client, mapping_id=saved)) == ["0.01000000"]


def test_the_stored_mappings_are_read_without_the_rule():
    # Refusing one where the stored ones are read (the list, a restore) would drop it, unasked
    stored = json.dumps({"last_id": 1, "mappings": {"own-1": OwnMapping.model_validate(UNANSWERED).model_dump(mode="json")}})
    last_id, mappings = exchange_mappings._read(stored)
    assert (last_id, list(mappings), mappings["own-1"].done) == (1, ["own-1"], [])


def test_every_ready_made_mapping_with_a_status_column_uses_a_completed_allowlist():
    # Ready-made mappings with a Status column list completed statuses explicitly (#1202)
    cash_app = exchange_mappings.READY_MADE["cash-app"]
    assert cash_app.done == frozenset({"complete", "completed"})
    for mapping in exchange_mappings.READY_MADE.values():
        if mapping.columns and mapping.columns.status:
            assert mapping.done, f"{mapping.id} lacks done allowlist"
    assert exchange_mappings.mapping_by_id(None, "cash-app") is cash_app
