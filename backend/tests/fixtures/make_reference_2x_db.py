"""
Make a 2.x release's fixture database and its figures (#1018;
test_reference_2x.py): backend/tests/fixtures/reference_v2_0_3.db and
reference_v2_0_3_figures.json for v2.0.3, one pair per release from then on.
The next migration needs a ledger a 2.x release wrote to upgrade from, as
reference_1x.db is for 1.x (make_reference_1x_db.py, whose steps these are):

- the database: the reference test ledger as that release saved it. The
  release's own app, on a throwaway database, claims its install, sets the
  tax timezone to UTC, adds the ledger's accounts and takes every row of
  testdata/reference_ledger.json the release knows (a row marked "since" a
  later version is left out, and so are the "priced" rows, which need a
  stored price) through its API, with the price source off.
  Its session and AI-key hashes are then deleted and the file vacuumed: the
  repository is public.
- the figures: what the latest code (by default the commit this branch
  forked from develop) gives from a copy of that database migrated to its
  head and recalculated, as a user's first edit after upgrading would
  (scripts/reference_figures.py).

    .venv/bin/python backend/tests/fixtures/make_reference_2x_db.py \\
        [--release v2.0.3] [--figures-from <develop commit>]

Each side's code comes from git (git archive, into a temp folder), and this
file runs again on it in a process of its own. Run it once for each new 2.x
release (--release), and again with the same release when a figure is moved
on purpose or the reference ledger gains rows that release knows. Never
make a release's database with later code: its value is that the release's
code wrote it.
"""

from __future__ import annotations

import argparse
import json
import os
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))  # beside this file, however it was loaded (a test's import too)
import make_reference_1x_db as one_x  # noqa: E402  (the same steps: its helpers, never its release)

RELEASE = "v2.0.3"
FIXTURES = Path(__file__).resolve().parent
ROOT = FIXTURES.parents[2]
SCRIPTS = ROOT / "scripts"
USER, PASSWORD = "reference-2x", "reference-2x-password"  # a test login, nothing real


def database(release: str) -> Path:
    return FIXTURES / f"reference_{release.replace('.', '_')}.db"


def figures_file(release: str) -> Path:
    return FIXTURES / f"reference_{release.replace('.', '_')}_figures.json"


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("--release", default=RELEASE, help="the 2.x release whose code saves the ledger")
    parser.add_argument("--figures-from", help="the code whose figures are kept "
                        "(default: where this branch forked from origin/develop)")
    parser.add_argument("--seed", nargs=2, metavar=("WORK", "RELEASE"), help=argparse.SUPPRESS)
    parser.add_argument("--figures", metavar="WORK", help=argparse.SUPPRESS)
    args = parser.parse_args(argv)
    if args.seed:
        seed_inside(Path(args.seed[0]), args.seed[1])
    elif args.figures:
        one_x.figures_inside(Path(args.figures))
    else:
        make(args.release, args.figures_from or one_x._fork_point())
    return 0


def make(release: str, figures_from: str) -> None:
    with tempfile.TemporaryDirectory(prefix="btctx-reference-2x-") as tmp:
        work = Path(tmp)
        _run_on(release, work, "--seed", str(work), release)
        one_x.clear_secrets(work / "btctx.db")
        shutil.copyfile(work / "btctx.db", database(release))
        _run_on(figures_from, work, "--figures", str(work))
        shutil.copyfile(work / "figures.json", figures_file(release))
    print(f"{database(release).name} saved by {release}'s code; {figures_file(release).name} from {figures_from}'s")


def _run_on(ref: str, work: Path, *step: str) -> None:
    """This file again, in a child process whose `backend` is `ref`'s."""
    code = Path(tempfile.mkdtemp(prefix="code-", dir=work))
    # VERSION too: without it the release calls itself "unknown" in what it saves (recalculated_by)
    archive = subprocess.run(["git", "-C", str(ROOT), "archive", ref, "backend", "VERSION"], check=True,
                             capture_output=True)
    subprocess.run(["tar", "-x", "-C", str(code)], input=archive.stdout, check=True)
    (work / "dist").mkdir(exist_ok=True)  # the app serves no page here
    env = {k: v for k, v in os.environ.items() if not k.startswith("BTCTX_") and k != "DEBUG"}
    env.update(PYTHONPATH=str(code), DATABASE_FILE=str(work / step[0].strip("-") / "btctx.db"),
               BTCTX_FRONTEND_DIST=str(work / "dist"), LOG_LEVEL="ERROR")
    Path(env["DATABASE_FILE"]).parent.mkdir()
    subprocess.run([sys.executable, __file__, *step], cwd=code, env=env, check=True)


def seed_inside(work: Path, release: str) -> None:
    """In the child, on the release's code: the ledger's accounts and rows
    through its API, by this checkout's scripts/seed_ledger.py."""
    sys.path.append(str(SCRIPTS))  # after the release's code: scripts/ holds no backend
    from fastapi.testclient import TestClient
    import seed_ledger

    from backend.database import init_db
    from backend.main import app
    from backend.services import first_run, outbound, price_history

    asked = one_x._no_prices(price_history, outbound)
    init_db()
    client = TestClient(app)
    seed_ledger.log_in(client, USER, PASSWORD, first_run.ensure_code())
    zone = client.put("/api/settings/tax-timezone", json={"timezone": "UTC", "chosen": True})
    assert zone.status_code == 200, zone.text
    seed_ledger.seed(client, rows=rows_known_to(release, seed_ledger.LEDGER, seed_ledger.NOTES),
                     accounts=seed_ledger.ledger_accounts())
    assert not asked, f"the release asked for prices: {asked}"
    shutil.copyfile(os.environ["DATABASE_FILE"], work / "btctx.db")


def rows_known_to(release: str, ledger: Path, notes: tuple[str, ...]) -> list[dict]:
    """The ledger's rows a release knows, as the API takes them: every row
    but one marked "since" a later version ("since": "2.1" is not
    v2.0.3's) or "priced" (seed_ledger.ledger_rows, which reads no "since")."""
    def version(text: str) -> tuple[int, ...]:
        return tuple(int(part) for part in text.lstrip("v").split("-")[0].split("."))

    rows = json.loads(Path(ledger).read_text())["transactions"]
    return [{k: v for k, v in row.items() if k not in notes} for row in rows
            if not row.get("priced") and version(row.get("since", "0")) <= version(release)]


if __name__ == "__main__":
    sys.exit(main())
