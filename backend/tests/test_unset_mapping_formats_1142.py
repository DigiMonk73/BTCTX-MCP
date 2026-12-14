"""
A saved exchange mapping made from a file that doesn't settle how numbers or
dates are written stores None ("not yet said") instead of forcing False
(#1142). Reused on a later file:
- if the file settles the format (e.g. 25/04/2025 or 1.000,50), that format is
  used;
- if no cell in the file depends on it (e.g. ISO dates or whole numbers),
  either way reads it the same;
- if the file's cells are ambiguous or disagree (e.g. 04/01/2025 or 1,000),
  preview refuses (422) instead of silently guessing month-first or decimal
  point.

Mappings saved with explicit True/False keep reading files by their stored
answers, and backup/restore preserves both None and explicit booleans.

All rows are synthetic.
"""

import io
import json

import pytest
from fastapi.testclient import TestClient

from backend.main import app
from backend.services.csv_import import TOO_MANY_FIELDS
from backend.tests.conftest import stub_daily_prices
from backend.tests.test_restore_checks import OWNER, REFERENCE_1X, _backup, _restore, _sealed, live  # noqa: F401

URL = "/api/import/exchange"
NUMBERS_REFUSAL = (
    "The mapping can't read this file yet: it doesn't say how numbers are written, and the file's numbers leave it "
    "unclear. Choose how numbers are written (1,234.56 or 1.234,56) and try again."
)
DATES_REFUSAL = (
    "The mapping can't read this file yet: it doesn't say how dates are written, and the file's dates leave it "
    "unclear. Choose whether dates put the month or the day first and try again."
)
FORMATS_REFUSAL = (
    "The mapping can't read this file yet: it doesn't say how numbers or dates are written, and the file's values "
    "leave both unclear. Choose how numbers and dates are written and try again."
)

BASE_MAPPING = {
    "name": "Example Exchange",
    "columns": {"date": "When", "kind": "Type", "btc": "Coins", "usd": "Dollars"},
    "kinds": {"Bought": "buy"},
    "zone": "UTC",
}
UNSET_MAPPING = {**BASE_MAPPING, "decimal_comma": None, "day_first": None}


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


def _own_by_id(client) -> dict[str, dict]:
    return {m["id"]: m["mapping"] for m in client.get(f"{URL}/mappings").json()["mappings"] if not m["ready_made"]}


def _preview(client, csv_text: str, **how):
    return client.post(
        f"{URL}/preview",
        data=how,
        files={"file": ("exchange.csv", io.BytesIO(csv_text.encode()), "text/csv")},
    )


def test_refusal_messages_say_what_to_do():
    from backend.services.exchange_import import DATES_NOT_ASKED, FORMATS_NOT_ASKED, NUMBERS_NOT_ASKED

    assert NUMBERS_NOT_ASKED == NUMBERS_REFUSAL
    assert DATES_NOT_ASKED == DATES_REFUSAL
    assert FORMATS_NOT_ASKED == FORMATS_REFUSAL


def test_saving_unset_formats_stores_null_not_false(client):
    saved = client.post(f"{URL}/mappings", json=UNSET_MAPPING)
    assert saved.status_code == 200, saved.text
    body = saved.json()
    assert body["mapping"]["decimal_comma"] is None
    assert body["mapping"]["day_first"] is None

    stored = _own_by_id(client)[body["id"]]
    assert stored["decimal_comma"] is None
    assert stored["day_first"] is None

    # Omitting both fields also defaults to None ("not yet said").
    omitted = client.post(f"{URL}/mappings", json={**BASE_MAPPING, "name": "Omitted"})
    assert omitted.status_code == 200, omitted.text
    assert omitted.json()["mapping"]["decimal_comma"] is None
    assert omitted.json()["mapping"]["day_first"] is None


