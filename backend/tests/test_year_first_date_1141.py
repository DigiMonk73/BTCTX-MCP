"""
A date whose four-digit year comes first is year, month, day, whatever a
mapping says of its dates (#1141). "Day first" is an answer about one way
of writing a date, the one its choice shows on screen: digits, a slash,
digits, a slash, the year ("04/01/2025"). Applied to "2025/04/01" it would
give year/day/month, which no exchange writes: 4 January for 1 April, and
no reading at all for a day above 12. The year is never in doubt, so a row
stays in its tax year; a wrong day changes a sale's holding period, the
coins it takes and the price a payout is valued at.

All rows are synthetic.
"""

import io
import json
from datetime import date, datetime, timedelta, timezone

import pytest

from backend.services.exchange_cells import RowError, date_order, read_moment
from backend.tests.conftest import stub_daily_prices

UTC = timezone.utc
HEADER = "When,Type,Coins,Dollars"
MAPPING = {
    "name": "Example Exchange",
    "columns": {"date": "When", "kind": "Type", "btc": "Coins", "usd": "Dollars"},
    "kinds": {"Bought": "buy", "Sold": "sell"},
    "day_first": True,
}


KEYS = ("row_number", "date", "type", "amount", "from_account", "to_account", "cost_basis_usd", "proceeds_usd",
        "fee_amount", "fee_currency", "source", "purpose")


def price(day) -> float:
    """Each day its own price, so a payout's value says which day it was valued on."""
    return 1000.0 * day.month + day.day


@pytest.fixture(autouse=True)
def _no_network(monkeypatch):
    stub_daily_prices(monkeypatch, price)


@pytest.fixture
def client(auth_client):
    r = auth_client.delete("/api/transactions/delete_all?confirm=DELETE")
    assert r.status_code in (200, 204)
    return auth_client


def preview(client, rows: list[str], mapping: dict | None = None, header: str = HEADER, mapping_id: str | None = None) -> dict:
    content = ("\n".join([header, *rows]) + "\n").encode()
    data = {"mapping_id": mapping_id} if mapping_id else {"mapping": json.dumps(mapping or MAPPING)}
    r = client.post("/api/import/exchange/preview", data=data, files={"file": ("f.csv", io.BytesIO(content), "text/csv")})
    assert r.status_code == 200, r.text
    return r.json()


def save(client, answer: dict) -> int:
    """The preview's new rows saved, as the screen sends them (riverImport.ts
    importRow): a value the preview filled from the price is marked as not
    typed, with the price's moment; how many were saved."""
    rows = [{**{key: proposal[key] for key in KEYS},
             "cost_basis_typed": "no" if proposal["basis_autofilled"] else None,
             "price_moment": proposal["price_moment"] if proposal["basis_autofilled"] else None}
            for proposal in answer["proposals"] if proposal["status"] == "new"]
    r = client.post("/api/import/exchange/execute", json={"rows": rows})
    assert r.status_code == 200, r.text
    return r.json()["imported_count"]


def days_and_statuses(answer: dict) -> list[tuple[str, str]]:
    return [(proposal["date"][:10], proposal["status"]) for proposal in answer["proposals"]]


@pytest.mark.parametrize("text, expected", [
    ("2025/04/01 10:00", datetime(2025, 4, 1, 10, tzinfo=UTC)),
    ("2025/04/13 10:00", datetime(2025, 4, 13, 10, tzinfo=UTC)),
    ("2025/12/01 10:00:30", datetime(2025, 12, 1, 10, 0, 30, tzinfo=UTC)),
    ("2025/4/1 10:00", datetime(2025, 4, 1, 10, tzinfo=UTC)),
    ("2025/01/02 6:37 PM", datetime(2025, 1, 2, 18, 37, tzinfo=UTC)),
    ("2025/04/01 10:00:00 PST", datetime(2025, 4, 1, 18, tzinfo=UTC)),
    ("2025/04/01 10:00:00-05:00", datetime(2025, 4, 1, 15, tzinfo=UTC)),
])
def test_day_first_reads_a_year_first_date_as_year_month_day(text, expected):
    assert read_moment(text, "UTC", day_first=True) == expected
    assert read_moment(text, "UTC") == expected


def _every_day(year: int) -> list[date]:
    first = date(year, 1, 1)
    return [first + timedelta(days=n) for n in range((date(year + 1, 1, 1) - first).days)]


