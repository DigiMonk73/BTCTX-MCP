"""
backend/tests/test_forms_after_the_preview_1110.py

What BitcoinTX says for a year's IRS forms once the shipped preview of the
IRS's drafts has ended (1 January after the year, UTC) and this version
has no final forms for it (#1110): on every way to ask, that there are
none yet and that an update brings them, never a draft and never an error
without words. The day before, everything is still the draft's.

The clock is the tests' own (draft_forms.today, and "now" where the
reports and a save read it), never the computer's. The stand-in draft is
test_draft_forms.py's, so these run whichever draft ships; the last test
is the real shipped files'.
"""

import io
from datetime import date, datetime, timezone

import pytest
from pypdf import PdfReader

from backend.services.reports import draft_forms
from backend.tests.test_draft_forms import BUNDLED, REAL_SHIPPED, SHIPPED_YEARS, YEAR, _sale, make_draft

LAST_DAY, CUT_OFF = date(YEAR, 12, 31), date(YEAR + 1, 1, 1)
NO_FORMS_YET = f"BitcoinTX has no IRS forms for {YEAR} yet, so it fills none: a newer BitcoinTX may have them."
OTHER_REPORTS = "The Complete Tax Report and Transaction History work for any year."
UPDATE = (f"Update BitcoinTX to get the final IRS forms for {YEAR} (the IRS usually publishes them in December or "
          f"January). {OTHER_REPORTS}")  # the Reports screen's own note (Reports.tsx)
THE_DRAFTS = f"The {YEAR} forms are the IRS's drafts, marked DRAFT — DO NOT FILE: file on the final forms, with the same figures."


@pytest.fixture
def on(auth_client, tmp_path, monkeypatch):
    """A sale in YEAR and a shipped preview of YEAR's forms; `on(day)` sets
    the day and returns the client."""
    make_draft(tmp_path / "shipped" / str(YEAR))
    monkeypatch.setattr(draft_forms, "SHIPPED_DIR", tmp_path / "shipped")
    set_day(monkeypatch, LAST_DAY)
    auth_client.delete("/api/transactions/delete_all?confirm=DELETE")
    for tx in _sale(YEAR):
        assert auth_client.post("/api/transactions", json=tx).status_code == 200

    def day(when: date):
        set_day(monkeypatch, when)
        return auth_client

    yield day
    auth_client.delete("/api/transactions/delete_all?confirm=DELETE")


def set_day(monkeypatch, day: date) -> None:
    """`day`, noon UTC, wherever the preview, a report and a save ask the time."""
    moment = datetime(day.year, day.month, day.day, 12, tzinfo=timezone.utc)

    class Now(datetime):
        @classmethod
        def now(cls, tz=None):
            return moment.astimezone(tz) if tz else moment.replace(tzinfo=None)

    monkeypatch.setattr(draft_forms, "today", lambda: day)
    monkeypatch.setattr("backend.services.reports.reporting_core.datetime", Now)
    monkeypatch.setattr("backend.services.transaction.datetime", Now)


def forms(client, year: int = YEAR):
    return client.get("/api/reports/irs_reports", params={"year": year})


def pages(response) -> list[str]:
    return [p.extract_text() or "" for p in PdfReader(io.BytesIO(response.content)).pages]


def using_these_forms(client, year: int = YEAR) -> str:
    """The Complete Tax Report's "Using these forms" page, through the route."""
    r = client.get("/api/reports/complete_tax_report", params={"year": year})
    assert r.status_code == 200, r.text
    text = "\n".join(pages(r))
    return " ".join(text[text.rindex("6. Using these forms"):text.rindex("7. Notes")].split())


def test_the_day_before_everything_is_the_drafts(on):
    client = on(LAST_DAY)
    years = client.get("/api/reports/years").json()
    assert (years["form_years"], years["draft_years"]) == (BUNDLED + [YEAR], [YEAR])
    printed = pages(forms(client))
    assert printed and all(draft_forms.DRAFT_MARK in page for page in printed)
    text = using_these_forms(client)
    assert THE_DRAFTS in text and NO_FORMS_YET not in text


def test_from_the_cut_off_the_year_has_no_forms_and_no_draft(on):
    client = on(CUT_OFF)
    years = client.get("/api/reports/years").json()
    assert (years["form_years"], years["draft_years"]) == (BUNDLED, [])
    r = forms(client)
    assert r.status_code == 400 and r.headers["content-type"] == "application/json"
    assert draft_forms.template_path(YEAR, "f8949.pdf", BUNDLED) is None


def test_asked_for_anyway_the_forms_are_refused_in_the_screens_words(on):
    """A page left open over the cut-off, or a year list that didn't load,
    still asks: the screen shows this answer as it is."""
    assert forms(on(CUT_OFF)).json() == {"detail": UPDATE}


def test_a_year_before_bitcointxs_forms_is_refused_in_the_screens_words(on):
    older = min(BUNDLED) - 1
    assert forms(on(CUT_OFF), older).json() == {
        "detail": f"IRS forms for {older} aren't in this version of BitcoinTX yet. {OTHER_REPORTS}"}


def test_a_form_gone_between_the_check_and_the_fill_is_refused_the_same(on):
    """The cut-off can pass between the route's two looks at the year."""
    from fastapi import HTTPException

    from backend.routers.reports import get_template_path

    on(CUT_OFF)
    with pytest.raises(HTTPException) as refused:
        get_template_path(YEAR, "f8949.pdf")
    assert (refused.value.status_code, refused.value.detail) == (400, UPDATE)


def test_the_complete_tax_report_is_still_made_and_says_so(on):
    """Its figures don't wait for the forms: it says there are none yet and
    how to fill Form 8949 by hand from its own list."""
    client = on(CUT_OFF)
    text = using_these_forms(client)
    assert NO_FORMS_YET in text and "Fill Form 8949 from section 2's list" in text
    assert "DRAFT" not in text and "Form 8949: every Bitcoin disposal" not in text


def test_a_year_with_final_forms_is_as_before(on):
    client = on(CUT_OFF)
    r = forms(client, max(BUNDLED))
    assert r.status_code == 200 and not any(draft_forms.DRAFT_MARK in page for page in pages(r))


@pytest.mark.parametrize("folder", SHIPPED_YEARS, ids=lambda p: p.name)
def test_the_shipped_preview_itself_ends(auth_client, monkeypatch, folder):
    """The real files: offered on 31 December, gone on 1 January."""
    year = int(folder.name)
    monkeypatch.setattr(draft_forms, "SHIPPED_DIR", REAL_SHIPPED)
    set_day(monkeypatch, date(year, 12, 31))
    assert auth_client.get("/api/reports/years").json()["draft_years"] == [year]
    set_day(monkeypatch, date(year + 1, 1, 1))
    assert auth_client.get("/api/reports/years").json()["draft_years"] == []
    assert forms(auth_client, year).status_code == 400
