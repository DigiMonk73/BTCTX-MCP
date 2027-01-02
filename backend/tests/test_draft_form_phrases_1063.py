"""
Draft-form and IRS-template phrase checks ignore whitespace so pypdf 7.x word
splits still match, while different phrases still fail (#1063).

Every test builds real PDFs (ReportLab pages, or cloned IRS templates with
their page contents replaced so all AcroForm widgets stay intact) and checks
both `backend/services/reports/draft_forms.py` and `scripts/irs_new_year.py`.
"""

import importlib.util
import io
from pathlib import Path

import pytest
from pypdf import PdfReader, PdfWriter
from pypdf.generic import DecodedStreamObject, DictionaryObject, NameObject
from reportlab.pdfgen import canvas

from backend.routers.reports import get_supported_years, get_template_path
from backend.services.reports import draft_forms
from backend.services.reports.form_8949 import get_8949_field_config

BUNDLED = get_supported_years()
YEAR = max(BUNDLED) + 1
SHIPPED_DIR = Path(draft_forms.__file__).resolve().parents[2] / "assets" / "irs_templates" / "drafts"


def _irs_new_year():
    spec = importlib.util.spec_from_file_location(
        "irs_new_year", Path(__file__).resolve().parents[2] / "scripts" / "irs_new_year.py"
    )
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def _page_with_lines(*lines: str):
    buf = io.BytesIO()
    c = canvas.Canvas(buf, pagesize=(612, 792))
    for i, line in enumerate(lines):
        c.drawString(20, 780 - 12 * i, line)
    c.save()
    return PdfReader(io.BytesIO(buf.getvalue())).pages[0]


def _write_pdf(path: Path, *pages_lines: tuple[str, ...]) -> Path:
    writer = PdfWriter()
    for lines in pages_lines:
        writer.add_page(_page_with_lines(*lines))
    with open(path, "wb") as f:
        writer.write(f)
    return path


def _write_raw_tj_pdf(path: Path, *pages_tj_lines: tuple[bytes, ...]) -> Path:
    """Build a minimal PDF whose text uses raw TJ positioning arrays so pypdf
    really splits or joins glyphs by position rather than typed spaces (#1175)."""
    writer = PdfWriter()
    for tj_lines in pages_tj_lines:
        page = writer.add_blank_page(width=612, height=792)
        font = DictionaryObject({
            NameObject("/Type"): NameObject("/Font"),
            NameObject("/Subtype"): NameObject("/Type1"),
            NameObject("/BaseFont"): NameObject("/Helvetica"),
            NameObject("/Encoding"): NameObject("/WinAnsiEncoding"),
        })
        page[NameObject("/Resources")] = DictionaryObject({
            NameObject("/Font"): DictionaryObject({NameObject("/F1"): writer._add_object(font)}),
        })
        ops = [b"BT /F1 12 Tf"]
        for idx, tj in enumerate(tj_lines):
            y = 740 - 20 * idx
            ops.append(f"1 0 0 1 72 {y} Tm ".encode("ascii") + tj + b" TJ")
        ops.append(b"ET")
        stream = DecodedStreamObject()
        stream.set_data(b"\n".join(ops))
        page[NameObject("/Contents")] = writer._add_object(stream)
    with open(path, "wb") as f:
        writer.write(f)
    return path


def _box_lines(boxes: list[str], term: str, *, split_first: bool = False) -> list[str]:
    if not split_first:
        return [f"({box}) {term}" for box in boxes]
    split_term = "Sh ort - te rm" if term == "Short-term" else "Lo ng - te rm"
    return [f"({boxes[0]}) {split_term}"] + [f"({box}) {term}" for box in boxes[1:]]


