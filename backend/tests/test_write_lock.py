"""
SQLite's write lock, taken with database.take_write_lock (#402) by Delete
All, the hourly prices' apply and a login's timezone fill. Each takes it at
its own step and holds it until it ends, and answers a database another
save keeps locked in its own words: Delete All's 503 and log line, the
apply's 503, the fill's False. Any other save that waits past it (the
transaction form's, an edit, a deletion) answers busy too (#478), and a
request that only reads, kept waiting by a save's commit, says busy in a
read's words (#1037).
"""

import logging
import sqlite3
from contextlib import contextmanager

import pytest
from fastapi import HTTPException
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, text
from sqlalchemy.exc import OperationalError
from sqlalchemy.orm import Session, sessionmaker

from backend.database import get_db, is_busy, take_write_lock
from backend.main import app
from backend.models.app_setting import AppSetting
from backend.models.transaction import Transaction
from backend.schemas.transaction import TransactionCreate
from backend.services import first_run, hourly_review, tax_time, transaction, wipe
from backend.services.transaction import create_transaction_record
from backend.tests.conftest import default_login, init_test_db, remove_temp_db, temp_db_file
from backend.unexpected_errors import BUSY, BUSY_READ, UnexpectedErrorMiddleware

WAIT = 0.1  # seconds a session here waits for the lock (5 in the app)
NY = "America/New_York"
# Dollars into the bank: no price asked
DEPOSIT = {"type": "Deposit", "timestamp": "2024-03-01T12:00:00Z", "from_account_id": 99, "to_account_id": 1,
           "amount": "100", "fee_amount": "0", "fee_currency": "USD"}


@pytest.fixture
def database(monkeypatch):
    """A database of its own, as a fresh install has it (no timezone
    chosen); its file."""
    monkeypatch.delenv("BTCTX_TIMEZONE", raising=False)
    path = temp_db_file()
    engine = create_engine(f"sqlite:///{path}")
    init_test_db(engine)
    engine.dispose()
    yield path
    remove_temp_db(path)


@pytest.fixture
def session(database):
    """A session on that database that waits WAIT for the write lock."""
    engine = create_engine(f"sqlite:///{database}", connect_args={"timeout": WAIT})
    db = sessionmaker(bind=engine)()
    yield db
    db.close()
    engine.dispose()


@contextmanager
def held(path):
    """The write lock held by another connection, as an import saving holds it."""
    other = sqlite3.connect(path, timeout=0)
    other.execute("BEGIN IMMEDIATE")
    try:
        yield
    finally:
        other.rollback()
        other.close()


@contextmanager
def committing(path):
    """The whole database held by another connection, as a save's commit
    holds it: until it ends, nothing else even reads."""
    other = sqlite3.connect(path, timeout=0)
    other.execute("BEGIN EXCLUSIVE")
    try:
        yield
    finally:
        other.rollback()
        other.close()


def locked_elsewhere(path) -> bool:
    """Whether another connection's save would have to wait now."""
    other = sqlite3.connect(path, timeout=0)
    try:
        other.execute("BEGIN IMMEDIATE")
    except sqlite3.OperationalError as e:
        assert "locked" in str(e)
        return True
    else:
        other.rollback()
        return False
    finally:
        other.close()


def in_transaction(db: Session) -> bool:
    return db.connection().connection.driver_connection.in_transaction


def delete_all(db):
    return wipe.delete_all(db, wipe.CONFIRMATION)


def apply_hourly(db):
    return hourly_review.apply_hourly_prices(db, ids=[1])


def fill(db):
    return tax_time.fill_tax_timezone(db, NY)


def answer(step, db):
    """What step(db) answered: its refusal's status and words, else what it returned."""
    try:
        return step(db)
    except HTTPException as e:
        return e.status_code, e.detail


@pytest.fixture
def one_to_apply(monkeypatch):
    """The hourly prices' check lists one transaction, so the apply goes on
    to its copy and the lock."""
    monkeypatch.setattr(hourly_review, "hourly_changes", lambda db, **_: [{"id": 1}])


def test_the_lock_is_held_until_the_session_ends(session, database):
    assert take_write_lock(session) is True
    assert locked_elsewhere(database)
    session.rollback()
    assert not locked_elsewhere(database)


def test_a_lock_held_past_the_wait_takes_nothing(session, database):
    with held(database):
        assert take_write_lock(session) is False
    assert not in_transaction(session)


