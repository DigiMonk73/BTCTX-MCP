"""
Shared pytest fixtures for BTCTX test suite.

Uses FastAPI TestClient with an isolated temporary database so tests
never touch the production database.
"""

import logging
import os
import pytest
import shutil
import subprocess
import sys
import tempfile
from contextlib import contextmanager
from datetime import datetime, timezone
from decimal import Decimal
from sqlalchemy import create_engine, text
from sqlalchemy.orm import sessionmaker
from fastapi.testclient import TestClient

from backend.database import get_db, scratch_copy, seed_defaults
from backend.migrate import upgrade_database
from backend.main import app

# Import all models so Base.metadata knows about them
from backend.models.user import User          # noqa: F401
from backend.models.account import Account    # noqa: F401
from backend.models.transaction import (      # noqa: F401
    Transaction, LedgerEntry, BitcoinLot, LotDisposal,
)


def _drop_git_repository_variables() -> None:
    """Run from a git hook or `git rebase --exec`, the suite inherits the
    variables naming that repository (GIT_DIR in a worktree): the tests that
    build throwaway repositories would `git init` it instead, setting
    core.bare = true and breaking every checkout."""
    if shutil.which("git"):
        names = subprocess.run(
            ["git", "rev-parse", "--local-env-vars"], capture_output=True, text=True
        ).stdout.split()
        for name in names:
            os.environ.pop(name, None)


_drop_git_repository_variables()

LOGIN_CREDS = {"username": "admin", "password": "password"}
# The address the Mac app's window and connector use: in Mac mode the backend
# answers no other (security_headers.LocalAddressOnlyMiddleware)
MAC_APP_HOST = {"Host": "127.0.0.1:8765"}


def default_login() -> dict:
    """admin/password plus the setup code the default login needs on a fresh
    install (backend/services/first_run.py)."""
    from backend.services import first_run

    return {**LOGIN_CREDS, "setup_code": first_run.ensure_code()}

# Deterministic BTC prices for the whole test session. Tests must never depend
# on the price sites being reachable (CI runners, offline laptops). Individual
# tests can still stub their own values on top (stub_daily_prices).
# Set BTCTX_LIVE_PRICES=1 to exercise the real price sites.
STUB_HISTORICAL_USD = 50000.0
STUB_CURRENT_USD = 60000.0


def price_finder(price_for):
    """
    A stand-in for price_history.find_prices: every missing day gets
    price_for(day) (a number, None for no price, or an exception to raise).
    """
    async def find_prices(day, full):
        usd = price_for(day)
        if usd is None:
            return {}, False
        return {day: (Decimal(str(usd)).quantize(Decimal("0.01")), "stub")}, False

    return find_prices


def stub_daily_prices(monkeypatch, price_for):
    monkeypatch.setattr("backend.services.price_history.find_prices", price_finder(price_for))