def _build_template_pair(
    dest: Path,
    *,
    year: int = YEAR,
    f8949_title: str | None = None,
    sd_title: str | None = None,
    draft_mark: str | None = "DR AFT — DO N OT FI LE",
    page2_mark: str | None = None,
    cover_line: str | None = "Note: The draft you are looking for be gins on the ne xt pa ge.",
    split_boxes: bool = True,
    part1_box_lines: list[str] | None = None,
    part2_box_lines: list[str] | None = None,
) -> Path:
    """Clone the newest bundled templates, keep their real AcroForm widgets,
    and replace their page text with controlled lines."""
    dest.mkdir(parents=True, exist_ok=True)
    config = get_8949_field_config(year)
    p1_boxes = part1_box_lines if part1_box_lines is not None else _box_lines(
        config["boxes_part1"], "Short-term", split_first=split_boxes
    )
    p2_boxes = part2_box_lines if part2_box_lines is not None else _box_lines(
        config["boxes_part2"], "Long-term", split_first=split_boxes
    )
    t8949 = f8949_title if f8949_title is not None else f"Fo rm 89 49 ({str(year)[:2]} {str(year)[2:]})"
    tsd = sd_title if sd_title is not None else f"Sche dule D (Fo rm 10 40) {str(year)[:2]} {str(year)[2:]}"
    mark2 = draft_mark if page2_mark is None else page2_mark

    specs = (
        ("f8949.pdf", t8949, (p1_boxes, p2_boxes)),
        ("f1040sd.pdf", tsd, ([], [])),
    )
    for name, title, extra_by_page in specs:
        writer = PdfWriter(clone_from=get_template_path(max(BUNDLED), name))
        for idx, page in enumerate(writer.pages):
            if NameObject("/Contents") in page:
                del page[NameObject("/Contents")]
            mark = draft_mark if idx == 0 else mark2
            lines = [title] + ([mark] if mark else []) + extra_by_page[idx]
            page.merge_page(_page_with_lines(*lines))
        if cover_line is not None:
            writer.insert_page(_page_with_lines(cover_line), 0)
        with open(dest / name, "wb") as f:
            writer.write(f)
    return dest


@pytest.mark.parametrize("line", [
    f"Fo rm 89 49 ({str(YEAR)[:2]} {str(YEAR)[2:]})",
    f"F orm 8 949 ( {YEAR} )",
    f"Sche dule D (Fo rm 10 40) {str(YEAR)[:2]} {str(YEAR)[2:]}",
    f"Schedule  D  ( Form  1040 )  {YEAR}",
    f"Schedule D (Form 1040) {str(YEAR)[:2]}  {str(YEAR)[2:]}",
    f"Schedule D (Form 1040) {YEAR} Page 2",
    f"Schedule D (Form 1040) {YEAR} 2",
])
def test_printed_year_matches_split_form_titles(tmp_path, line):
    pdf = _write_pdf(tmp_path / "split.pdf", ("See 2024 instructions. 2024.", line))
    assert draft_forms.printed_year(pdf) == YEAR
    assert _irs_new_year().form_year(pdf) == YEAR


@pytest.mark.parametrize("lines", [
    ("Form 8949", f"({str(YEAR)[:2]} {str(YEAR)[2:]})"),
    ("Schedule D", "(Form 1040)", f"{str(YEAR)[:2]} {str(YEAR)[2:]}"),
])
def test_printed_year_accepts_wrapped_title_with_single_line_year(tmp_path, lines):
    pdf = _write_pdf(tmp_path / "wrapped.pdf", ("2024 2024", *lines))
    assert draft_forms.printed_year(pdf) == YEAR
    assert _irs_new_year().form_year(pdf) == YEAR


@pytest.mark.parametrize("lines,expected", [
    (("Schedule D (Form 1040)", "20", "21"), None),
    (("Schedule D (Form 1040)", "20", "21", "2024"), 2024),
    (("Form 8949 (20", "25)"), None),
    (("Form 8949 (20", "25)", "2024"), 2024),
    ((f"Schedule D (Form 1040) {YEAR}0",), None),
    ((f"Schedule D (Form 1040) {YEAR}0", "2024"), 2024),
])
def test_printed_year_keeps_title_year_digits_on_one_line(tmp_path, lines, expected):
    pdf = _write_pdf(tmp_path / "cross-line.pdf", lines)
    assert draft_forms.printed_year(pdf) == expected
    assert _irs_new_year().form_year(pdf) == expected


@pytest.mark.parametrize("pages", [
    ((b"[(Schedule D \\(Form 1040\\) 20)]",), (b"[(25)]",)),
    ((b"[(Form 8949 \\(20)]",), (b"[(25\\))]",)),
])
def test_printed_year_does_not_join_year_digits_across_pages(tmp_path, pages):
    pdf = _write_raw_tj_pdf(tmp_path / "cross-page.pdf", *pages)
    assert not (PdfReader(str(pdf)).pages[0].extract_text() or "").endswith("\n")
    assert draft_forms.printed_year(pdf) is None
    assert _irs_new_year().form_year(pdf) is None


