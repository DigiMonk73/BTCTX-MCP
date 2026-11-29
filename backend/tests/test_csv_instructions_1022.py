"""
#1022: the CSV import's Instructions PDF didn't say what 2.0.3's import
refuses. A bitcoin amount takes a point for decimals and no comma (#953),
and the error table lacked the two quote errors (#952) and the comma
refusal. A user who met one found the reason only in the error itself.
Each is quoted from the import's own words, so the guide can't drift.
"""

from pypdf import PdfReader

from backend.scripts import generate_csv_instructions_pdf as generator
from backend.services import csv_import
from backend.tests.test_csv_instructions import SHIPPED

NO_COMMA = "a point for decimals, no comma or thousands separator"


def _guide() -> str:
    return " ".join(" ".join(page.extract_text() for page in PdfReader(SHIPPED).pages).split())


def _column(name: str) -> str:
    [row] = [row for row in generator.COLUMNS if row[0] == name]
    return row[2]


def test_a_bitcoin_amount_and_a_bitcoin_fee_take_a_point_and_no_comma():
    assert f"BTC (up to 8 decimals, {NO_COMMA})" in _column("amount")
    assert f"in BTC: up to 8 decimals, {NO_COMMA}" in _column("fee_amount")
    assert _guide().count(NO_COMMA) == 2


def test_the_error_table_has_the_quote_errors_and_the_comma_refusal_in_the_imports_words():
    never_closed = csv_import.unreadable_csv(_csv_error("unexpected end of data")).message
    text_after = csv_import.unreadable_csv(_csv_error("',' expected after '\"'")).message
    guide = _guide()
    for quoted, words in (('a cell opens a quote (") that is never closed', never_closed),
                          ('a cell has more text after its closing quote (")', text_after),
                          ("A bitcoin amount takes no comma", csv_import.BTC_COMMA),
                          ("A comma is read only as a thousands separator in dollars", csv_import._DECIMAL_COMMA)):
        assert quoted in words
        assert f'"{quoted}"' in guide, quoted


def test_each_new_error_says_what_to_do():
    def solution(error: str) -> str:
        [row] = [row for row in generator.COMMON_ERRORS if f'"{error}"' in row[0]]
        return row[1]

    assert "close it, or remove it" in solution('a cell opens a quote (") that is never closed')
    assert "remove what follows it" in solution('a cell has more text after its closing quote (")')
    # The two comma refusals share a row: a comma in a bitcoin amount gets one or the other
    commas = solution("A bitcoin amount takes no comma")
    assert commas == solution("A comma is read only as a thousands separator in dollars")
    assert "2.5 or 1234, not 2,5 or 1,234" in commas and 'A point for decimals, in bitcoin and in dollars' in commas and 'in a cell with quotes ("1,000.50")' in commas


def _csv_error(reason: str):
    import csv

    return csv.Error(reason)