@pytest.mark.parametrize("written", ["{y}/{m:02d}/{d:02d}", "{y}/{m}/{d}", "{y}-{m:02d}-{d:02d}", "{y}-{m}-{d}"])
def test_every_day_of_a_year_written_year_first_reads_the_same_under_either_answer(written):
    for day in _every_day(2024):  # a leap year: 29 February too
        text = written.format(y=day.year, m=day.month, d=day.day) + " 10:00"
        expected = datetime(day.year, day.month, day.day, 10, tzinfo=UTC)
        assert read_moment(text, "UTC", day_first=True) == expected, text
        assert read_moment(text, "UTC", day_first=False) == expected, text


def test_day_first_still_reads_the_date_it_is_for():
    """Every day of a year, written with its year last, by the answer for
    that way of writing it; and refused by the other answer when it can't
    be a date that way."""
    for day in _every_day(2024):
        expected = datetime(day.year, day.month, day.day, 10, tzinfo=UTC)
        assert read_moment(f"{day.day:02d}/{day.month:02d}/{day.year} 10:00", "UTC", day_first=True) == expected
        assert read_moment(f"{day.month:02d}/{day.day:02d}/{day.year} 10:00", "UTC", day_first=False) == expected
        if day.day > 12:
            with pytest.raises(RowError):
                read_moment(f"{day.month:02d}/{day.day:02d}/{day.year} 10:00", "UTC", day_first=True)
            with pytest.raises(RowError):
                read_moment(f"{day.day:02d}/{day.month:02d}/{day.year} 10:00", "UTC", day_first=False)


@pytest.mark.parametrize("text", [
    "2025/13/04 10:00",  # year/day/month, which nobody writes: no month 13
    "2025/31/01 10:00",
    "2025/02/30 10:00",  # no 30 February
    "2025/00/10 10:00",
    "2025/04/01",  # a date alone: the duplicate check needs the minute
])
@pytest.mark.parametrize("day_first", [False, True])
def test_a_year_first_date_that_isnt_year_month_day_is_refused_under_either_answer(text, day_first):
    with pytest.raises(RowError):
        read_moment(text, "UTC", day_first=day_first)


@pytest.mark.parametrize("text", ["Jan 5 2025 10:00", "Jan 5, 2025 10:00", "January 5 2025 10:00", "5 Jan 2025 10:00"])
def test_a_month_in_letters_reads_the_same_under_either_answer(text):
    assert read_moment(text, "UTC", day_first=True) == read_moment(text, "UTC") == datetime(2025, 1, 5, 10, tzinfo=UTC)


def test_a_year_first_column_asks_no_date_order_and_needs_none():
    """The columns route asks "Dates are written" only of a column its
    answer changes (date_order): of a year-first one it asks nothing, so
    its dates must read the same under both answers."""
    cells = ["2025/04/01 10:00", "2025/04/13 10:00", "2025/12/01 10:00"]
    assert date_order(cells) is None
    for text in cells:
        assert read_moment(text, "UTC", day_first=True) == read_moment(text, "UTC", day_first=False)


def test_a_day_first_mapping_previews_a_year_first_file_on_its_days(client):
    answer = preview(client, [
        "2025/04/01 09:00,Bought,0.01000000,1000.00",
        "2025/04/13 09:00,Bought,0.01000000,1000.00",
        "2025/12/01 09:00,Sold,0.00500000,600.00",
    ], MAPPING)
    assert answer["errors"] == []
    assert [p["date"][:16] for p in answer["proposals"]] == ["2025-04-01T09:00", "2025-04-13T09:00", "2025-12-01T09:00"]


def test_a_sale_held_over_a_year_is_long_term_once_saved(emptied_ledger):
    """Bought 11 February 2024 and sold 5 March 2025: over a year. With
    each day and month swapped, 2 November to 3 May, it would be short-term."""
    answer = preview(emptied_ledger, [
        "2024/02/11 10:00,Bought,0.01000000,500.00",
        "2025/03/05 10:00,Sold,0.01000000,900.00",
    ], MAPPING)
    assert save(emptied_ledger, answer) == 2
    sale = next(t for t in emptied_ledger.get("/api/transactions").json() if t["type"] == "Sell")
    assert (sale["timestamp"], sale["holding_period"], sale["realized_gain_usd"]) == ("2025-03-05T10:00:00Z", "LONG", "400.00")