@pytest.mark.parametrize("lines,expected", [
    (("Cat. No. 120", "26 lines"), None),
    (("Sequence No. 20", "25 rows", "2024"), 2024),
    (("Ref 12026",), None),
    (("Ref 20260",), None),
])
def test_printed_year_fallback_keeps_word_boundaries_on_original_text(tmp_path, lines, expected):
    pdf = _write_pdf(tmp_path / "fallback.pdf", lines)
    assert draft_forms.printed_year(pdf) == expected
    assert _irs_new_year().form_year(pdf) == expected


@pytest.mark.parametrize("line", [
    f"Form 8948 ({YEAR})",
    f"Schedule E (Form 1040) {YEAR}",
    f"Form 1040 ({YEAR})",
])
def test_printed_year_ignores_different_form_titles(tmp_path, line):
    pdf = _write_pdf(tmp_path / "other.pdf", ("2024 2024", line))
    assert draft_forms.printed_year(pdf) == 2024
    assert _irs_new_year().form_year(pdf) == 2024


@pytest.mark.parametrize("cover_lines", [
    ("Note: The draft you are looking for be gins on the ne xt pa ge.",),
    ("Note: The draft you are looking for begins on the", "next page."),
    ("b e g i n s  o n  t h e  n e x t  p a g e",),
])
def test_first_form_page_matches_split_cover_note(tmp_path, cover_lines):
    pdf = _write_pdf(tmp_path / "cover.pdf", cover_lines, ("Form 8949",))
    assert draft_forms.first_form_page(pdf) == 1


@pytest.mark.parametrize("cover_lines", [
    ("Note: The draft you are looking for continues on the next page.",),
    ("Note: The draft begins on page 2.",),
    ("Form 8949 (2026)",),
])
def test_first_form_page_rejects_different_cover_phrases(tmp_path, cover_lines):
    pdf = _write_pdf(tmp_path / "nocover.pdf", cover_lines, ("Page 2",))
    assert draft_forms.first_form_page(pdf) == 0


def test_problems_and_install_accept_split_words_across_all_checks(tmp_path, monkeypatch):
    monkeypatch.setattr(draft_forms, "DATA_DIR", str(tmp_path / "data"))
    source = _build_template_pair(tmp_path / "split-draft")
    assert draft_forms.problems(YEAR, source) == []
    installed_year, dest = draft_forms.install(BUNDLED, from_dir=source)
    assert installed_year == YEAR
    assert (dest / "f8949.pdf").is_file() and (dest / "f1040sd.pdf").is_file()


@pytest.mark.parametrize("bad_mark", [
    "DRAFT — FOR REVIEW",
    "DRAFT — NOT FOR FILING",
    "DO NOT FILE",
    "DRAFT - DO NOT FILE",
    "DRAFT DO NOT FILE",
    "draft — do not file",
    "",
])
def test_problems_refuses_different_draft_mark_phrases(tmp_path, bad_mark):
    folder = _build_template_pair(tmp_path / "bad-mark", draft_mark=bad_mark)
    assert draft_forms.problems(YEAR, folder) == [
        f"{name} page(s) [1, 2] don't say {draft_forms.DRAFT_MARK} (not an IRS draft)"
        for name in draft_forms.FORMS
    ]


def test_problems_refuses_missing_draft_mark_on_second_page(tmp_path):
    folder = _build_template_pair(tmp_path / "page2-bad", page2_mark="DRAFT — FOR REVIEW")
    assert draft_forms.problems(YEAR, folder) == [
        f"{name} page(s) [2] don't say {draft_forms.DRAFT_MARK} (not an IRS draft)"
        for name in draft_forms.FORMS
    ]


def test_install_refuses_different_draft_mark_phrase(tmp_path, monkeypatch):
    monkeypatch.setattr(draft_forms, "DATA_DIR", str(tmp_path / "data"))
    source = _build_template_pair(tmp_path / "bad-install", draft_mark="DRAFT — FOR REVIEW")
    with pytest.raises(ValueError, match="DRAFT — DO NOT FILE"):
        draft_forms.install(BUNDLED, from_dir=source)