def test_unset_saved_mapping_refuses_ambiguous_slashed_date_instead_of_reading_april_1(client):
    """The #1142 example: saved from a 05/05/2025 whole-number file, later given 04/01/2025."""
    first_file = "When,Type,Coins,Dollars\n05/05/2025 10:00,Bought,1,1000\n"
    second_file = "When,Type,Coins,Dollars\n04/01/2025 10:00,Bought,1,1000\n"

    r_save = client.post(f"{URL}/mappings", json=UNSET_MAPPING)
    assert r_save.status_code == 200, r_save.text
    saved_id = r_save.json()["id"]

    # First file doesn't depend on day_first or decimal_comma: reads cleanly.
    r1 = _preview(client, first_file, mapping_id=saved_id)
    assert r1.status_code == 200, r1.text
    assert len(r1.json()["proposals"]) == 1
    assert r1.json()["proposals"][0]["date"].startswith("2025-05-05T10:00:00")

    # Second file has 04/01/2025: refused (422), never silently read as 1 April.
    r2 = _preview(client, second_file, mapping_id=saved_id)
    assert r2.status_code == 422, r2.text
    assert r2.json()["detail"] == DATES_REFUSAL

    # Same refusal when sent inline as an unsaved mapping with day_first=None.
    r2_inline = _preview(client, second_file, mapping=json.dumps(UNSET_MAPPING))
    assert r2_inline.status_code == 422, r2_inline.text
    assert r2_inline.json()["detail"] == DATES_REFUSAL

    # Once answered day_first=True, it reads 4 January; answered False, 1 April.
    r_day = _preview(client, second_file, mapping=json.dumps({**UNSET_MAPPING, "day_first": True}))
    assert r_day.status_code == 200, r_day.text
    assert r_day.json()["proposals"][0]["date"].startswith("2025-01-04T10:00:00")

    r_month = _preview(client, second_file, mapping=json.dumps({**UNSET_MAPPING, "day_first": False}))
    assert r_month.status_code == 200, r_month.text
    assert r_month.json()["proposals"][0]["date"].startswith("2025-04-01T10:00:00")


def test_unset_saved_mapping_refuses_ambiguous_or_disagreeing_numbers(client):
    r_save = client.post(f"{URL}/mappings", json=UNSET_MAPPING)
    assert r_save.status_code == 200, r_save.text
    saved_id = r_save.json()["id"]

    # "1,000" is 1000 in point notation or 1 in comma notation.
    ambiguous = 'When,Type,Coins,Dollars\n2025-05-05 10:00,Bought,1,"1,000"\n'
    r = _preview(client, ambiguous, mapping_id=saved_id)
    assert r.status_code == 422, r.text
    assert r.json()["detail"] == NUMBERS_REFUSAL

    # Per-column rule (matches exchangeMapping.ts said()): Coins is "point", Dollars is "unclear" -> still refused!
    mixed_unclear = 'When,Type,Coins,Dollars\n2025-05-05 10:00,Bought,0.01,"1,000"\n'
    r_mixed = _preview(client, mixed_unclear, mapping_id=saved_id)
    assert r_mixed.status_code == 422, r_mixed.text
    assert r_mixed.json()["detail"] == NUMBERS_REFUSAL

    # Columns disagree: Coins is "point", Dollars is "comma" -> refused!
    disagree = 'When,Type,Coins,Dollars\n2025-05-05 10:00,Bought,0.01,"1.000,50"\n'
    r_disagree = _preview(client, disagree, mapping_id=saved_id)
    assert r_disagree.status_code == 422, r_disagree.text
    assert r_disagree.json()["detail"] == NUMBERS_REFUSAL

    # Same column disagrees across rows: "0.01" vs "0,005" -> refused!
    row_disagree = 'When,Type,Coins,Dollars\n2025-05-05 10:00,Bought,0.01,1000\n2025-05-06 10:00,Bought,"0,005",500\n'
    r_row_disagree = _preview(client, row_disagree, mapping_id=saved_id)
    assert r_row_disagree.status_code == 422, r_row_disagree.text
    assert r_row_disagree.json()["detail"] == NUMBERS_REFUSAL

    # Unambiguous comma-decimal "0,005" alone is read as 0.005 BTC (never 5 BTC).
    comma_btc = 'When,Type,Coins,Dollars\n2025-05-05 10:00,Bought,"0,005",500\n'
    r_comma = _preview(client, comma_btc, mapping_id=saved_id)
    assert r_comma.status_code == 200, r_comma.text
    assert r_comma.json()["proposals"][0]["amount"] == "0.00500000"

    # Ambiguous BTC cells ("1,000" or "1.000") are also refused rather than guessed.
    for btc_cell in ('"1,000"', "1.000"):
        r_btc = _preview(client, f"When,Type,Coins,Dollars\n2025-05-05 10:00,Bought,{btc_cell},1000\n", mapping_id=saved_id)
        assert r_btc.status_code == 422, r_btc.text
        assert r_btc.json()["detail"] == NUMBERS_REFUSAL