def stub_prices_at(monkeypatch, price_for, moment="hour"):
    """Every valuation (services/hourly_prices.price_at) gets price_for(when)
    as its hour's price (or its day's, with moment="day"), asked afresh each
    time: nothing is stored, so a test sees whether a value is priced again."""
    from backend.services import hourly_prices

    def price_at(db, when):
        hour = hourly_prices.hour_of(when)
        at = datetime.fromtimestamp(hour if moment == "hour" else hour // 86400 * 86400, tz=timezone.utc)
        return hourly_prices.Priced(Decimal(str(price_for(when))).quantize(Decimal("0.01")), moment, at)

    monkeypatch.setattr(hourly_prices, "price_at", price_at)


@pytest.fixture(autouse=True)
def _no_unhandled_error(request, caplog):
    """An error no route handled is answered as a 500 and logged by type
    (backend/unexpected_errors.py), no longer raised in the test client: a
    test fails on one all the same, unless it makes one on purpose (the
    unexpected_error mark), so a crash isn't hidden behind an answer the
    test throws away (#433's review)."""
    yield
    if request.node.get_closest_marker("unexpected_error"):
        return
    caught = [r.getMessage() for phase in ("setup", "call", "teardown") for r in caplog.get_records(phase)
              if r.name == "backend.unexpected_errors" and r.levelno >= logging.ERROR]
    assert not caught, f"An error no route handled: {caught} (its trace: LOG_LEVEL=DEBUG)"


@pytest.fixture(autouse=True, scope="session")
def _stub_price_apis():
    if os.environ.get("BTCTX_LIVE_PRICES") == "1":
        yield
        return

    async def current():
        return {"USD": STUB_CURRENT_USD, "source": "kraken", "at": "2026-01-01T00:00:00Z"}

    async def no_hours(hour, files_end, stored):
        return {}

    import backend.services.bitcoin as bitcoin
    import backend.services.hourly_prices as hourly_prices
    import backend.services.price_history as price_history

    with pytest.MonkeyPatch.context() as mp:
        mp.setattr(price_history, "find_prices", price_finder(lambda day: STUB_HISTORICAL_USD))
        mp.setattr(bitcoin, "get_current_price", current)
        # No hourly prices from a source, and no download of the year files:
        # valuations at the hour fall back to the stubbed day's price.
        mp.setattr(hourly_prices, "find_hours", no_hours)
        mp.setattr(hourly_prices, "start_download", lambda: False)
        yield


@pytest.fixture(autouse=True, scope="session")
def _first_run_files(tmp_path_factory):
    """The first-run setup code file goes to a temp folder, never next to
    the database DATABASE_FILE names (backend/services/first_run.py)."""
    from backend.services import first_run

    with pytest.MonkeyPatch.context() as mp:
        mp.setattr(first_run, "DATA_DIR", str(tmp_path_factory.mktemp("data")))
        yield


@pytest.fixture(autouse=True, scope="session")
def _no_hourly_price_files(tmp_path_factory):
    """The hourly price files are looked for in an empty temp folder, never
    next to the database DATABASE_FILE names (services/hourly_prices.py)."""
    from backend.services import hourly_prices

    with pytest.MonkeyPatch.context() as mp:
        mp.setattr(hourly_prices, "DATA_DIR", str(tmp_path_factory.mktemp("no-price-files")))
        yield


@pytest.fixture(autouse=True, scope="session")
def _no_draft_forms(tmp_path_factory):
    """IRS draft forms are looked for in empty temp folders, never next to
    the database DATABASE_FILE names, and without the shipped preview, so
    the years offered don't depend on the date (services/reports/
    draft_forms.py); a test that wants drafts points DATA_DIR or
    SHIPPED_DIR at its own."""
    from backend.services.reports import draft_forms

    with pytest.MonkeyPatch.context() as mp:
        mp.setattr(draft_forms, "DATA_DIR", str(tmp_path_factory.mktemp("no-drafts")))
        mp.setattr(draft_forms, "SHIPPED_DIR", tmp_path_factory.mktemp("no-shipped-drafts"))
        yield


# "This tax year" in the tests (services/tax_time.current_tax_year, the one
# clock, 2.0 plan 5.15): no year a test saves is before it, since the app
# refuses a date before 3 January 2009
PINNED_TAX_YEAR = 2009


@pytest.fixture(autouse=True, scope="session")
def _pinned_tax_year():
    """
    "This tax year" is 2009 for the whole session, so no save a test makes
    meets the past-year warning (5.8), a module's ledger set up before its
    tests included, and the suite doesn't change on its own every 1 January.
    A test of the warning sets the year with `tax_year`.
    """
    from backend.services import tax_time

    with pytest.MonkeyPatch.context() as mp:
        mp.setattr(tax_time, "current_tax_year", lambda tz: PINNED_TAX_YEAR)
        yield


@pytest.fixture
def tax_year(monkeypatch):
    """Sets "this tax year" for one test of the past-year warning: tax_year(2026)."""
    from backend.services import tax_time

    def set_year(year: int) -> None:
        monkeypatch.setattr(tax_time, "current_tax_year", lambda tz: year)

    return set_year


@pytest.fixture(autouse=True)
def _fresh_login_throttle():
    """Failed logins in one test never make another wait (login_throttle.py)."""
    from backend.services import login_throttle

    login_throttle.reset()
    yield
    login_throttle.reset()


@pytest.fixture(autouse=True)
def _public_price_source():
    """
    Tests run with the public price source chosen (a fresh install has none
    until the owner picks) and with fresh download timers.
    """
    from backend.services import hourly_prices, outbound, price_history, price_status

    saved = outbound._current
    outbound._current = outbound.NetworkSettings(price_source="public")
    price_history.reset_state()
    hourly_prices.reset_state()
    price_status.reset()
    yield
    outbound._current = saved


@pytest.fixture(autouse=True)
def _empty_price_history(request):
    """Each test starts with no stored BTC prices, so a price a test stubs
    isn't hidden by one an earlier test stored for the same day."""
    if "test_engine" in request.fixturenames:
        empty_price_history(request.getfixturevalue("test_engine"))
    yield


def empty_price_history(engine):
    """No stored BTC prices and no full download done, as on a fresh install
    (prices found are kept at once, #364: a rollback doesn't undo them)."""
    from backend.services.price_history import HISTORY_FLAG

    with engine.begin() as con:
        con.execute(text("DELETE FROM btc_price_daily"))
        con.execute(text("DELETE FROM btc_price_hourly"))
        con.execute(text("DELETE FROM app_settings WHERE key = :key"), {"key": HISTORY_FLAG})


def init_test_db(engine):
    """Build the schema with the real migrations (not create_all) and seed
    the default admin/password user and the six fixed accounts, exactly as a
    fresh install does at startup."""
    upgrade_database(engine, backup=False)
    seed_defaults(engine)


@contextmanager
def keep_in_use(engine, carry_over):
    """
    For a test's stand-in for services.backup.restore_backup: the block
    changes the test database as a backup's would, then what the install
    keeps is written into it through the carry-over the restore route
    passes, read from the database as it was before the block, as
    restore_backup reads it from the live database just before the
    restored one replaces it.
    """
    from sqlalchemy.orm import Session

    with Session(engine) as db, scratch_copy(db) as live:
        yield
        with Session(engine) as restored:
            carry_over(live, restored)


def temp_db_file() -> str:
    """A database path in a temp folder of its own: the copies BitcoinTX keeps
    next to its database (backups/: before a delete, the AI's) go there, not
    into the shared temp folder. remove_temp_db() deletes it all."""
    return os.path.join(tempfile.mkdtemp(prefix="btctx-test-"), "btctx.db")


def remove_temp_db(path: str) -> None:
    shutil.rmtree(os.path.dirname(path), ignore_errors=True)


# The session's shared test database, once a test has asked for it: what
# _no_rows_left looks at after every test, also after one that reaches it
# through the app without asking for a fixture (auth_client leaves the app
# on it for the rest of the run)
_shared_engine = None


@pytest.fixture(scope="session")
def test_engine():
    """Create a temporary SQLite database for the entire test session."""
    global _shared_engine
    path = temp_db_file()
    engine = create_engine(
        f"sqlite:///{path}",
        connect_args={"check_same_thread": False},
    )
    init_test_db(engine)
    _shared_engine = engine
    yield engine
    _shared_engine = None
    engine.dispose()
    remove_temp_db(path)


@pytest.fixture(scope="session")
def auth_client(test_engine, _stub_price_apis):
    """Authenticated TestClient using an isolated test database."""
    TestSessionLocal = sessionmaker(bind=test_engine)

    def override_get_db():
        db = TestSessionLocal()
        try:
            yield db
        finally:
            db.close()

    app.dependency_overrides[get_db] = override_get_db
    client = TestClient(app)
    r = client.post("/api/login", json=default_login())
    assert r.status_code == 200, f"TestClient login failed: {r.status_code} {r.text}"
    yield client
    app.dependency_overrides.clear()


@pytest.fixture
def emptied_ledger(auth_client):
    """
    The session's shared ledger with no transactions, before the test and
    after it. A pytest-xdist worker is handed tests one by one, not file by
    file, so rows a test leaves are met by whichever test that worker runs
    next (#1062, #1074): a test that saves into the shared ledger takes
    this, or marks its file with it. Yields the logged-in client.
    """
    def empty() -> None:
        r = auth_client.delete("/api/transactions/delete_all?confirm=DELETE")
        assert r.status_code in (200, 204), r.text

    empty()
    yield auth_client
    empty()


def _ledger_rows() -> tuple[int, int]:
    """How many transactions the shared ledger holds and the newest one's
    id; none while no test has made the shared database."""
    if _shared_engine is None:
        return 0, 0
    with _shared_engine.connect() as conn:
        count, newest = conn.execute(text("SELECT COUNT(*), COALESCE(MAX(id), 0) FROM transactions")).one()
    return count, newest


@pytest.fixture(autouse=True)
def _no_rows_left():
    """
    A test that leaves transactions of its own in the shared ledger fails
    here, by name (#1074), where before the test that met them failed
    one day, by chance (#1062). Only its own, told by how many there are
    and the newest one's id: a test that ran among rows a wider fixture
    keeps for its file changed neither and passes.
    """
    before = _ledger_rows()
    yield
    after = _ledger_rows()
    if after[0] and after != before:
        pytest.fail(
            f"The test database every test of this run shares held {before[0]} transaction(s) before this "
            f"test and {after[0]} after it. A test that saves transactions takes the emptied_ledger fixture, "
            "or a database of its own (fresh_app).", pytrace=False)


@pytest.fixture
def ai_key_headers(auth_client):
    """
    An AI key made the Docker/StartOS way (Settings, logged in) with AI access
    on, as request headers; revoked and switched off afterwards.
    """
    assert auth_client.put("/api/settings/ai-access", json={"on": True}).status_code == 200
    r = auth_client.post("/api/settings/ai-key")
    assert r.status_code == 200, r.text
    yield {"Authorization": f"Bearer {r.json()['key']}"}
    auth_client.delete("/api/settings/ai-key")
    auth_client.put("/api/settings/ai-access", json={"on": False})


@pytest.fixture
def fresh_app(auth_client):
    """
    The app on a database of its own, as a fresh install has it (the default
    admin/password login), for tests that change the login; no setup code
    file before or after. Yields the sessionmaker of that database.
    """
    from backend.services import first_run

    path = temp_db_file()
    engine = create_engine(f"sqlite:///{path}", connect_args={"check_same_thread": False})
    init_test_db(engine)
    Session = sessionmaker(bind=engine)

    def override():
        db = Session()
        try:
            yield db
        finally:
            db.close()

    previous = app.dependency_overrides[get_db]
    app.dependency_overrides[get_db] = override
    first_run.clear_code()
    yield Session
    first_run.clear_code()
    app.dependency_overrides[get_db] = previous
    engine.dispose()
    remove_temp_db(path)


@pytest.fixture
def opened_or_fetched():
    """Every file the test opens and every URL request, name lookup and
    connection it makes, as (event, what) pairs. Python raises an audit
    event for each, whichever library makes the call (ReportLab's readers
    included), so this sees what a mock of one function would miss. A hook
    can't be removed: it is added once and records only for a test that
    asks."""
    if not _audit["hooked"]:
        sys.addaudithook(_record_audit_event)
        _audit["hooked"] = True
    _audit["seen"] = seen = []
    yield seen
    _audit["seen"] = None


AUDITED_EVENTS = ("open", "urllib.Request", "socket.getaddrinfo", "socket.connect")
_audit = {"hooked": False, "seen": None}


def _record_audit_event(event: str, args: tuple) -> None:
    seen = _audit["seen"]
    if seen is not None and event in AUDITED_EVENTS:
        # socket.connect's first argument is the socket, its second the address
        seen.append((event, str(args[1] if event == "socket.connect" else args[0])))


@pytest.fixture(scope="session")
def test_db(test_engine):
    """Direct SQLAlchemy session for tests that need DB access."""
    TestSessionLocal = sessionmaker(bind=test_engine)
    db = TestSessionLocal()
    yield db
    db.close()