def test_printed_boxes_accepts_split_box_labels_alone(tmp_path):
    folder = _build_template_pair(
        tmp_path / "split-boxes-only",
        f8949_title=f"Form 8949 ({YEAR})",
        sd_title=f"Schedule D (Form 1040) {YEAR}",
        draft_mark=draft_forms.DRAFT_MARK,
        cover_line=f"Note: The draft you are looking for {draft_forms.COVER_NOTE}.",
        split_boxes=True,
    )
    assert draft_forms.problems(YEAR, folder) == []
    assert _irs_new_year()._check_printed_boxes(YEAR, folder) is True


def test_printed_boxes_rejects_different_box_phrases_in_draft_forms_and_script(tmp_path):
    config = get_8949_field_config(YEAR)
    bad_part1 = [f"({config['boxes_part1'][0]}) Mid-term"] + [
        f"({box}) Short-term" for box in config["boxes_part1"][1:]
    ]
    bad_part2 = [f"({config['boxes_part2'][0]}) Long term"] + [
        f"({box}) Long-term" for box in config["boxes_part2"][1:]
    ]
    folder = _build_template_pair(
        tmp_path / "bad-boxes",
        part1_box_lines=bad_part1,
        part2_box_lines=bad_part2,
    )
    found = draft_forms.problems(YEAR, folder)
    assert len(found) == 2 and "Part I boxes" in found[0] and "Part II boxes" in found[1], found
    assert _irs_new_year()._check_printed_boxes(YEAR, folder) is False


def test_printed_boxes_limits_box_letters_to_a_through_l():
    assert draft_forms.printed_boxes("(M) Short-term\n(A) Short-term") == ["A"]
    assert draft_forms.printed_boxes("(Z) Long-term\n(L) Long-term\n(a) Short-term") == ["L"]


def test_irs_new_year_verify_accepts_split_draft_and_split_final_forms(tmp_path):
    script = _irs_new_year()
    split_draft = _build_template_pair(tmp_path / "verify-draft")
    assert script.verify(YEAR, split_draft, draft=True) is True
    assert script.verify(YEAR, split_draft, draft=False) is False

    split_final = _build_template_pair(tmp_path / "verify-final", draft_mark="", cover_line=None)
    assert script.verify(YEAR, split_final, draft=False) is True


@pytest.mark.parametrize("text", [
    "DR AFT",
    "DR  AFT",
    "DR\nAFT",
    "D R A F T",
    "Caution: DR AFT — NOT FOR FILING",
    "IRS AND OMB USE ONLY DR AFT\nDR AFT — DO N OT FI LE",
    "ONLYDRAFT — DO NOT FILE",
    "2026DRAFT — DO NOT FILE",
    "DRAFTAS OF 09/15/2026",
    "DR  AFTAS\nOF 09/15/2026",
    "DRAFTASOF",
    "ONLYDRAFT",
    "TREASURY/IRS AND OMB USE ONLYDRAFT",
    "ON\nLYDR  AFT",
])
def test_is_draft_matches_split_draft_mark(tmp_path, text):
    pdf = _write_pdf(tmp_path / "sample.pdf", tuple(text.splitlines()))
    assert _irs_new_year().is_draft(pdf) is True


@pytest.mark.parametrize("text", [
    f"Form 8949 ({YEAR})",
    "OVERDRAFT",
    "OVERDRAFT AS OF 09/15/2026",
    "OVERDRAFTAS OF 09/15/2026",
    "DRAFTAS OFTEN",
    "REDRAFT",
    "DRAFTER",
    "DRAFTS",
    "ONLYDRAFTER",
    "ONLYDRAFTS",
    "COMMONLYDRAFT",
    "ADDR AFTER",
    "CRAFT",
    "DO NOT FILE",
    "only draft",
    "draft as of 09/15/2026",
    "The draft you are looking for begins on the next page.",
])
def test_is_draft_rejects_other_words_and_phrases(tmp_path, text):
    pdf = _write_pdf(tmp_path / "final.pdf", (text,))
    assert _irs_new_year().is_draft(pdf) is False


def test_is_draft_matches_irs_dft_path(tmp_path):
    folder = tmp_path / "irs-dft"
    folder.mkdir()
    pdf = _write_pdf(folder / "f8949.pdf", (f"Form 8949 ({YEAR})",))
    assert _irs_new_year().is_draft(pdf) is True


