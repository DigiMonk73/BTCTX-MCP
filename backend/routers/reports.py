"""
Report downloads: the IRS Form 8949 and Schedule D (the year's templates,
filled with pypdf), the complete tax report and the transaction history.
"""

from typing import Annotated

from fastapi import APIRouter, Depends, Response, Query, HTTPException
from sqlalchemy.orm import Session
from io import BytesIO
from pypdf import PdfReader, PdfWriter
import os
import logging

logger = logging.getLogger(__name__)

_THIS_DIR = os.path.dirname(os.path.abspath(__file__))
_BACKEND_DIR = os.path.dirname(_THIS_DIR)
_ASSETS_DIR = os.path.join(_BACKEND_DIR, "assets", "irs_templates")

from backend.constants import FIRST_TAX_YEAR, LAST_TAX_YEAR
from backend.database import get_db
from backend.services.reports.reporting_core import generate_report_data
from backend.services.reports.complete_tax_report import generate_comprehensive_tax_report
from backend.unexpected_errors import log_unexpected
from backend.services.reports import draft_forms, transaction_history
from backend.services.reports.form_8949 import (
    build_form_8949_and_schedule_d,
    get_8949_field_config,
    map_8949_rows_to_field_data,
    map_schedule_d_fields,
    Form8949Row,
)
from itertools import zip_longest
from backend.services.reports.pdf_form_filler import fill_pdf_form

reports_router = APIRouter()


@reports_router.get("/years")
def get_report_years(db: Session = Depends(get_db)) -> dict[str, list[int]]:
    """
    The years the Reports page offers: `ledger_years` from the first
    transaction's tax year (in the tax timezone) to this year, newest first,
    and `form_years`, the years this version has IRS Form 8949 / Schedule D
    templates for: `draft_years` of them only as the IRS's drafts, a preview
    (services/reports/draft_forms.py).
    """
    from datetime import datetime, timezone

    from sqlalchemy import func

    from backend.models.transaction import Transaction
    from backend.services.tax_time import get_tax_timezone, local_date

    tz = get_tax_timezone(db)
    this_year = datetime.now(timezone.utc).astimezone(tz).year
    first = db.query(func.min(Transaction.timestamp)).scalar()
    first_year = min(local_date(first, tz).year, this_year) if first else this_year
    bundled = get_supported_years()
    drafts = draft_forms.draft_years(bundled)
    return {
        "ledger_years": list(range(this_year, first_year - 1, -1)),
        "form_years": sorted(bundled + drafts),
        "draft_years": drafts,
    }


# A tax year asked for: a report of any other is a 422 naming `year` (#211)
TaxYear = Annotated[int, Query(ge=FIRST_TAX_YEAR, le=LAST_TAX_YEAR)]


@reports_router.get("/complete_tax_report")
def get_complete_tax_report(
    year: TaxYear,
    db: Session = Depends(get_db),
):
    """The complete tax report PDF of one tax year."""
    report_dict = generate_report_data(db, year)
    # Which IRS forms Reports prints for the year, for the "Using these forms" page
    bundled = get_supported_years()
    if year in bundled:
        report_dict["irs_forms"] = "final"
    elif year in draft_forms.draft_years(bundled):
        report_dict["irs_forms"] = "draft"
    else:
        report_dict["irs_forms"] = "newer" if year > max(bundled, default=0) else "none"
    pdf_bytes = generate_comprehensive_tax_report(report_dict)

    return Response(
        content=pdf_bytes,
        media_type="application/pdf",
        headers={"Content-Disposition": f'attachment; filename="CompleteTaxReport_{year}.pdf"'}
    )


# Never the error's own text, which can carry SQL, a server path or a
# transaction's date (#422): the log says what it was (log_unexpected)
IRS_FORMS_FAILED = "The IRS forms couldn't be made: something unexpected stopped it. BitcoinTX's log says what."


