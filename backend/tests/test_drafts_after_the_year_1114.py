"""
backend/tests/test_drafts_after_the_year_1114.py

The IRS's draft forms shipped with BitcoinTX stay offered until BitcoinTX
has that year's final forms, no longer only until 1 January after the year
(the owner's decision, 2026-12-03, #1114): a draft is still useful if the
final forms are late. So on both sides of the year's end the year is
offered as a draft, every page it prints says DRAFT — DO NOT FILE with the
same figures, and a year with final forms ignores its draft as before.
Once the year is over, the Complete Tax Report says the forms are still
drafts and that a newer BitcoinTX brings the final ones (the Reports
screen's words for it: reportsDraftAfterTheYear1114.test.tsx).

The clock is the tests' own, never the computer's. The drafts are the real
shipped files while this version ships the next year's, else
test_draft_forms.py's stand-in, so these run whichever draft ships.
"""

from datetime import date

import pytest

from backend.services.reports import draft_forms
from backend.tests.test_draft_forms import BUNDLED, REAL_SHIPPED, SHIPPED_YEARS, YEAR, _sale, make_draft
from backend.tests.test_years_without_irs_forms_1110 import forms, pages, set_day, using_these_forms

LAST_DAY, NEW_YEAR, MUCH_LATER = date(YEAR, 12, 31), date(YEAR + 1, 1, 1), date(YEAR + 3, 6, 1)
THE_DRAFTS = f"The {YEAR} forms are the IRS's drafts, marked DRAFT — DO NOT FILE: file on the final forms, with the same figures."
STILL_DRAFTS = (f"BitcoinTX has no final {YEAR} forms yet: a newer BitcoinTX brings them once the IRS has published "
                "them.")


@pytest.fixture
def on(auth_client, tmp_path, monkeypatch):
    """A sale in YEAR and the shipped draft of YEAR's forms; `on(day)` sets
    the day and returns the client."""
    if (REAL_SHIPPED / str(YEAR)).is_dir():
        monkeypatch.setattr(draft_forms, "SHIPPED_DIR", REAL_SHIPPED)
    else:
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


@pytest.mark.parametrize("day", [LAST_DAY, NEW_YEAR, MUCH_LATER])
def test_the_draft_year_is_offered_on_both_sides_of_the_years_end(on, day):
    years = on(day).get("/api/reports/years").json()
    assert (years["form_years"], years["draft_years"]) == (BUNDLED + [YEAR], [YEAR])


def test_every_printed_page_is_marked_on_both_sides_with_the_same_figures(on):
    before = pages(forms(on(LAST_DAY)))
    assert len(before) == 3 and all(draft_forms.has_phrase(page, draft_forms.DRAFT_MARK) for page in before)
    assert "4400.00" in before[0] and "800.00" in before[1]  # the sale, and Schedule D's line
    for day in (NEW_YEAR, MUCH_LATER):
        r = forms(on(day))
        assert r.status_code == 200, r.text
        assert pages(r) == before  # word for word: the mark, the sale, the totals


def test_no_page_printed_is_the_irs_cover_note_on_either_side(on):
    for day in (LAST_DAY, NEW_YEAR):
        assert not any(draft_forms.has_phrase(page, draft_forms.COVER_NOTE) for page in pages(forms(on(day))))


def test_the_complete_tax_report_says_they_are_still_drafts_once_the_year_is_over(on):
    during = using_these_forms(on(LAST_DAY))
    assert THE_DRAFTS in during and STILL_DRAFTS not in during
    for day in (NEW_YEAR, MUCH_LATER):
        after = using_these_forms(on(day))
        assert f"{THE_DRAFTS} {STILL_DRAFTS}" in after
        assert "so it fills none" not in after  # the year has forms: the drafts


def test_a_year_with_final_forms_ignores_a_shipped_draft_of_it(auth_client, tmp_path, monkeypatch):
    """As before, on both sides of the year's end: the yearly update replaces the draft."""
    newest = max(BUNDLED)
    make_draft(tmp_path / "shipped" / str(newest), year=newest)
    monkeypatch.setattr(draft_forms, "SHIPPED_DIR", tmp_path / "shipped")
    for day in (date(newest, 12, 31), date(newest + 1, 1, 1)):
        set_day(monkeypatch, day)
        years = auth_client.get("/api/reports/years").json()
        assert (years["form_years"], years["draft_years"]) == (BUNDLED, [])
        assert draft_forms.template_path(newest, "f8949.pdf", BUNDLED) is None


@pytest.mark.parametrize("folder", SHIPPED_YEARS, ids=lambda p: p.name)
def test_the_shipped_draft_itself_stays(auth_client, monkeypatch, folder):
    """The real files: offered on 31 December, on 1 January and years on."""
    year = int(folder.name)
    monkeypatch.setattr(draft_forms, "SHIPPED_DIR", REAL_SHIPPED)
    for day in (date(year, 12, 31), date(year + 1, 1, 1), date(year + 3, 6, 1)):
        set_day(monkeypatch, day)
        assert auth_client.get("/api/reports/years").json()["draft_years"] == [year]
        assert draft_forms.template_path(year, "f8949.pdf", BUNDLED) == str(folder / "f8949.pdf")