def test_unset_mapping_checks_fee_and_separate_time_columns(client):
    with_extras = {
        **UNSET_MAPPING,
        "name": "With Fee And Time",
        "columns": {**BASE_MAPPING["columns"], "time": "Clock", "fee": "Charge", "fee_btc": "Miner"},
        "kinds": {"Bought": "buy", "Withdrew": "send"},
    }
    saved_id = client.post(f"{URL}/mappings", json=with_extras).json()["id"]

    # Ambiguous fee column triggers 422 even when Coins and Dollars are whole numbers.
    ambig_fee = 'When,Clock,Type,Coins,Dollars,Charge,Miner\n2025-05-05,10:00,Bought,1,1000,"1,000",\n'
    r_fee = _preview(client, ambig_fee, mapping_id=saved_id)
    assert r_fee.status_code == 422 and r_fee.json()["detail"] == NUMBERS_REFUSAL

    # Ambiguous fee_btc column also triggers 422.
    ambig_fee_btc = 'When,Clock,Type,Coins,Dollars,Charge,Miner\n2025-05-05,10:00,Withdrew,1,,,1.000\n'
    r_fee_btc = _preview(client, ambig_fee_btc, mapping_id=saved_id)
    assert r_fee_btc.status_code == 422 and r_fee_btc.json()["detail"] == NUMBERS_REFUSAL

    # Fee column settling comma decimals is used when Coins/Dollars are whole numbers.
    settled_fee = 'When,Clock,Type,Coins,Dollars,Charge,Miner\n2025-05-05,10:00,Bought,1,1000,"10,50",\n'
    r_settled_fee = _preview(client, settled_fee, mapping_id=saved_id)
    assert r_settled_fee.status_code == 200, r_settled_fee.text
    assert r_settled_fee.json()["proposals"][0]["fee_amount"] == "10.50"

    # Separate Date + Time columns: ambiguous slashed date refused, settled day-first date accepted.
    ambig_split = "When,Clock,Type,Coins,Dollars,Charge,Miner\n04/01/2025,10:00,Bought,1,1000,,\n"
    r_split_422 = _preview(client, ambig_split, mapping_id=saved_id)
    assert r_split_422.status_code == 422 and r_split_422.json()["detail"] == DATES_REFUSAL

    settled_split = "When,Clock,Type,Coins,Dollars,Charge,Miner\n13/04/2025,10:00,Bought,1,1000,,\n"
    r_split_ok = _preview(client, settled_split, mapping_id=saved_id)
    assert r_split_ok.status_code == 200, r_split_ok.text
    assert r_split_ok.json()["proposals"][0]["date"].startswith("2025-04-13T10:00:00")


def test_malformed_wide_rows_never_settle_or_block_format_inference(client):
    """Shifted cells in a TOO_MANY_FIELDS row must not settle dates for valid rows or mask TOO_MANY_FIELDS."""
    saved_id = client.post(f"{URL}/mappings", json=UNSET_MAPPING).json()["id"]

    # Repro 1a: row 3 has an extra field whose shifted text is a valid day-first timestamp ("13/04/2025 10:00").
    # It must NOT settle day_first=True for valid row 2 ("04/01/2025 10:00").
    shifted_day = (
        "Note,When,Type,Coins,Dollars\n"
        "ok,04/01/2025 10:00,Bought,1,1000\n"
        "Buy,13/04/2025 10:00,2025-04-02 10:00,Bought,1,1000\n"
    )
    cols = client.post(
        f"{URL}/columns",
        files={"file": ("wide.csv", io.BytesIO(shifted_day.encode()), "text/csv")},
    )
    assert cols.status_code == 200, cols.text
    assert cols.json()["date_orders"] == {"When": "unclear"}
    r_1a = _preview(client, shifted_day, mapping_id=saved_id)
    assert r_1a.status_code == 422 and r_1a.json()["detail"] == DATES_REFUSAL

    # Repro 1b: valid row 2 is ISO, wide row 3 has a shifted ambiguous timestamp ("04/01/2025 10:00").
    # It must NOT raise 422; instead _read_rows reports TOO_MANY_FIELDS.
    shifted_ambig = (
        "Note,When,Type,Coins,Dollars\n"
        "ok,2025-04-01 10:00,Bought,1,1000\n"
        "Buy,04/01/2025 10:00,2025-04-02 10:00,Bought,1,1000\n"
    )
    cols_b = client.post(
        f"{URL}/columns",
        files={"file": ("wide2.csv", io.BytesIO(shifted_ambig.encode()), "text/csv")},
    )
    assert cols_b.status_code == 200, cols_b.text
    assert cols_b.json()["date_orders"] == {}
    r_1b = _preview(client, shifted_ambig, mapping_id=saved_id)
    assert r_1b.status_code == 200, r_1b.text
    assert any(e["message"] == TOO_MANY_FIELDS for e in r_1b.json()["errors"])