@pytest.mark.parametrize(("orig", "busy"), [
    (sqlite3.OperationalError("database is locked"), True),
    (sqlite3.OperationalError("disk I/O error"), False),
], ids=["locked", "another error"])
def test_only_sqlites_own_message_says_busy(orig, busy):
    """Never "locked" in a query's parameters."""
    assert is_busy(OperationalError("UPDATE app_settings SET value = ?", ("locked",), orig)) is busy
    assert is_busy(RuntimeError("database is locked")) is False


BUSY_ANSWERS = [
    (delete_all, (503, "Not deleted: BitcoinTX was busy saving something else. Try again."),
     [("backend.services.wipe", logging.WARNING, "Deleting every transaction: the database is busy, nothing deleted")]),
    (apply_hourly, (503, "Not applied: BitcoinTX was busy saving something else. Try again."), []),
    (fill, False, []),
]


@pytest.mark.parametrize(("step", "said", "logged"), BUSY_ANSWERS, ids=["Delete All", "hourly apply", "timezone fill"])
def test_each_says_a_busy_database_in_its_own_words(session, database, one_to_apply, caplog, step, said, logged):
    with held(database), caplog.at_level(logging.WARNING):
        assert answer(step, session) == said
    assert [(r.name, r.levelno, r.getMessage()) for r in caplog.records if r.name.startswith("backend")] == logged
    assert not in_transaction(session)
    assert session.get(AppSetting, tax_time.SETTING_KEY) is None


@pytest.mark.parametrize("step", [delete_all, apply_hourly, fill], ids=["Delete All", "hourly apply", "timezone fill"])
def test_each_fails_loudly_in_a_session_with_its_own_transaction(session, one_to_apply, step):
    """Only a lock held elsewhere is busy."""
    session.execute(text("UPDATE app_settings SET key = key"))  # a write opens its transaction
    with pytest.raises(OperationalError, match="within a transaction"):
        step(session)


def test_delete_all_holds_the_lock_from_its_check(session, database, monkeypatch):
    seen = []
    real = wipe.refusal

    def check(db, *args):
        seen.append(locked_elsewhere(database))
        return real(db, *args)

    monkeypatch.setattr(wipe, "refusal", check)
    assert delete_all(session) is None
    assert seen == [True]
    assert not locked_elsewhere(database)


def test_the_hourly_apply_takes_the_lock_after_its_copy(session, database, one_to_apply, monkeypatch):
    seen = {}
    real = hourly_review.backup_sqlite

    def copy(*args, **kwargs):
        seen["copy"] = locked_elsewhere(database)
        return real(*args, **kwargs)

    def changes(db, *args):
        seen["changes"] = locked_elsewhere(database)
        return []  # edited meanwhile: nothing left to apply

    monkeypatch.setattr(hourly_review, "backup_sqlite", copy)
    monkeypatch.setattr(hourly_review, "_changes", changes)
    assert apply_hourly(session)["changed"] == []
    assert seen == {"copy": False, "changes": True}
    assert not locked_elsewhere(database)


def test_the_hourly_apply_holds_the_lock_to_its_save(session, database, monkeypatch):
    """Until the changes are saved, so an edit made meanwhile waits until
    after them (#387)."""
    tx_id = create_transaction_record(TransactionCreate(**DEPOSIT).model_dump(), session).id
    monkeypatch.setattr(hourly_review, "hourly_changes", lambda db, **_: [{"id": tx_id}])
    monkeypatch.setattr(hourly_review, "_changes", lambda db, *_: [{"id": tx_id, "values": {}, "moment": "hour"}])
    seen = []
    real = transaction.recalculate_all_transactions

    def recalculate(db):
        seen.append(locked_elsewhere(database))
        return real(db)

    monkeypatch.setattr(transaction, "recalculate_all_transactions", recalculate)
    assert [c["id"] for c in apply_hourly(session)["changed"]] == [tx_id]
    assert seen == [True]
    assert not locked_elsewhere(database)
    assert session.get(Transaction, tx_id).price_moment == "hour"


def test_the_timezone_fill_holds_the_lock_from_its_check_to_its_save(session, database, monkeypatch):
    seen = []
    for name in ("_never_chosen", "_ledger_is_empty", "set_tax_timezone"):
        real = getattr(tax_time, name)

        def step(*args, _real=real, _name=name):
            seen.append((_name, locked_elsewhere(database)))
            return _real(*args)

        monkeypatch.setattr(tax_time, name, step)
    assert fill(session) is True
    assert seen == [("_never_chosen", True), ("_ledger_is_empty", True), ("set_tax_timezone", True)]
    assert not locked_elsewhere(database)
    assert session.get(AppSetting, tax_time.SETTING_KEY).value == NY