def test_a_year_first_file_previews_the_same_under_either_answer(client):
    rows = ["2025/04/01 09:00,Bought,0.01000000,1000.00", "2025/11/12 09:00,Sold,0.00500000,600.00"]
    by_day, by_month = preview(client, rows, MAPPING), preview(client, rows, {**MAPPING, "day_first": False})
    assert by_day["proposals"] == by_month["proposals"]
    assert (by_day["errors"], by_day["warnings"]) == (by_month["errors"], by_month["warnings"])


def test_a_day_first_mapping_still_reads_its_own_dates_beside_a_year_first_one(client):
    answer = preview(client, [
        "04/01/2025 09:00,Bought,0.01000000,1000.00",
        "13/04/2025 09:00,Bought,0.01000000,1000.00",
        "2025/04/14 09:00,Bought,0.01000000,1000.00",
    ], MAPPING)
    assert answer["errors"] == []
    assert [p["date"][:16] for p in answer["proposals"]] == ["2025-01-04T09:00", "2025-04-13T09:00", "2025-04-14T09:00"]


@pytest.mark.parametrize("zone, expected", [
    ("America/Chicago", datetime(2025, 4, 1, 15, tzinfo=UTC)),  # 10:00 CDT
    ("Europe/Berlin", datetime(2025, 4, 1, 8, tzinfo=UTC)),
])
def test_a_year_first_date_in_the_mappings_zone(zone, expected):
    assert read_moment("2025/04/01 10:00", zone, day_first=True) == read_moment("2025/04/01 10:00", zone) == expected


def test_a_year_first_date_with_its_time_in_another_column(client):
    mapping = {**MAPPING, "columns": {**MAPPING["columns"], "date": "Day", "time": "Clock"}}
    answer = preview(client, ["2025/04/01,09:00,Bought,0.01000000,1000.00", "2025/04/13,09:00,Bought,0.01000000,1000.00"],
                     mapping, header="Day,Clock,Type,Coins,Dollars")
    assert answer["errors"] == []
    assert [p["date"][:16] for p in answer["proposals"]] == ["2025-04-01T09:00", "2025-04-13T09:00"]


def test_a_saved_day_first_mapping_reads_a_year_first_file_on_its_days(client):
    """A mapping saved with "Day first" keeps that answer for every file it
    reads: its year-first dates are read right without saving it again."""
    made = client.post("/api/import/exchange/mappings", json={**MAPPING, "name": "Year First Exchange"})
    assert made.status_code == 200, made.text
    try:
        answer = preview(client, ["2025/04/01 09:00,Bought,0.01000000,1000.00",
                                  "2025/04/13 09:00,Bought,0.01000000,1000.00"], mapping_id=made.json()["id"])
    finally:
        assert client.delete(f"/api/import/exchange/mappings/{made.json()['id']}").status_code == 204
    assert (answer["errors"], days_and_statuses(answer)) == ([], [("2025-04-01", "new"), ("2025-04-13", "new")])


# A ledger a year-first file was imported into with its days and months swapped, and the file again

THE_FILE = [
    "2024/02/11 10:00,Bought,0.01000000,500.00",  # in the ledger on 2 November 2024
    "2025/02/03 10:00,Interest,0.00100000,",  # in the ledger on 2 March, valued at that day's price
    "2025/03/05 10:00,Sold,0.01000000,900.00",  # in the ledger on 3 May: short-term there, long-term on its own day
    "2025/05/05 10:00,Bought,0.00200000,200.00",  # its day and month the same number: on its own day
    "2025/04/13 10:00,Bought,0.00500000,400.00",  # never saved: no month 13
]
WITH_DAYS_SWAPPED = [
    "2024-11-02 10:00,Bought,0.01000000,500.00",
    "2025-03-02 10:00,Interest,0.00100000,",
    "2025-05-03 10:00,Sold,0.01000000,900.00",
    "2025-05-05 10:00,Bought,0.00200000,200.00",
]
INTEREST = {**MAPPING, "kinds": {**MAPPING["kinds"], "Interest": "interest"}}
FIGURES = ("timestamp", "type", "amount", "from_account_id", "to_account_id", "cost_basis_usd", "proceeds_usd",
           "realized_gain_usd", "holding_period", "source")


@pytest.fixture
def swapped(emptied_ledger):
    """The shared ledger holding the file's rows on their swapped days."""
    assert save(emptied_ledger, preview(emptied_ledger, WITH_DAYS_SWAPPED, INTEREST)) == 4
    return emptied_ledger