def test_position_split_tj_streams_match_all_phrase_checks(tmp_path):
    """Real pypdf position splits (TJ kerning offsets, no typed spaces inside
    split words) are handled by every draft and template phrase check (#1175)."""
    script = _irs_new_year()
    y_hi, y_lo = str(YEAR)[:2].encode("ascii"), str(YEAR)[2:].encode("ascii")

    split_8949 = _write_raw_tj_pdf(
        tmp_path / "tj-8949.pdf",
        (b"[(be) -300 (gins on the ne) -300 (xt pa) -300 (ge)]",),
        (
            b"[(Fo) -300 (rm 89) -300 (49 \\(" + y_hi + b") -300 (" + y_lo + b"\\))]",
            b"[(DR) -300 (AFT \\227 DO N) -300 (OT FI) -300 (LE)]",
            b"[(\\(A\\) Sh) -300 (ort-te) -300 (rm)]",
        ),
    )
    cover_text = PdfReader(str(split_8949)).pages[0].extract_text() or ""
    body_text = PdfReader(str(split_8949)).pages[1].extract_text() or ""
    assert "be gins" in cover_text and "Fo rm" in body_text and "DR AFT" in body_text
    assert draft_forms.first_form_page(split_8949) == 1
    assert draft_forms.printed_year(split_8949) == YEAR
    assert script.form_year(split_8949) == YEAR
    assert draft_forms.has_phrase(body_text, draft_forms.DRAFT_MARK) is True
    assert draft_forms.printed_boxes(body_text) == ["A"]
    assert script.is_draft(split_8949) is True

    split_sd = _write_raw_tj_pdf(
        tmp_path / "tj-sd.pdf",
        (
            b"[(DR) -300 (AFT)]",
            b"[(Sche) -300 (dule D \\(Fo) -300 (rm 10) -300 (40\\) " + y_hi + b") -300 (" + y_lo + b")]",
        ),
    )
    sd_text = PdfReader(str(split_sd)).pages[0].extract_text() or ""
    assert "DR AFT" in sd_text and "Sche dule" in sd_text
    assert draft_forms.printed_year(split_sd) == YEAR
    assert script.is_draft(split_sd) is True


@pytest.mark.parametrize("tj_line,expected_joined", [
    (b"[(DRAFT) -80 (AS OF 09/15/2026)]", "DRAFTAS OF 09/15/2026"),
    (b"[(USE ONLY) -80 (DRAFT)]", "USE ONLYDRAFT"),
])
def test_position_joined_tj_streams_detected_by_is_draft(tmp_path, tj_line, expected_joined):
    """Real pypdf position joins (~1 pt gap) glue DRAFT to its neighbour."""
    pdf = _write_raw_tj_pdf(tmp_path / "tj-join.pdf", (tj_line,))
    extracted = PdfReader(str(pdf)).pages[0].extract_text() or ""
    assert expected_joined in extracted
    assert _irs_new_year().is_draft(pdf) is True


def test_is_draft_keeps_page_boundary_between_pages(tmp_path):
    """Page 1 ending OVER and page 2 starting DRAFT (no trailing newline) must
    not glue into OVERDRAFT and miss the draft mark (#1235)."""
    pdf = _write_raw_tj_pdf(tmp_path / "page-boundary.pdf", (b"[(OVER)]",), (b"[(DRAFT)]",))
    reader = PdfReader(str(pdf))
    page1 = reader.pages[0].extract_text() or ""
    page2 = reader.pages[1].extract_text() or ""
    assert page1.endswith("OVER") and not page1.endswith("\n")
    assert page2.startswith("DRAFT")
    assert _irs_new_year().is_draft(pdf) is True


def test_bundled_final_and_shipped_draft_templates_unchanged():
    script = _irs_new_year()
    for year in BUNDLED:
        folder = Path(get_template_path(year, "f8949.pdf")).parent
        for name in draft_forms.FORMS:
            path = folder / name
            assert draft_forms.printed_year(path) == year
            assert draft_forms.first_form_page(path) == 0
            assert script.is_draft(path) is False
        assert script.verify(year, folder, draft=False) is True

    for folder in sorted(SHIPPED_DIR.glob("[0-9][0-9][0-9][0-9]")):
        year = int(folder.name)
        for name in draft_forms.FORMS:
            path = folder / name
            assert draft_forms.printed_year(path) == year
            assert draft_forms.first_form_page(path) == 1
            assert script.is_draft(path) is True
        assert draft_forms.problems(year, folder) == []
        assert script.verify(year, folder, draft=True) is True