@pytest.fixture
def browser(database, auth_client):
    """A browser logged in to the app over that database, whose saves wait
    WAIT for the write lock."""
    engine = create_engine(f"sqlite:///{database}", connect_args={"check_same_thread": False, "timeout": WAIT})
    sessions = sessionmaker(bind=engine)

    def override():
        db = sessions()
        try:
            yield db
        finally:
            db.close()

    previous = app.dependency_overrides[get_db]
    app.dependency_overrides[get_db] = override
    first_run.clear_code()
    client = TestClient(app)
    assert client.post("/api/login", json=default_login()).status_code == 200
    yield client
    first_run.clear_code()
    app.dependency_overrides[get_db] = previous
    engine.dispose()


CHANGES = {
    "save": lambda client, tx_id: client.post("/api/transactions", json=DEPOSIT),
    "edit": lambda client, tx_id: client.put(f"/api/transactions/{tx_id}", json={"amount": "200"}),
    "delete": lambda client, tx_id: client.delete(f"/api/transactions/{tx_id}"),
}


@pytest.mark.parametrize("change", list(CHANGES))
def test_a_save_that_waited_past_the_lock_answers_busy(browser, database, caplog, change):
    """#478: the transaction form's save made while an import held the lock
    answered the fixed 500 ("Something unexpected went wrong") and logged
    an ERROR, where the imports say busy; an edit and a deletion too."""
    tx_id = browser.post("/api/transactions", json=DEPOSIT).json()["id"]
    before = browser.get("/api/transactions").json()
    with held(database), caplog.at_level(logging.WARNING):
        r = CHANGES[change](browser, tx_id)
    assert (r.status_code, r.json()) == (503, {"detail": BUSY})
    said = f"{r.request.method} {r.request.url.path}: the database was busy, nothing changed"
    assert [(rec.name, rec.levelno, rec.getMessage()) for rec in caplog.records if rec.name.startswith("backend")] == [
        ("backend.unexpected_errors", logging.WARNING, said)]
    assert browser.get("/api/transactions").json() == before


READ_PATHS = ["/api/transactions", "/api/accounts/", "/api/calculations/accounts/balances"]


@pytest.mark.parametrize("path", READ_PATHS)
def test_a_read_that_waited_past_a_commit_says_busy_in_a_reads_words(browser, database, caplog, path):
    """#1037: a page that only reads, asked while a save's commit kept the
    database past the wait, answered the save's words ("…busy saving
    something else, and nothing was changed. Try again."), as if the user
    had tried to save something."""
    browser.post("/api/transactions", json=DEPOSIT)
    before = browser.get(path).json()
    with committing(database), caplog.at_level(logging.WARNING):
        r = browser.get(path)
    assert (r.status_code, r.json()) == (503, {"detail": BUSY_READ})
    assert BUSY_READ == "BitcoinTX is busy saving something: try again in a moment."
    assert [(rec.name, rec.levelno, rec.getMessage()) for rec in caplog.records if rec.name.startswith("backend")] == [
        ("backend.unexpected_errors", logging.WARNING, f"GET {path}: the database was busy, nothing read")]
    assert browser.get(path).json() == before


def test_a_save_that_waited_past_a_commit_keeps_the_saves_words(browser, database):
    """Only a read changes its words: a save still says nothing was changed."""
    with committing(database):
        r = browser.post("/api/transactions", json=DEPOSIT)
    assert (r.status_code, r.json()) == (503, {"detail": BUSY})


@pytest.mark.parametrize(("method", "said"), [("GET", BUSY_READ), ("HEAD", BUSY_READ), ("POST", BUSY), ("PUT", BUSY),
                                              ("PATCH", BUSY), ("DELETE", BUSY)])
def test_only_a_get_or_a_head_is_a_read(method, said):
    """The answer's own choice, whatever route was asked (the app answers no HEAD that reads the database)."""
    async def busy(scope, receive, send):
        raise OperationalError("SELECT 1", (), sqlite3.OperationalError("database is locked"))

    r = TestClient(UnexpectedErrorMiddleware(busy)).request(method, "/anything")
    assert r.status_code == 503
    assert method == "HEAD" or r.json() == {"detail": said}  # a HEAD's answer has no body
    assert r.headers["content-length"] == str(len(f'{{"detail":"{said}"}}'))