def test_unset_saved_mapping_refuses_when_both_numbers_and_dates_are_ambiguous(client):
    r_save = client.post(f"{URL}/mappings", json=UNSET_MAPPING)
    assert r_save.status_code == 200, r_save.text
    saved_id = r_save.json()["id"]

    both = 'When,Type,Coins,Dollars\n04/01/2025 10:00,Bought,1,"1,000"\n'
    r = _preview(client, both, mapping_id=saved_id)
    assert r.status_code == 422, r.text
    assert r.json()["detail"] == FORMATS_REFUSAL


def test_unset_saved_mapping_uses_formats_the_file_itself_settles(client):
    r_save = client.post(f"{URL}/mappings", json=UNSET_MAPPING)
    assert r_save.status_code == 200, r_save.text
    saved_id = r_save.json()["id"]

    # Row 2 settles day-first (25/04/2025); row 3 (04/01/2025) is read as 4 January.
    # Comma decimals settled by both columns (0,01 and 1.000,50).
    settled = (
        "When,Type,Coins,Dollars\n"
        '25/04/2025 10:00,Bought,"0,01","1.000,50"\n'
        '04/01/2025 10:00,Bought,"0,02","2.000,00"\n'
    )
    r = _preview(client, settled, mapping_id=saved_id)
    assert r.status_code == 200, r.text
    proposals = r.json()["proposals"]
    assert [p["date"][:10] for p in proposals] == ["2025-04-25", "2025-01-04"]
    assert [p["cost_basis_usd"] for p in proposals] == ["1000.50", "2000.00"]

    # Repeated header rows don't interfere, and an empty data file still gives NO_ROWS (not 422).
    with_repeat = (
        "When,Type,Coins,Dollars\n"
        '25/04/2025 10:00,Bought,"0,01","1.000,50"\n'
        "When,Type,Coins,Dollars\n"
        '04/01/2025 10:00,Bought,"0,02","2.000,00"\n'
    )
    r_rep = _preview(client, with_repeat, mapping_id=saved_id)
    assert r_rep.status_code == 200, r_rep.text
    assert [p["date"][:10] for p in r_rep.json()["proposals"]] == ["2025-04-25", "2025-01-04"]

    empty = "When,Type,Coins,Dollars\n"
    r_empty = _preview(client, empty, mapping_id=saved_id)
    assert r_empty.status_code == 200, r_empty.text
    assert any("No data rows" in e["message"] for e in r_empty.json()["errors"])


def test_unset_mapping_ignores_ambiguous_values_in_unmatched_columns_and_after_another_header(client):
    r_save = client.post(f"{URL}/mappings", json=UNSET_MAPPING)
    assert r_save.status_code == 200, r_save.text
    saved_id = r_save.json()["id"]

    # Unmatched columns ("Other Date", "Memo") with ambiguous values never trigger 422.
    unmatched = (
        "When,Type,Coins,Dollars,Other Date,Memo\n"
        '2025-05-05 10:00,Bought,1,1000,04/01/2025,"1,000"\n'
    )
    r = _preview(client, unmatched, mapping_id=saved_id)
    assert r.status_code == 200, r.text
    assert len(r.json()["proposals"]) == 1

    # Rows after another header (with different column order) stop before format inference,
    # so the file gets its normal another-header error instead of a false 422.
    other_header = (
        "When,Type,Coins,Dollars\n"
        "2025-05-05 10:00,Bought,1,1000\n"
        "Dollars,When,Type,Coins\n"
        '1000,04/01/2025 10:00,Bought,"1,000"\n'
    )
    r_other = _preview(client, other_header, mapping_id=saved_id)
    assert r_other.status_code == 200, r_other.text
    assert any("names other columns" in e["message"] for e in r_other.json()["errors"])