def ledger(client) -> list[dict]:
    """The ledger's transactions by date, each with the figures a tax form reads."""
    saved = sorted(client.get("/api/transactions").json(), key=lambda t: t["timestamp"])
    return [{key: t[key] for key in FIGURES} for t in saved]


def delete(client, day: str):
    saved = next(t for t in client.get("/api/transactions").json() if t["timestamp"].startswith(day))
    return client.delete(f"/api/transactions/{saved['id']}")


def test_a_row_saved_on_a_swapped_day_isnt_known_as_the_files_row(swapped):
    """The duplicate check knows a row by its kind, amount and minute
    (#253): a row in the ledger on another day is proposed again. So the
    release notes say not to import the file again while such rows are in
    the ledger."""
    assert days_and_statuses(preview(swapped, THE_FILE, INTEREST)) == [
        ("2024-02-11", "new"), ("2025-02-03", "new"), ("2025-03-05", "new"), ("2025-05-05", "matched"),
        ("2025-04-13", "new")]


def test_the_swapped_rows_deleted_the_file_imports_as_into_an_empty_ledger(emptied_ledger):
    """The repair the release notes give: the rows saved on swapped days
    deleted, a sale before the buy its coins came from, the file imported
    again. The ledger is then the one a first import of the file gives:
    each row at its own moment, the payout at its own day's price, the
    sale long-term."""
    assert save(emptied_ledger, preview(emptied_ledger, THE_FILE, INTEREST)) == 5
    fresh = ledger(emptied_ledger)
    assert [(t["type"], t["holding_period"], t["realized_gain_usd"]) for t in fresh if t["type"] == "Sell"] == [
        ("Sell", "LONG", "400.00")]
    assert emptied_ledger.delete("/api/transactions/delete_all?confirm=DELETE").status_code in (200, 204)

    assert save(emptied_ledger, preview(emptied_ledger, WITH_DAYS_SWAPPED, INTEREST)) == 4
    as_saved = ledger(emptied_ledger)
    assert [(t["type"], t["holding_period"]) for t in as_saved if t["type"] == "Sell"] == [("Sell", "SHORT")]

    refused = delete(emptied_ledger, "2024-11-02")  # the buy, while its coins' sale stands
    assert refused.status_code == 400 and "later transactions depend on this one" in refused.json()["detail"]
    assert ledger(emptied_ledger) == as_saved
    for day in ("2025-05-03", "2024-11-02", "2025-03-02"):  # the sale, then the buy and the payout
        assert delete(emptied_ledger, day).status_code == 204

    again = preview(emptied_ledger, THE_FILE, INTEREST)
    assert again["errors"] == [] and [p["status"] for p in again["proposals"]] == ["new", "new", "new", "matched", "new"]
    assert save(emptied_ledger, again) == 4
    assert ledger(emptied_ledger) == fresh


def test_a_transaction_entered_since_that_spends_those_coins_keeps_them_from_being_deleted(swapped):
    """The repair's cost, as the release notes say it: a sale typed in
    since, of coins a swapped row brought in, stands in the way until it
    is deleted first (and typed in again after the import). The refusal
    names its day and changes nothing."""
    typed = swapped.post("/api/transactions", json={
        "type": "Sell", "timestamp": "2025-06-01T12:00:00Z", "from_account_id": 4, "to_account_id": 3,
        "amount": "0.003", "proceeds_usd": "330.00", "fee_amount": "0", "fee_currency": "USD"})
    assert typed.status_code in (200, 201), typed.text
    before = ledger(swapped)
    refused = delete(swapped, "2025-03-02")  # the payout, whose coins the typed sale takes
    assert refused.status_code == 400, refused.text
    assert "later transactions depend on this one" in refused.json()["detail"] and "2025-06-01" in refused.json()["detail"]
    assert ledger(swapped) == before
    assert delete(swapped, "2025-06-01").status_code == 204
    assert delete(swapped, "2025-03-02").status_code == 204


def test_a_change_made_by_hand_to_a_swapped_row_goes_with_it(swapped):
    """The repair's other cost: the file's row comes back as the file has
    it. A buy's cost corrected by hand is the file's again, and the preview
    doesn't ask it: it is changed again on the transaction, after the
    import."""
    buy = next(t for t in swapped.get("/api/transactions").json() if t["timestamp"].startswith("2024-11-02"))
    assert swapped.put(f"/api/transactions/{buy['id']}", json={"cost_basis_usd": "505.00"}).status_code == 200
    for day in ("2025-05-03", "2024-11-02"):
        assert delete(swapped, day).status_code == 204
    again = preview(swapped, THE_FILE, INTEREST)
    assert [(p["date"][:10], p["cost_basis_usd"]) for p in again["proposals"] if p["type"] == "Buy"][0] == ("2024-02-11", "500.00")


