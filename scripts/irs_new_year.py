#!/usr/bin/env python3
"""
Add (or check) a tax year's IRS Form 8949 + Schedule D templates.

    python scripts/irs_new_year.py 2026            # download from irs.gov, verify, install
    python scripts/irs_new_year.py 2026 --check    # verify an already-installed year
    python scripts/irs_new_year.py 2026 --from-dir ~/Downloads   # use PDFs you downloaded
    python scripts/irs_new_year.py --watch         # is a new final form out yet? (exit 1 if so)
    python scripts/irs_new_year.py --due due.json  # CI: the yearly steps irs.gov calls for (an issue each)
    python scripts/irs_new_year.py --draft         # preview: check the IRS DRAFT forms now
    python scripts/irs_new_year.py --draft --ship  # ...and ship them as the app's preview of that year

What it verifies (the things that silently break printed forms):
  1. It's the FINAL form for that year, not a draft or another year.
  2. Every field name the app writes (rows and line 2 totals) exists in the
     new template, the line 2 totals sit under their columns below the last
     row, and the checkbox order matches the boxes printed on the form.
  3. Field-name differences vs the previous year, so you know whether
     get_8949_field_config needs a new branch.
Then it runs backend/tests/test_irs_templates.py. Installing a year's final
forms removes that year's shipped draft (backend/assets/irs_templates/drafts/).

If everything matches, the last manual step is adding the year to
"verified_years" in backend/services/reports/form_8949.py (the tests
refuse to pass until you do — that's deliberate: a human looks once a year).
Full procedure: docs/IRS_ANNUAL_FORM_UPDATE.md
"""

from __future__ import annotations

import argparse
import json
import logging
import re
import shutil
import subprocess
import sys
import tempfile
import urllib.error
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
TEMPLATES = ROOT / "backend" / "assets" / "irs_templates"
FORMS = {"f8949.pdf": "8949", "f1040sd.pdf": "Schedule D"}
URLS = [
    "https://www.irs.gov/pub/irs-prior/{stem}--{year}.pdf",  # archive: unambiguous year
    "https://www.irs.gov/pub/irs-pdf/{stem}.pdf",            # current filing season
]

from pypdf import PdfReader  # noqa: E402

# Shared with the server's test-only draft forms; this module opens no database
from backend.services.reports.draft_forms import (  # noqa: E402
    DRAFT_MARK, DRAFT_URL, first_form_page, has_phrase, printed_boxes, printed_year as form_year,
)


def say(ok: bool, msg: str) -> bool:
    print(f"  {'✓' if ok else '✗'} {msg}")
    return ok


_DRAFT_PATTERNS = (
    # Match word-split "DR AFT" (pypdf 7.x, #1063) without matching words like OVERDRAFT.
    re.compile(r"\bD\s*R\s*A\s*F\s*T\b"),
    # Also match the IRS draft stamps if pypdf joins DRAFT to its neighbouring word (#1175).
    re.compile(r"\bD\s*R\s*A\s*F\s*T\s*A\s*S\s*O\s*F\b"),
    re.compile(r"\bO\s*N\s*L\s*Y\s*D\s*R\s*A\s*F\s*T\b"),
)


def is_draft(path: Path) -> bool:
    text = "\n".join((p.extract_text() or "") for p in PdfReader(str(path)).pages[:2])
    return any(p.search(text) for p in _DRAFT_PATTERNS) or has_phrase(text, DRAFT_MARK) or "irs-dft" in str(path)


def download(year: int, dest: Path) -> bool:
    ok = True
    for name in FORMS:
        stem = name[:-4]
        for url in URLS:
            url = url.format(stem=stem, year=year)
            try:
                with urllib.request.urlopen(url, timeout=60) as r, open(dest / name, "wb") as f:
                    f.write(r.read())
            except Exception as e:
                note_unreachable(url, e)
                continue
            if form_year(dest / name) == year:
                print(f"  ✓ {name} from {url}")
                break
        else:
            ok = say(False, f"no final {year} {name} on irs.gov yet")
    return ok