@reports_router.get("/irs_reports")
def get_irs_reports(
    year: int,
    db: Session = Depends(get_db),
):
    """
    Form 8949 and Schedule D of one tax year in one PDF, from that year's
    templates: each sheet is filled and flattened with pypdf (XFA removed),
    then the Parts that have rows are merged, then Schedule D's pages. A
    draft year's forms leave out the IRS's cover page.
    """
    _verify_templates_exist(year)
    path_form_8949 = get_template_path(year, "f8949.pdf")
    path_schedule_d = get_template_path(year, "f1040sd.pdf")
    draft = year not in get_supported_years()
    first_8949 = draft_forms.first_form_page(path_form_8949) if draft else 0
    first_schedule_d = draft_forms.first_form_page(path_schedule_d) if draft else 0

    try:
        report_data = build_form_8949_and_schedule_d(year, db)
        short_rows = [Form8949Row(**r) for r in report_data["short_term"]]
        long_rows = [Form8949Row(**r) for r in report_data["long_term"]]

        logger.debug(f"Generating IRS reports for {year}: {len(short_rows)} short-term, {len(long_rows)} long-term disposals")

        partial_pdfs: list[tuple[bytes, list[int]]] = []  # (filled PDF, its pages to keep)

        # Each template copy is one physical sheet:
        # Page1 holds Part I (short-term) and Page2 holds Part II (long-term).
        # Chunk each term by the year's table capacity and pair chunks onto
        # shared sheets — overflow gets additional copies, never page-3+ field
        # names (those don't exist in the template).
        # Each Form 8949 page carries exactly one checked box, so rows are
        # grouped by box before chunking (e.g. 1099-DA sales in Box H and
        # self-custody spends in Box I go on separate pages).
        rows_per_page = get_8949_field_config(year)["rows_per_page"]
        short_chunks = _chunks_by_box(short_rows, rows_per_page)
        long_chunks = _chunks_by_box(long_rows, rows_per_page)

        for short_chunk, long_chunk in zip_longest(short_chunks, long_chunks):
            field_data: dict[str, str] = {}
            if short_chunk:
                field_data.update(map_8949_rows_to_field_data(short_chunk, page=1, year=year))
            if long_chunk:
                field_data.update(map_8949_rows_to_field_data(long_chunk, page=2, year=year))
            pdf_bytes = fill_pdf_form(path_form_8949, field_data)
            # Only the Parts that have rows, so no sheet prints an empty Part:
            # the instructions say to file Part I or II (#78)
            pages = [page for page, rows in ((first_8949, short_chunk), (first_8949 + 1, long_chunk)) if rows]
            partial_pdfs.append((pdf_bytes, pages))

        schedule_d_fields = map_schedule_d_fields(report_data["schedule_d"], year=year)
        filled_sd_bytes = fill_pdf_form(path_schedule_d, schedule_d_fields)
        # Every page of Schedule D after a draft's cover: Part III is the filer's to complete
        sd_pages = len(PdfReader(BytesIO(filled_sd_bytes)).pages)
        partial_pdfs.append((filled_sd_bytes, list(range(first_schedule_d, sd_pages))))

        final_pdf = _merge_all_pdfs(partial_pdfs)  # sheets are already flattened

        logger.info(f"Successfully generated IRS reports for {year} ({len(final_pdf)} bytes)")

        return Response(
            content=final_pdf,
            media_type="application/pdf",
            headers={"Content-Disposition": f'attachment; filename=\"IRSReports_{year}.pdf\"'}
        )

    except HTTPException:
        raise  # a refusal raised on purpose keeps its status and words
    except Exception as e:
        log_unexpected(f"IRS forms for {year}", e, logger)
        raise HTTPException(status_code=500, detail=IRS_FORMS_FAILED) from e