# A row the import refused (its day above 12), typed in by hand since

TYPED_FILE = [
    "2024/02/11 10:00,Bought,0.02000000,1000.00",  # in the ledger on 2 November 2024
    "2025/01/13 10:00,Sold,0.01000000,900.00",  # refused, so typed in by hand
]
TYPED_SALE = {"type": "Sell", "timestamp": "2025-01-13T10:00:00Z", "from_account_id": 4, "to_account_id": 3,
              "amount": "0.01", "proceeds_usd": "900.00", "fee_amount": "0", "fee_currency": "USD"}


def typed_in(client) -> int:
    r = client.post("/api/transactions", json=TYPED_SALE)
    return r.status_code


def test_a_row_of_the_file_typed_in_by_hand_isnt_entered_again_after_the_repair(emptied_ledger):
    """The import refused every row with a day above 12, so its owner may
    have typed some in. One that sells a swapped buy's coins stands in the
    way of the buy's delete and goes first, like any transaction entered
    since; but the file imported again brings it in, and typing has no
    duplicate check: entered again, as a transaction of the owner's own
    is, it would be in the ledger twice. The release notes say not to."""
    assert save(emptied_ledger, preview(emptied_ledger, TYPED_FILE)) == 2
    fresh = ledger(emptied_ledger)
    assert emptied_ledger.delete("/api/transactions/delete_all?confirm=DELETE").status_code in (200, 204)

    assert save(emptied_ledger, preview(emptied_ledger, ["2024-11-02 10:00,Bought,0.02000000,1000.00"])) == 1
    assert typed_in(emptied_ledger) in (200, 201)
    refused = delete(emptied_ledger, "2024-11-02")
    assert refused.status_code == 400 and "2025-01-13" in refused.json()["detail"]
    for day in ("2025-01-13", "2024-11-02"):  # the newest first
        assert delete(emptied_ledger, day).status_code == 204
    again = preview(emptied_ledger, TYPED_FILE)
    assert days_and_statuses(again) == [("2024-02-11", "new"), ("2025-01-13", "new")]
    assert save(emptied_ledger, again) == 2
    assert ledger(emptied_ledger) == fresh

    assert typed_in(emptied_ledger) in (200, 201)  # nothing stops it
    sales = [t for t in ledger(emptied_ledger) if t["type"] == "Sell"]
    assert len(sales) == 2 and len([t for t in fresh if t["type"] == "Sell"]) == 1


# Two rows of one kind, amount and minute on mirrored days, each saved on the other's day

MIRRORED_FILE = [
    "2025/01/02 10:00,Bought,0.01000000,100.00",
    "2025/02/01 10:00,Bought,0.01000000,200.00",
]
MIRRORED_AS_SAVED = [
    "2025-02-01 10:00,Bought,0.01000000,100.00",
    "2025-01-02 10:00,Bought,0.01000000,200.00",
]


def costs_by_day(client) -> dict[str, str]:
    return {t["timestamp"][:10]: t["cost_basis_usd"] for t in ledger(client)}


def test_rows_on_mirrored_days_look_right_and_keep_each_others_dollars(emptied_ledger):
    """Both dates are in the file, so neither row looks wrong, and the
    file imported again finds each in the ledger (kind, amount and minute)
    without a word about its dollars. So the release notes say to delete
    every transaction that import saved, also the ones whose date looks
    right: deleted and imported again, each day has its own cost."""
    assert save(emptied_ledger, preview(emptied_ledger, MIRRORED_AS_SAVED)) == 2
    left_behind = preview(emptied_ledger, MIRRORED_FILE)
    assert days_and_statuses(left_behind) == [("2025-01-02", "matched"), ("2025-02-01", "matched")]
    assert left_behind["warnings"] == []
    assert costs_by_day(emptied_ledger) == {"2025-01-02": "200.00", "2025-02-01": "100.00"}  # crossed

    for day in ("2025-02-01", "2025-01-02"):  # the newest first
        assert delete(emptied_ledger, day).status_code == 204
    assert save(emptied_ledger, preview(emptied_ledger, MIRRORED_FILE)) == 2
    assert costs_by_day(emptied_ledger) == {"2025-01-02": "100.00", "2025-02-01": "200.00"}