def field_names(path: Path) -> set[str]:
    return set((PdfReader(str(path)).get_fields() or {}).keys())


def widget_rects(path: Path) -> dict[str, list[float]]:
    """Full field name -> widget rectangle [x1, y1, x2, y2]."""
    rects = {}
    for page in PdfReader(str(path)).pages:
        for annot in page.get("/Annots", []):
            widget = annot.get_object()
            if widget.get("/Subtype") != "/Widget":
                continue
            names, node = [], widget
            while node is not None:
                if "/T" in node:
                    names.append(str(node["/T"]))
                parent = node.get("/Parent")
                node = parent.get_object() if parent is not None else None
            rects[".".join(reversed(names))] = [float(v) for v in widget["/Rect"]]
    return rects


def verify(year: int, folder: Path, draft: bool = False) -> bool:
    forms_ok = _check_forms(year, folder, draft)
    if forms_ok is None:
        return False
    rows = _sample_rows(year)
    ok = forms_ok
    ok &= _check_8949_fields(year, folder, rows)
    ok &= _check_line2_positions(year, folder, rows)
    ok &= _check_printed_boxes(year, folder)
    ok &= _check_schedule_d(year, folder)
    _report_field_changes(year, folder, draft)
    return ok


def _check_forms(year: int, folder: Path, draft: bool) -> bool | None:
    """Each form is there, the year's revision, and final unless `draft`;
    None when one is missing (nothing else can be checked)."""
    ok = True
    for name, label in FORMS.items():
        path = folder / name
        if not say(path.exists(), f"{label} template present ({name})"):
            return None
        ok &= say(form_year(path) == year, f"{label} is the {year} revision (form says {form_year(path)})")
        if not draft:
            ok &= say(not is_draft(path), f"{label} is final, not a draft")
    return ok


def _sample_rows(year: int) -> dict:
    """A full page of short-term rows for Part I (page 1) and of long-term
    rows for Part II (page 2)."""
    # Imported here: the backend opens its database on import, which
    # --watch and --draft don't need.
    from decimal import Decimal

    from backend.services.reports.form_8949 import Form8949Row, _determine_box, get_8949_field_config

    per_page = get_8949_field_config(year)["rows_per_page"]
    return {
        page: [Form8949Row("0.01 BTC", "01/01/2020", f"06/01/{year}", Decimal(1), Decimal(1), Decimal(0), term,
                           _determine_box(term, False, year))] * per_page
        for page, term in ((1, "SHORT"), (2, "LONG"))
    }


def _check_8949_fields(year: int, folder: Path, rows: dict) -> bool:
    from backend.services.reports.form_8949 import map_8949_rows_to_field_data

    wanted = set(map_8949_rows_to_field_data(rows[1], 1, year)) | set(map_8949_rows_to_field_data(rows[2], 2, year))
    missing = sorted(wanted - field_names(folder / "f8949.pdf"))
    return say(not missing, f"8949: all {len(wanted)} field names the app writes exist"
               + (f" — MISSING {len(missing)}, e.g. {missing[:2]}" if missing else ""))


def _check_line2_positions(year: int, folder: Path, rows: dict) -> bool:
    """Line 2 "Totals": each field under its column (x of the last row's
    cell), below that row."""
    from backend.services.reports.form_8949 import (
        get_8949_field_config, line2_field_names, map_8949_rows_to_field_data,
    )

    rects, n = widget_rects(folder / "f8949.pdf"), get_8949_field_config(year)["rows_per_page"]
    ok = True
    for page in (1, 2):
        last = dict(zip("abcdefgh", [k for k in map_8949_rows_to_field_data(rows[page], page, year)
                                      if f".Row{n}[0]." in k]))
        wrong = [col for col, name in line2_field_names(page, year).items()
                 if name not in rects or last.get(col) not in rects
                 or abs(rects[name][0] - rects[last[col]][0]) >= 1 or rects[name][3] > rects[last[col]][1]]
        ok &= say(not wrong, f"Part {'I' if page == 1 else 'II'} line 2 totals fields sit under columns (d)-(h)"
                  + (f" — WRONG for {wrong}" if wrong else ""))
    return ok