def test_explicit_true_or_false_mappings_keep_reading_by_their_stored_answers(client):
    explicit_false = client.post(
        f"{URL}/mappings",
        json={**BASE_MAPPING, "name": "Point Month", "decimal_comma": False, "day_first": False},
    ).json()["id"]
    explicit_true = client.post(
        f"{URL}/mappings",
        json={**BASE_MAPPING, "name": "Comma Day", "decimal_comma": True, "day_first": True},
    ).json()["id"]
    r_one_save = client.post(
        f"{URL}/mappings",
        json={**BASE_MAPPING, "name": "Point Unset Date", "decimal_comma": False, "day_first": None},
    )
    assert r_one_save.status_code == 200, r_one_save.text
    one_set = r_one_save.json()["id"]

    both = 'When,Type,Coins,Dollars\n04/01/2025 10:00,Bought,1,"1,000"\n'
    r_false = _preview(client, both, mapping_id=explicit_false)
    assert r_false.status_code == 200, r_false.text
    assert r_false.json()["proposals"][0]["date"].startswith("2025-04-01T10:00:00")
    assert r_false.json()["proposals"][0]["cost_basis_usd"] == "1000.00"

    r_true = _preview(client, both, mapping_id=explicit_true)
    assert r_true.status_code == 200, r_true.text
    assert r_true.json()["proposals"][0]["date"].startswith("2025-01-04T10:00:00")
    assert r_true.json()["proposals"][0]["cost_basis_usd"] == "1.00"

    # One answered (decimal_comma=False), one unset (day_first=None): refuses only on dates!
    r_one = _preview(client, both, mapping_id=one_set)
    assert r_one.status_code == 422, r_one.text
    assert r_one.json()["detail"] == DATES_REFUSAL

    # And when the date is unambiguous, decimal_comma=False reads "1,000" as 1000.00.
    iso_ambig_num = 'When,Type,Coins,Dollars\n2025-05-05 10:00,Bought,1,"1,000"\n'
    r_one_ok = _preview(client, iso_ambig_num, mapping_id=one_set)
    assert r_one_ok.status_code == 200, r_one_ok.text
    assert r_one_ok.json()["proposals"][0]["cost_basis_usd"] == "1000.00"


    # Symmetric half-set: decimal_comma=None, day_first=False -> refuses only on numbers!
    other_half = client.post(
        f"{URL}/mappings",
        json={**BASE_MAPPING, "name": "Unset Num Month", "decimal_comma": None, "day_first": False},
    ).json()["id"]
    r_other_half = _preview(client, both, mapping_id=other_half)
    assert r_other_half.status_code == 422 and r_other_half.json()["detail"] == NUMBERS_REFUSAL

    # PUT updates an unset mapping to partially or fully answered, preserving null where untouched.
    put_id = client.post(f"{URL}/mappings", json={**UNSET_MAPPING, "name": "Editable"}).json()["id"]
    r_put1 = client.put(f"{URL}/mappings/{put_id}", json={**UNSET_MAPPING, "name": "Editable", "day_first": True})
    assert r_put1.status_code == 200, r_put1.text
    assert (r_put1.json()["mapping"]["decimal_comma"], r_put1.json()["mapping"]["day_first"]) == (None, True)
    r_put2 = client.put(
        f"{URL}/mappings/{put_id}",
        json={**UNSET_MAPPING, "name": "Editable", "decimal_comma": False, "day_first": True},
    )
    assert r_put2.status_code == 200, r_put2.text
    assert (r_put2.json()["mapping"]["decimal_comma"], r_put2.json()["mapping"]["day_first"]) == (False, True)


