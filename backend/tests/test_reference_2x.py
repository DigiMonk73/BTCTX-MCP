"""
An upgraded 2.x ledger (#1018): fixtures/reference_v2_0_3.db is the
reference test ledger as v2.0.3 saved it, seeded by that release's own
code, with this code's figures for it beside it
(fixtures/reference_v2_0_3_figures.json). A copy migrated to this code's
head and recalculated, as a user's first edit after upgrading would, must
give the same figures: the next migration has a 2.x ledger to prove itself
on, as test_reference_1x.py's is for 1.x. One pair per 2.x release from
v2.0.3 on (fixtures/make_reference_2x_db.py makes them; docs/RELEASING.md
says when).
"""

import importlib.util
import json
import shutil
import sqlite3
import sys
from pathlib import Path

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from backend.database import init_db
from backend.services import outbound
from backend.services.transaction import recalculate_all_transactions

FIXTURES = Path(__file__).parent / "fixtures"
RELEASES = sorted(FIXTURES.glob("reference_v2_*.db"))
SCRIPTS = Path(__file__).resolve().parents[2] / "scripts"
EACH = pytest.mark.parametrize("fixture", RELEASES, ids=[path.stem for path in RELEASES])


def _script(name: str, folder: Path = SCRIPTS):
    spec = importlib.util.spec_from_file_location(name, folder / f"{name}.py")
    module = importlib.util.module_from_spec(spec)
    sys.modules[name] = module  # a dataclass looks its module up there
    spec.loader.exec_module(module)
    return module


def q(path: Path, sql: str) -> list:
    con = sqlite3.connect(f"file:{path}?mode=ro", uri=True)  # never creates it
    try:
        return con.execute(sql).fetchall()
    finally:
        con.close()


def test_there_is_a_fixture_from_2_0_3_on():
    assert FIXTURES / "reference_v2_0_3.db" in RELEASES


@EACH
def test_the_upgraded_2x_ledger_keeps_its_figures(fixture, tmp_path, monkeypatch):
    # Price source off, as the figures were made (and test_seed_ledger.py's)
    async def find_prices(day, full):
        return {}, False

    monkeypatch.setattr("backend.services.price_history.find_prices", find_prices)
    monkeypatch.setattr(outbound, "_current", outbound.NetworkSettings(price_source="off"))
    reference_figures = _script("reference_figures")
    copy = tmp_path / "btctx.db"
    shutil.copyfile(fixture, copy)
    engine = create_engine(f"sqlite:///{copy}", connect_args={"check_same_thread": False})
    init_db(engine)
    with sessionmaker(bind=engine)() as db:
        recalculate_all_transactions(db)
        db.commit()
        now = reference_figures.figures(db)
    engine.dispose()
    kept = json.loads(fixture.with_name(f"{fixture.stem}_figures.json").read_text())
    # A figure a later version adds isn't in the release's file: not a move
    moved = list(reference_figures.differences(kept, now, allow_new=True))
    assert not moved, f"the upgraded {fixture.stem} ledger's figures moved:\n" + "\n".join(moved[:20])


@EACH
def test_the_fixture_holds_no_session_or_ai_key_hash(fixture):
    # The repository is public
    kept = q(fixture, "SELECT key, value FROM app_settings WHERE key IN ('open_sessions', 'mcp_key_sha256')")
    assert all(value in ("", None) for _, value in kept), kept


@EACH
def test_the_fixture_is_the_reference_ledger_as_its_release_knew_it(fixture):
    maker = _script("make_reference_2x_db", FIXTURES)
    seed_ledger = _script("seed_ledger")
    release = fixture.stem.removeprefix("reference_").replace("_", ".")
    rows = maker.rows_known_to(release, seed_ledger.LEDGER, seed_ledger.NOTES)
    # Seeded in the file's order, so in id order
    assert q(fixture, "SELECT type FROM transactions ORDER BY id") == [(row["type"],) for row in rows], (
        f"the reference ledger changed: rerun fixtures/make_reference_2x_db.py --release {release}")
    assert q(fixture, "SELECT username FROM users") == [(maker.USER,)]  # a test login, nothing real


@EACH
def test_the_fixture_was_written_by_its_release(fixture):
    """The release's own code recalculated it and says so (recalculated_by: its version, its schema's
    head, the tax timezone): a file made with later code would name that code."""
    version = fixture.stem.removeprefix("reference_v").replace("_", ".")
    [(by,)] = q(fixture, "SELECT value FROM app_settings WHERE key = 'recalculated_by'")
    assert by.split()[0] == version, by
    assert by.split()[1:] == [q(fixture, "SELECT version_num FROM alembic_version")[0][0], "UTC"], by


def test_a_row_marked_since_a_later_version_is_left_out(tmp_path):
    maker = _script("make_reference_2x_db", FIXTURES)
    ledger = tmp_path / "ledger.json"
    ledger.write_text(json.dumps({"transactions": [
        {"key": "old", "why": "a note"}, {"key": "of-2.0", "since": "2.0"}, {"key": "of-2.1", "since": "2.1"},
        {"key": "priced", "priced": True}]}))
    assert maker.rows_known_to("v2.0.3", ledger, ("why", "since", "priced")) == [{"key": "old"}, {"key": "of-2.0"}]
    assert [row["key"] for row in maker.rows_known_to("v2.1.0", ledger, ("why", "since", "priced"))] == [
        "old", "of-2.0", "of-2.1"]