def _check_printed_boxes(year: int, folder: Path) -> bool:
    """The boxes printed on each Part, in order, are the config's."""
    from backend.services.reports.form_8949 import get_8949_field_config

    config = get_8949_field_config(year)
    reader = PdfReader(str(folder / "f8949.pdf"))
    # IRS drafts open with a "the draft begins on the next page" cover sheet
    first = first_form_page(folder / "f8949.pdf")
    ok = True
    for page, key in ((first, "boxes_part1"), (first + 1, "boxes_part2")):
        printed = printed_boxes(reader.pages[page].extract_text())
        ok &= say(printed == config[key], f"Part {'I' if key == 'boxes_part1' else 'II'} boxes on form {printed} match config")
    return ok


def _check_schedule_d(year: int, folder: Path) -> bool:
    from decimal import Decimal

    from backend.services.reports.form_8949 import map_schedule_d_fields

    one = {"proceeds": Decimal(1), "cost": Decimal(1), "gain_loss": Decimal(0)}
    sd = map_schedule_d_fields({"lines": {ln: one for ln in ("1b", "2", "3", "8b", "9", "10")}}, year=year)
    sd_missing = sorted(set(sd) - field_names(folder / "f1040sd.pdf"))
    return say(not sd_missing, "Schedule D lines 1b, 2, 3, 8b, 9, 10 fields exist"
               + (f" — MISSING {sd_missing[:2]}" if sd_missing else ""))


def _report_field_changes(year: int, folder: Path, draft: bool) -> None:
    """How each form's field names differ from the latest installed year's
    (listed, for a draft)."""
    prev = [y for y in sorted(int(p.name) for p in TEMPLATES.iterdir() if p.name.isdigit()) if y < year]
    if not prev:
        return
    for name, label in FORMS.items():
        new = field_names(folder / name)
        before = field_names(TEMPLATES / str(prev[-1]) / name)
        added, removed = sorted(new - before), sorted(before - new)
        print(f"  • {label} field names vs {prev[-1]}: {len(added)} added, {len(removed)} removed"
              + (" (identical layout)" if not added and not removed else " — review the diff"))
        if draft:
            for tag, names in (("+", added), ("-", removed)):
                for n in names[:25]:
                    print(f"      {tag} {n}")


def newest_final() -> int:
    return max(int(p.name) for p in TEMPLATES.iterdir() if p.name.isdigit())


def fetch_draft(folder: Path) -> bool:
    """The IRS's current draft f8949.pdf and f1040sd.pdf into `folder`."""
    for name in FORMS:
        url = DRAFT_URL.format(stem=name[:-4])
        try:
            with urllib.request.urlopen(url, timeout=60) as r, open(folder / name, "wb") as f:
                f.write(r.read())
        except Exception as e:
            print(f"  ✗ couldn't download {url}: {e}")
            note_unreachable(url, e)
            return False
    return True


UNREACHABLE: list[str] = []  # irs.gov didn't answer (not a 404 or 410): --due fails


def note_unreachable(url: str, error: Exception) -> None:
    """A 404 or 410 means "not published (yet)"; anything else, a refusal
    (403), a server error or no answer, is a break the run must show."""
    if getattr(error, "code", None) not in (404, 410):
        UNREACHABLE.append(f"{url}: {error}")


def draft_check(ship: bool = False) -> int:
    """Run every check against the IRS's current DRAFT forms; with `ship`,
    put them in backend/assets/irs_templates/drafts/<year>/ when they pass,
    the app's preview of that year (services/reports/draft_forms.py)."""
    have = newest_final()
    with tempfile.TemporaryDirectory() as d:
        folder = Path(d)
        if not fetch_draft(folder):
            return 1 if ship else 0
        year = form_year(folder / "f8949.pdf")
        sd_year = form_year(folder / "f1040sd.pdf")
        print(f"IRS drafts on irs.gov: Form 8949 for {year}, Schedule D for {sd_year} (latest bundled: {have})")
        if not year or year <= have:
            print("No draft newer than the bundled forms; nothing to preview.")
            return 1 if ship else 0
        print(f"\nChecking the {year} DRAFT against the app (drafts can still change)")
        ok = verify(year, folder, draft=True)
        print(f"\n{'✓ The app already fits the draft.' if ok else '✗ Differences above need a config change when the final form ships.'}")
        if ship:
            return ship_draft(year, folder) if ok else 1
    return 0


