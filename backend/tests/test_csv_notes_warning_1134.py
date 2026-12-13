"""
CSV import warns plainly when a file has text in the notes column (#1134).

BitcoinTX's own CSV import reads a `notes` column, but transactions have no
notes field in the database yet (#156), so notes are dropped on save. When any
row holds text in `notes`, the preview emits one file-level warning saying
BitcoinTX doesn't store notes so they aren't kept, while still allowing the
import. Files with no `notes` column or only blank/whitespace notes (such as
BitcoinTX's own CSV export) get no notes warning. The CSV Instructions PDF
says the same.
"""

import pytest
from pypdf import PdfReader

from backend.services import outbound
from backend.services.csv_import import generate_template_csv, parse_csv_file
from backend.tests.test_csv_instructions import SHIPPED

HEADER_WITH_NOTES = "date,type,amount,from_account,to_account,cost_basis_usd,notes"
HEADER_WITHOUT_NOTES = "date,type,amount,from_account,to_account,cost_basis_usd"
EXPECTED_WARNING = (
    "This file has text in the notes column: BitcoinTX doesn't store notes, "
    "so they aren't kept when the file imports."
)


def _parse(header: str, *rows: str):
    return parse_csv_file(("\n".join([header, *rows]) + "\n").encode())


def _upload(text: str):
    return {"file": ("import.csv", text.encode(), "text/csv")}


def test_single_row_with_notes_warns_once_and_can_still_import():
    r = _parse(HEADER_WITH_NOTES, "2024-01-02T10:00:00Z,Deposit,100,External,Bank,,initial funding")
    assert r.errors == [] and r.can_import is True and len(r.transactions) == 1
    assert [(w.row_number, w.column, w.severity, w.message) for w in r.warnings] == [
        (0, "notes", "warning", EXPECTED_WARNING),
    ]


def test_many_rows_with_notes_emit_only_one_file_warning():
    rows = [f"2024-01-{day:02d}T10:00:00Z,Deposit,100,External,Bank,,note {day}" for day in range(2, 12)]
    r = _parse(HEADER_WITH_NOTES, *rows)
    assert r.errors == [] and r.can_import is True and len(r.transactions) == 10
    assert [(w.row_number, w.column, w.message) for w in r.warnings] == [
        (0, "notes", EXPECTED_WARNING),
    ]


def test_mixed_case_notes_header_warns():
    r = _parse(
        "date,type,amount,from_account,to_account, Notes ",
        "2024-01-02T10:00:00Z,Deposit,100,External,Bank,salary",
    )
    assert r.errors == [] and r.can_import is True
    assert [(w.row_number, w.column, w.message) for w in r.warnings] == [
        (0, "notes", EXPECTED_WARNING),
    ]


def test_blank_or_whitespace_notes_produce_no_warning():
    r = _parse(
        HEADER_WITH_NOTES,
        "2024-01-02T10:00:00Z,Deposit,100,External,Bank,,",
        "2024-01-03T10:00:00Z,Deposit,200,External,Bank,,   ",
        "2024-01-04T10:00:00Z,Deposit,300,External,Bank,,\t \u00a0",
    )
    assert r.errors == [] and r.warnings == [] and r.can_import is True


def test_file_without_notes_column_produces_no_warning():
    r = _parse(HEADER_WITHOUT_NOTES, "2024-01-02T10:00:00Z,Deposit,100,External,Bank,")
    assert r.errors == [] and r.warnings == [] and r.can_import is True


def test_notes_warning_leads_row_warnings_so_preview_does_not_hide_it():
    # Seven rows in reverse order produce six order warnings (more than CsvImportPreview's 5-warning slice).
    rows = [
        f"2024-01-{day:02d}T10:00:00Z,Deposit,100,External,Bank,,keep me"
        for day in (10, 9, 8, 7, 6, 5, 4)
    ]
    r = _parse(HEADER_WITH_NOTES, *rows)
    assert r.errors == [] and len(r.warnings) == 7
    assert (r.warnings[0].row_number, r.warnings[0].column, r.warnings[0].message) == (
        0, "notes", EXPECTED_WARNING,
    )