@reports_router.get("/simple_transaction_history")
def get_simple_transaction_history(
    year: TaxYear,
    format: str = Query("csv", pattern="^(csv|pdf)$"),
    db: Session = Depends(get_db),
):
    """The tax year's transactions as a CSV or PDF list."""
    report_bytes = transaction_history.generate_transaction_history_report(db, year, format)

    file_ext = format.lower()
    content_type = "text/csv" if file_ext == "csv" else "application/pdf"
    file_name = f"SimpleTransactionHistory_{year}.{file_ext}"

    return Response(
        content=report_bytes,
        media_type=content_type,
        headers={"Content-Disposition": f'attachment; filename=\"{file_name}\"'}
    )


def _merge_all_pdfs(pdf_list: list[tuple[bytes, list[int]]]) -> bytes:
    """The given pages of each PDF, in order, as one PDF."""
    writer = PdfWriter()
    for pdf_data, pages in pdf_list:
        reader = PdfReader(BytesIO(pdf_data))
        for index in pages:
            writer.add_page(reader.pages[index])

    merged_stream = BytesIO()
    writer.write(merged_stream)
    return merged_stream.getvalue()


def _chunks_by_box(rows: list[Form8949Row], size: int) -> list[list[Form8949Row]]:
    """Split rows into page-sized chunks that never mix Form 8949 boxes."""
    by_box: dict[str, list[Form8949Row]] = {}
    for row in rows:
        by_box.setdefault(row.box, []).append(row)
    return [
        group[i : i + size]
        for _, group in sorted(by_box.items())
        for i in range(0, len(group), size)
    ]


def get_supported_years() -> list[int]:
    """The tax years with both IRS templates in backend/assets/irs_templates/."""
    years = []
    if not os.path.exists(_ASSETS_DIR):
        return years

    for item in os.listdir(_ASSETS_DIR):
        item_path = os.path.join(_ASSETS_DIR, item)
        if os.path.isdir(item_path) and item.isdigit():
            has_8949 = os.path.exists(os.path.join(item_path, "f8949.pdf"))
            has_schedule_d = os.path.exists(os.path.join(item_path, "f1040sd.pdf"))
            if has_8949 and has_schedule_d:
                years.append(int(item))

    return sorted(years)


def get_form_years() -> list[int]:
    """The bundled years, and a newer year's IRS drafts (draft_forms.py)."""
    bundled = get_supported_years()
    return sorted(bundled + draft_forms.draft_years(bundled))


def get_template_path(year: int, form_name: str) -> str:
    """The path of a year's template ("f8949.pdf", "f1040sd.pdf"): the
    bundled one, else the year's draft; or 400."""
    template_path = os.path.join(_ASSETS_DIR, str(year), form_name)
    if not os.path.exists(template_path):
        template_path = draft_forms.template_path(year, form_name, get_supported_years()) or template_path
    if not os.path.exists(template_path):
        raise HTTPException(status_code=400, detail=no_forms(year))
    return template_path


def _verify_templates_exist(year: int):
    """400 unless the year has IRS templates."""
    if year not in get_form_years():
        raise HTTPException(status_code=400, detail=no_forms(year))


def no_forms(year: int) -> str:
    """Why a year has no IRS forms here and what to do, in the Reports
    screen's own words (frontend/src/utils/irsForms.ts): the screen shows
    this answer as it is when the forms are asked for anyway, as from a page
    left open over the end of a year's draft preview (#1110).

    A year that is over (by the preview's clock, UTC) and newer than the
    bundled forms is never told to "update" alone: the newest BitcoinTX may
    itself have no final forms yet. It names no version, date or year list.
    """
    others = "The Complete Tax Report and Transaction History work for any year."
    if year <= max(get_supported_years(), default=0):
        return f"BitcoinTX has no IRS forms for {year}. {others}"
    if year < draft_forms.today().year:
        return (f"BitcoinTX has no IRS forms for {year} yet. A newer BitcoinTX brings the final ones once the IRS "
                f"has published them (usually in December or January): update when one is offered. {others}")
    return (f"BitcoinTX has no IRS forms for {year} yet. The IRS publishes them around the end of the year "
            f"(usually in December or January), and a newer BitcoinTX brings them then. {others}")