def ship_draft(year: int, folder: Path) -> int:
    """The drafts in `folder` become the shipped preview of `year` (the only one)."""
    from backend.services.reports import draft_forms

    found = draft_forms.problems(year, folder)
    if found:
        print("✗ Not shipped: " + "; ".join(found))
        return 1
    shutil.rmtree(draft_forms.SHIPPED_DIR, ignore_errors=True)
    dest = draft_forms.SHIPPED_DIR / str(year)
    dest.mkdir(parents=True)
    for name in FORMS:
        shutil.copy(folder / name, dest / name)
    print(f"  ✓ shipped as the {year} preview: {dest.relative_to(ROOT)} (offered until BitcoinTX has the final {year} forms)")
    return 0


# A new year's forms follow the figures rule (AGENTS.md, "Reviews").
FORMS_RULE = ('It changes the tax forms, so it follows the figures rule (AGENTS.md, "Reviews"): '
              "the printed forms are checked (`test_printed_forms.py`, and a look at each new form). "
              "Adding a year moves no existing figure, so the lead merges it. If the new forms put existing "
              "data in a different box or line, that's a figure moved on purpose: the owner first OKs a "
              "plain-words before-and-after, never the code.")

FINAL_DUE = """irs.gov has the final {year} Form 8949 and Schedule D, and this version doesn't.

For the maintenance lead: `python scripts/irs_new_year.py {year}` (it checks every field the app fills, installs them and removes the {year} draft preview), then the rest of docs/IRS_ANNUAL_FORM_UPDATE.md. One pull request, then a release with the next patch version. """ + FORMS_RULE + """ The release waits for the owner's "merge", like every release.

Opened by the IRS forms watch (.github/workflows/irs-forms-watch.yml)."""

DRAFT_DUE = """irs.gov has {what} the IRS's draft {year} Form 8949 and Schedule D.

For the maintenance lead: `python scripts/irs_new_year.py --draft --ship` (it checks the draft against the app and ships it as the {year} preview, offered until BitcoinTX has the final {year} forms, marked DRAFT — DO NOT FILE). One pull request; it reaches users with the next release. """ + FORMS_RULE + """

Opened by the IRS forms watch (.github/workflows/irs-forms-watch.yml)."""


def due() -> list[dict]:
    """The yearly steps irs.gov calls for, each {"title", "body"}: final
    forms for the next year, or a draft newer than the shipped preview (a
    first draft of a year, or the IRS's revision of it)."""
    from backend.services.reports import draft_forms

    have, steps = newest_final(), []
    with tempfile.TemporaryDirectory() as d:
        final, draft = Path(d) / "final", Path(d) / "draft"
        final.mkdir()
        draft.mkdir()
        if download(have + 1, final) and all(not is_draft(final / n) for n in FORMS):
            steps.append({"title": f"IRS forms: add the final {have + 1} Form 8949 and Schedule D",
                          "body": FINAL_DUE.format(year=have + 1)})
        year = form_year(draft / "f8949.pdf") if fetch_draft(draft) else None
        shipped = draft_forms.SHIPPED_DIR / str(year)
        final_due = bool(steps)  # the final forms replace that year's draft anyway
        if year and year > have and not (final_due and year == have + 1) \
                and not all(_same(draft / n, shipped / n) for n in FORMS):
            revised = shipped.exists()
            steps.append({"title": f"IRS forms: ship the {year} draft as the preview"
                                   + (" (the IRS revised it)" if revised else ""),
                          "body": DRAFT_DUE.format(what="a new revision of" if revised else "published",
                                                   year=year)})
    return steps


