"""
backend/tests/test_years_without_irs_forms_1110.py

What BitcoinTX says for a year it has no IRS forms for, neither final nor a
draft (#1110): a year before its forms, the year that has only begun, and
a year that is over while this version ships no draft of it. On every way
to ask it says there are none, and for a year still to come that a newer
BitcoinTX brings them: never "update" alone (the newest BitcoinTX may not
have them yet), never a version or a date, never an error without words.
The Complete Tax Report is made all the same.

A year with a shipped draft is test_drafts_after_the_year_1114.py's: its
draft stays until BitcoinTX has the final forms (#1114).

The clock is the tests' own (draft_forms.today, and "now" where a report
and a save read it), never the computer's. No draft ships in these tests
(conftest.py's empty folders).
"""

import io
import re
from datetime import date, datetime, timezone
from pathlib import Path

import pytest
from fastapi import HTTPException
from pypdf import PdfReader

from backend.routers.reports import get_template_path, no_forms
from backend.services.reports import draft_forms
from backend.tests.test_draft_forms import BUNDLED, YEAR, _sale

IRS_FORMS_TS = Path(__file__).resolve().parents[2] / "frontend" / "src" / "utils" / "irsForms.ts"
LAST_DAY, NEW_YEAR = date(YEAR, 12, 31), date(YEAR + 1, 1, 1)
NO_FORMS_YET = f"BitcoinTX has no IRS forms for {YEAR} yet, so it fills none: a newer BitcoinTX may have them."
OTHERS = "The Complete Tax Report and Transaction History work for any year."
# The Reports screen's own notes (frontend/src/utils/irsForms.ts): the screen shows a refusal as it is
A_NEWER_ONE = ("BitcoinTX has no IRS forms for {year} yet. A newer BitcoinTX brings the final ones once the IRS has "
               f"published them (usually in December or January): update when one is offered. {OTHERS}")
AT_THE_YEARS_END = ("BitcoinTX has no IRS forms for {year} yet. The IRS publishes them around the end of that year "
                    f"(usually in December or January), and a newer BitcoinTX brings them then. {OTHERS}")
NONE = f"BitcoinTX has no IRS forms for {{year}}. {OTHERS}"


@pytest.fixture
def on(auth_client, monkeypatch):
    """A sale in YEAR, which has no forms here; `on(day)` sets the day and
    returns the client."""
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
    """`day`, noon UTC, wherever a year's forms, a report and a save ask the time."""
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


def test_a_year_that_is_over_is_told_a_newer_bitcointx_brings_its_forms(on):
    """Never "update" alone: the newest BitcoinTX may not have the final forms yet."""
    client = on(NEW_YEAR)
    years = client.get("/api/reports/years").json()
    assert (years["form_years"], years["draft_years"]) == (BUNDLED, [])
    r = forms(client)
    assert r.headers["content-type"] == "application/json"
    assert (r.status_code, r.json()) == (400, {"detail": A_NEWER_ONE.format(year=YEAR)})


def test_the_year_that_has_only_begun_is_told_when_its_forms_come(on):
    client = on(NEW_YEAR)
    for year in (YEAR + 1, YEAR + 2):
        r = forms(client, year)
        assert (r.status_code, r.json()) == (400, {"detail": AT_THE_YEARS_END.format(year=year)})
    for year in (YEAR, YEAR + 1):  # on 31 December YEAR is not over yet
        assert forms(on(LAST_DAY), year).json() == {"detail": AT_THE_YEARS_END.format(year=year)}


def test_a_year_before_bitcointxs_forms_has_none(on):
    older = min(BUNDLED) - 1
    r = forms(on(NEW_YEAR), older)
    assert (r.status_code, r.json()) == (400, {"detail": NONE.format(year=older)})


def test_no_refusal_lists_the_years_or_names_a_version_or_a_date(on):
    client = on(NEW_YEAR)
    for year in (min(BUNDLED) - 1, YEAR, YEAR + 1):
        said = forms(client, year).json()["detail"].replace(str(year), "")
        assert not re.search(r"[\[\]]|\d", said), said


def test_the_screen_has_the_same_three_sentences(on):
    """The screen's note and the refusal are written apart (irsForms.ts, no_forms) and change together."""
    on(NEW_YEAR)
    screen = re.sub(r"`\s*\+\s*`", "", IRS_FORMS_TS.read_text(encoding="utf-8"))
    assert f'const OTHERS = "{OTHERS}";' in screen
    for year in (min(BUNDLED) - 1, YEAR, YEAR + 1):
        sentence = no_forms(year).replace(str(year), "${year}").replace(OTHERS, "${OTHERS}")
        assert f"`{sentence}`" in screen, sentence


def test_a_form_gone_between_the_check_and_the_fill_is_refused_the_same(on):
    """A test install's draft can be taken out between the route's two looks at the year."""
    on(NEW_YEAR)
    with pytest.raises(HTTPException) as refused:
        get_template_path(YEAR, "f8949.pdf")
    assert (refused.value.status_code, refused.value.detail) == (400, A_NEWER_ONE.format(year=YEAR))


def test_the_complete_tax_report_is_still_made_and_says_so(on):
    """Its figures don't wait for the forms: it says there are none yet and
    how to fill Form 8949 by hand from its own list."""
    text = using_these_forms(on(NEW_YEAR))
    assert NO_FORMS_YET in text and "Fill Form 8949 from section 2's list" in text
    assert "DRAFT" not in text and "Form 8949: every Bitcoin disposal" not in text


def test_a_year_with_final_forms_is_as_before(on):
    r = forms(on(NEW_YEAR), max(BUNDLED))
    assert r.status_code == 200 and not any(draft_forms.has_phrase(page, draft_forms.DRAFT_MARK) for page in pages(r))