def test_backup_and_restore_into_clean_install_preserves_null_formats(live, tmp_path):  # noqa: F811
    """Fast path in kept_by_restore (no local mappings yet): backup's null and boolean mappings survive intact."""
    stored = json.dumps({
        "last_id": 2,
        "mappings": {
            "own-1": {**BASE_MAPPING, "name": "Clean Unset", "decimal_comma": None, "day_first": None},
            "own-2": {**BASE_MAPPING, "name": "Clean Explicit", "decimal_comma": False, "day_first": True},
        },
    })
    blob, _ = _backup(tmp_path, f"INSERT INTO app_settings (key, value) VALUES ('import_mappings', '{stored}')")
    r_restore = _restore(live.client, blob)
    assert r_restore.status_code == 200, r_restore.text

    browser = TestClient(app)
    assert browser.post("/api/login", json=OWNER).status_code == 200
    by_name = {m["name"]: m["mapping"] for m in browser.get(f"{URL}/mappings").json()["mappings"] if not m["ready_made"]}
    assert (by_name["Clean Unset"]["decimal_comma"], by_name["Clean Unset"]["day_first"]) == (None, None)
    assert (by_name["Clean Explicit"]["decimal_comma"], by_name["Clean Explicit"]["day_first"]) == (False, True)


def test_backup_and_restore_preserves_null_and_explicit_boolean_mappings(live, tmp_path):  # noqa: F811
    """Restoring a 2.0 backup carrying both 2.0.4 explicit-false and 2.0.5 null mappings,
    and restoring a real 1.x ledger backup, both preserve every null and boolean state."""
    r_null = live.client.post(f"{URL}/mappings", json={**UNSET_MAPPING, "name": "Saved Here Unset"})
    r_explicit = live.client.post(
        f"{URL}/mappings",
        json={**BASE_MAPPING, "name": "Saved Here Explicit", "decimal_comma": False, "day_first": True},
    )
    assert r_null.status_code == 200 and r_explicit.status_code == 200

    # First: restore a real 1.x ledger backup (no import_mappings row in backup).
    r_1x = _restore(live.client, _sealed(REFERENCE_1X.read_bytes()))
    assert r_1x.status_code == 200, r_1x.text
    browser_1x = TestClient(app)
    assert browser_1x.post("/api/login", json=OWNER).status_code == 200
    after_1x = {m["name"]: m["mapping"] for m in browser_1x.get(f"{URL}/mappings").json()["mappings"] if not m["ready_made"]}
    assert (after_1x["Saved Here Unset"]["decimal_comma"], after_1x["Saved Here Unset"]["day_first"]) == (None, None)
    assert (after_1x["Saved Here Explicit"]["decimal_comma"], after_1x["Saved Here Explicit"]["day_first"]) == (False, True)

    # Second: restore a 2.0 backup carrying a 2.0.4-style mapping (false/false) and a 2.0.5-style mapping (null/false).
    stored = json.dumps({
        "last_id": 5,
        "mappings": {
            "own-4": {**BASE_MAPPING, "name": "From 2.0.4 Backup", "decimal_comma": False, "day_first": False},
            "own-5": {**BASE_MAPPING, "name": "From 2.0.5 Backup", "decimal_comma": None, "day_first": False},
        },
    })
    blob, _ = _backup(tmp_path, f"INSERT INTO app_settings (key, value) VALUES ('import_mappings', '{stored}')")
    r_restore = _restore(browser_1x, blob)
    assert r_restore.status_code == 200, r_restore.text

    browser = TestClient(app)
    assert browser.post("/api/login", json=OWNER).status_code == 200
    by_name = {m["name"]: m["mapping"] for m in browser.get(f"{URL}/mappings").json()["mappings"] if not m["ready_made"]}

    assert (by_name["Saved Here Unset"]["decimal_comma"], by_name["Saved Here Unset"]["day_first"]) == (None, None)
    assert (by_name["Saved Here Explicit"]["decimal_comma"], by_name["Saved Here Explicit"]["day_first"]) == (False, True)
    assert (by_name["From 2.0.4 Backup"]["decimal_comma"], by_name["From 2.0.4 Backup"]["day_first"]) == (False, False)
    assert (by_name["From 2.0.5 Backup"]["decimal_comma"], by_name["From 2.0.5 Backup"]["day_first"]) == (None, False)