def test_ambiguous_slash_date_leads_and_notes_warning_follows():
    r = _parse(
        HEADER_WITH_NOTES,
        "05/03/2024,Deposit,100,External,Bank,,some note",
    )
    assert r.errors == [] and len(r.warnings) == 2
    assert r.warnings[0].row_number == 0 and "date with slashes" in r.warnings[0].message
    assert (r.warnings[1].row_number, r.warnings[1].column, r.warnings[1].message) == (
        0, "notes", EXPECTED_WARNING,
    )


def test_template_csv_shows_notes_warning_and_has_no_errors():
    r = parse_csv_file(generate_template_csv().encode())
    assert r.errors == [] and r.can_import is True
    assert [(w.row_number, w.column, w.message) for w in r.warnings] == [
        (0, "notes", EXPECTED_WARNING),
    ]


@pytest.mark.usefixtures("emptied_ledger")
def test_preview_and_execute_api_warn_on_notes_and_still_import(auth_client):
    text = HEADER_WITH_NOTES + "\n2024-01-02T10:00:00Z,Deposit,100,External,Bank,,remember this\n"
    preview = auth_client.post("/api/import/preview", files=_upload(text))
    assert preview.status_code == 200, preview.text
    body = preview.json()
    assert body["can_import"] is True and body["errors"] == []
    assert body["warnings"] == [
        {"row_number": 0, "column": "notes", "message": EXPECTED_WARNING, "severity": "warning"},
    ]

    executed = auth_client.post("/api/import/execute", files=_upload(text))
    assert executed.status_code == 200 and executed.json()["imported_count"] == 1, executed.text


@pytest.mark.usefixtures("emptied_ledger")
def test_preview_keeps_notes_warning_when_unpriced_row_is_flagged(auth_client, monkeypatch):
    # Turn the price source off so flag_unpriced_rows turns the unpriced Income
    # deposit into a row error and drops its row-level price warning; the
    # file-level notes warning must stay intact.
    monkeypatch.setattr(outbound, "_current", outbound.NetworkSettings())
    text = (
        "date,type,amount,from_account,to_account,cost_basis_usd,source,notes\n"
        "2024-01-02T10:00:00Z,Deposit,0.1,External,Wallet,,Income,unpriced note\n"
    )
    preview = auth_client.post("/api/import/preview", files=_upload(text))
    assert preview.status_code == 200, preview.text
    body = preview.json()
    assert body["can_import"] is False and len(body["errors"]) == 1
    assert body["errors"][0]["message"].startswith("Needs the BTC price of")
    assert body["warnings"] == [
        {"row_number": 0, "column": "notes", "message": EXPECTED_WARNING, "severity": "warning"},
    ]


@pytest.mark.usefixtures("emptied_ledger")
def test_backup_export_round_trip_has_no_notes_warning(auth_client):
    created = auth_client.post("/api/transactions", json=dict(
        type="Deposit", timestamp="2024-01-02T10:00:00Z", from_account_id=99, to_account_id=1,
        amount="100", fee_amount="0", fee_currency="USD", source="N/A",
    ))
    assert created.status_code == 200, created.text
    exported = auth_client.get("/api/backup/csv").text
    assert auth_client.delete("/api/transactions/delete_all?confirm=DELETE").status_code == 204
    preview = auth_client.post("/api/import/preview", files=_upload(exported)).json()
    assert preview["errors"] == [] and preview["warnings"] == [] and preview["can_import"] is True


def test_csv_instructions_pdf_says_notes_are_not_kept_and_preview_warns():
    guide = " ".join(" ".join(page.extract_text() for page in PdfReader(SHIPPED).pages).split())
    assert "BitcoinTX doesn't store notes, so they aren't kept when the file imports" in guide
    assert "the preview warns if any row has text here" in guide
    assert '"This file has text in the notes column: BitcoinTX doesn\'t store notes..." (a warning)' in guide