def write_due(path: Path) -> int:
    """--due: the steps to `path`; 1 when irs.gov didn't answer, so the run fails."""
    path.write_text(json.dumps(due(), indent=1, ensure_ascii=False))
    if UNREACHABLE:
        print("✗ irs.gov didn't answer: " + "; ".join(UNREACHABLE))
    return 1 if UNREACHABLE else 0


def _same(a: Path, b: Path) -> bool:
    return b.is_file() and a.read_bytes() == b.read_bytes()


def watch() -> int:
    """For CI: exit 1 when irs.gov has a final form for a year we don't have."""
    have = newest_final()
    target = have + 1
    with tempfile.TemporaryDirectory() as d:
        if download(target, Path(d)) and all(not is_draft(Path(d) / n) for n in FORMS):
            print(f"\nFinal {target} IRS forms are out. Run: python scripts/irs_new_year.py {target}")
            return 1
    print(f"No final {target} forms yet (latest bundled: {have}).")
    return 0


def main() -> int:
    logging.disable(logging.CRITICAL)  # pypdf's font warnings; here, not at import (tests load this module)
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("year", type=int, nargs="?")
    ap.add_argument("--check", action="store_true", help="verify the installed templates only")
    ap.add_argument("--from-dir", type=Path, help="use f8949.pdf / f1040sd.pdf from this folder")
    ap.add_argument("--watch", action="store_true", help="fail if a new final year is available")
    ap.add_argument("--due", type=Path, metavar="FILE", help="CI: write the yearly steps irs.gov calls for, as JSON")
    ap.add_argument("--draft", action="store_true", help="preview: check the IRS draft forms (installs nothing)")
    ap.add_argument("--ship", action="store_true", help="with --draft: ship them as the app's preview of that year")
    a = ap.parse_args()
    if a.ship and not a.draft:
        ap.error("--ship goes with --draft")
    if a.watch:
        return watch()
    if a.due:
        return write_due(a.due)
    if a.draft:
        return draft_check(a.ship)
    if not a.year:
        ap.error("year is required")

    if a.check:
        print(f"Verifying installed {a.year} templates")
        if not verify(a.year, TEMPLATES / str(a.year)):
            return 1
    elif not install(a.year, a.from_dir):
        return 1
    return run_template_tests(a.year)


def install(year: int, from_dir: Path | None) -> bool:
    """Download (or copy) the year's templates, verify them and install them."""
    print(f"Getting {year} templates")
    with tempfile.TemporaryDirectory() as d:
        staging = Path(d)
        if from_dir:
            for name in FORMS:
                shutil.copy(from_dir.expanduser() / name, staging / name)
        elif not download(year, staging):
            return False
        print(f"\nVerifying {year}")
        if not verify(year, staging):
            print("\n✗ Not installed — see the ✗ lines above. If field names changed, follow docs/IRS_ANNUAL_FORM_UPDATE.md Step 4.")
            return False
        dest = TEMPLATES / str(year)
        dest.mkdir(parents=True, exist_ok=True)
        for name in FORMS:
            shutil.copy(staging / name, dest / name)
        print(f"  ✓ installed to {dest.relative_to(ROOT)}")
        draft = TEMPLATES / "drafts" / str(year)
        if draft.exists():
            shutil.rmtree(draft)
            print(f"  ✓ removed the {year} draft preview ({draft.relative_to(ROOT)})")
    return True


def run_template_tests(year: int) -> int:
    print("\nRunning template tests")
    r = subprocess.run([sys.executable, "-m", "pytest", "-q", "backend/tests/test_irs_templates.py",
                        "-k", str(year), "-p", "no:cacheprovider"], cwd=ROOT)
    if r.returncode != 0:
        print(f"\nIf the only failure is 'not verified for {year}': the layout matches. Add {year} to\n"
              f"\"verified_years\" in backend/services/reports/form_8949.py, rerun, commit.")
    return r.returncode


if __name__ == "__main__":
    sys.exit(main())
