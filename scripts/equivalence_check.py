#!/usr/bin/env python3
"""
Before/after check for a change that must not change behaviour.

Snapshots everything BitcoinTX produces for a set of ledgers: database rows,
API answers, Form 8949 / Schedule D field values, report PDFs (bytes and
text), CSV files, import previews, MCP tool outputs and every error message
from a set of bad inputs (scripts/equivalence_snapshot.py). It does so for a
release, checked out in a temporary git worktree, and for this checkout,
then compares the two. The snapshot code always comes from this checkout;
only the app code differs.

    python scripts/equivalence_check.py                  # against the last release
    python scripts/equivalence_check.py --against origin/develop
    python scripts/equivalence_check.py --bench          # recalculation time too

Both of those snapshots are taken with the libraries installed now, so a
library update shows only between two snapshots of this checkout, one kept
under each set of libraries (docs/TESTING.md):

    python scripts/equivalence_check.py --keep /tmp/before    # the old libraries installed
    python scripts/equivalence_check.py --keep /tmp/after     # the new ones
    python scripts/equivalence_check.py --compare-kept /tmp/before /tmp/after

Snapshots are kept in .equivalence/ (gitignored); the release's is reused
while the snapshot code, the installed libraries and today's date in each
ledger's tax timezone are unchanged, and both are taken again when one of
those dates changes during the run. Exit status 1 on any difference, or
when recalculation is more than 5% slower; 2 when a snapshot can't be taken
or the two can't be compared, said in plain words.
"""

import argparse
import difflib
import hashlib
import json
import os
import platform
import re
import shutil
import sqlite3
import subprocess
import sys
import tempfile
import zlib
from datetime import datetime
from importlib import metadata
from pathlib import Path
from zoneinfo import ZoneInfo

import equivalence_inputs as inputs

ROOT = Path(__file__).resolve().parents[1]
STORE = ROOT / ".equivalence"
SLOWER_ALLOWED = 1.05
DIFF_LINES = 40
# Text only the API docs show (served with DEBUG): a difference is printed,
# not counted. MCP tool descriptions are not here: the AI reads them.
DOCS_ONLY = {("meta", "openapi_descriptions")}
# A snapshot's files that hold none of what the app produces: how it was
# taken, and the recalculation time (compared apart, with --bench).
ABOUT, BENCH = "about.json", "bench.json"
CANNOT_COMPARE = 2
# What a snapshot was taken with, as about.json names it (beside "packages").
TAKEN_WITH = ("code", "python", "sqlite", "zlib", "machine")
RELEASE_TAG = re.compile(r"v\d+\.\d+\.\d+(-[0-9A-Za-z.]+)?")


class CannotCompare(Exception):
    """A snapshot that can't be taken, or two that can't be compared: its
    text is for whoever ran the check, and the exit status is 2, never the
    1 of a difference found."""


class DidNotRun(CannotCompare):
    """The snapshot's own process failed: its error is already on the screen."""


def main() -> int:
    args = _arguments()
    if args.command == "snapshot":
        return _snapshot(Path(args.root), Path(args.out), args.bench)
    try:
        return _run(args)
    except CannotCompare as why:
        print(f"\n{why}", file=sys.stderr)
        return CANNOT_COMPARE


def _arguments():
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("command", nargs="?", default="compare", choices=("compare", "snapshot"))
    what = parser.add_mutually_exclusive_group()
    what.add_argument("--against", help="the git ref to compare with (the last release if not given)")
    what.add_argument("--keep", metavar="FOLDER",
                      help="only take this checkout's snapshot, under the libraries installed now, into FOLDER")
    what.add_argument("--compare-kept", nargs=2, metavar=("BEFORE", "AFTER"),
                      help="compare two snapshots --keep took, one under each set of libraries")
    parser.add_argument("--bench", action="store_true", help="also time a full recalculation")
    parser.add_argument("--fresh", action="store_true", help="retake the release's snapshot")
    parser.add_argument("--root", default=str(ROOT), help=argparse.SUPPRESS)
    parser.add_argument("--out", help=argparse.SUPPRESS)
    return parser.parse_args()


def _run(args) -> int:
    # Folders in full: the snapshot's own process runs from the checkout,
    # where a relative one would be another folder.
    if args.keep is not None:
        return _keep(Path(args.keep).resolve(), args.bench)
    if args.compare_kept:
        before, after = (Path(folder).resolve() for folder in args.compare_kept)
        old, new = _about_kept(before), _about_kept(after)
        _refuse_unlike(old, new)
        _say_what_differs(old, new)
        return _compare(before, after, args.bench)
    ref = args.against or _last_release()
    print(f"Comparing this checkout with {ref}{'' if args.against else ', the last release'}.", flush=True)
    base, here = _both_snapshots(ref, args.bench, args.fresh)
    return _compare(base, here, args.bench)


def _last_release() -> str:
    """The highest version tag in this checkout's history, a pre-release
    or a package revision (vX.Y.Z-1) counted below its release. Never a fixed release: the snapshot code
    comes to ask an old one for what it doesn't have (a table, a ledger
    with chosen coins), and its snapshot stops running (#1064). By version,
    not by nearness: a 1.x release merged in last is not 2.0's latest."""
    tags = _git("-c", "versionsort.suffix=-", "tag", "--merged", "HEAD", "--sort=-v:refname", "--list", "v[0-9]*")
    releases = [tag for tag in tags.split() if RELEASE_TAG.fullmatch(tag)]
    if not releases:
        raise CannotCompare("No release tag (v1.2.3) in this checkout's history: fetch the tags (git fetch --tags; "
                            "in a shallow clone, git fetch --unshallow too), or name what to compare with (--against).")
    return releases[0]


def _both_snapshots(ref: str, bench: bool, fresh: bool) -> tuple[Path, Path]:
    """
    The release's snapshot and this checkout's, on the same date in every
    ledger's tax timezone. A report prints that date, and a coin choice the
    day it was saved, so a midnight in one of those zones while the two were
    taken showed as a difference no change made (#661): both are taken
    again, the release's under the new date.
    """
    while True:
        dates = _dates_today()
        base = _baseline_snapshot(ref, bench, fresh)
        here = _take(ROOT, STORE / "working", bench)
        if _dates_today() == dates:
            return base, here
        print("A midnight in a ledger's tax timezone fell during the snapshots: taking both again.", flush=True)


def _baseline_snapshot(ref: str, bench: bool, fresh: bool) -> Path:
    """The release's snapshot, taken in a temporary worktree of `ref`."""
    commit = _commit(ref)
    out = STORE / f"{commit[:12]}-{_snapshot_code_digest()}-{_environment_digest()}-{_dates_today()}"
    if fresh or not (out / "done").exists() or (bench and not (out / BENCH).exists()):
        parent = Path(tempfile.mkdtemp(prefix="btctx-baseline-"))
        worktree = parent / "checkout"
        _git("worktree", "add", "--detach", str(worktree), commit)
        try:
            _take(worktree, out, bench)
        except DidNotRun:
            raise DidNotRun(
                f"The snapshot of {ref} did not run: its error is above. This checkout's snapshot code may ask "
                "it for what it doesn't have, or it may need a library that isn't installed. Compare with a "
                "later version (--against; the last release if not given)."
            ) from None
        finally:
            _git("worktree", "remove", "--force", str(worktree))
            shutil.rmtree(parent, ignore_errors=True)
    return out


def _commit(ref: str) -> str:
    try:
        return _git("rev-parse", f"{ref}^{{commit}}").strip()
    except subprocess.CalledProcessError:
        raise CannotCompare(f"git knows no commit named {ref}: fetch it, or name another (--against).") from None


def _keep(out: Path, bench: bool) -> int:
    """This checkout's snapshot under the libraries installed now, kept in
    `out` for --compare-kept, on one date in every ledger's tax timezone
    (as _both_snapshots: a report prints that date)."""
    if out.exists() and (not out.is_dir() or any(out.iterdir())):
        raise CannotCompare(f"{out} already holds something: --keep takes a new or an empty folder.")
    while True:
        dates = _dates_today()
        _take(ROOT, out, bench)
        if _dates_today() == dates:
            break
        print("A midnight in a ledger's tax timezone fell during the snapshot: taking it again.", flush=True)
    print(f"\nKept in {out}. Take the other before the next midnight in a ledger's tax timezone, "
          "then: --compare-kept BEFORE AFTER")
    return 0


def _about_kept(folder: Path) -> dict:
    """How the snapshot kept in `folder` was taken."""
    try:
        about = json.loads((folder / ABOUT).read_text())
    except (OSError, ValueError):
        about = None
    told = isinstance(about, dict) and {*TAKEN_WITH, "snapshot_code", "dates"} <= set(about)
    if not (told and isinstance(about.get("packages"), dict) and (folder / "done").exists()):
        raise CannotCompare(f"{folder} holds no finished snapshot: --keep takes one.")
    return {**about, "folder": str(folder)}


def _refuse_unlike(old: dict, new: dict) -> None:
    """Refuses two kept snapshots that can't show what the libraries
    change: one folder given twice, or two that would differ whatever the
    libraries (other snapshot code or test ledgers, or another date printed
    on every report)."""
    if Path(old["folder"]).samefile(new["folder"]):
        raise CannotCompare(f"{old['folder']} was given twice: a snapshot never differs from itself.")
    if old["snapshot_code"] != new["snapshot_code"]:
        raise CannotCompare(
            "The two snapshots were taken with different snapshot code or test ledgers (scripts/equivalence_*.py, "
            "testdata/reference_ledger.json): take both from checkouts where those are the same.")
    if old["dates"] != new["dates"]:
        raise CannotCompare(
            f"The two snapshots were taken on different dates ({old['dates']} and {new['dates']}, in the ledgers' "
            "tax timezones), and a report prints its date: take both again before the next midnight in any of them.")


def _say_what_differs(old: dict, new: dict) -> None:
    """Prints what each kept snapshot is of and what the two were taken
    with that differs, so the comparison below is seen to be of that and
    nothing else, never of a pair left from an earlier day."""
    print(f"Before: {old['folder']} (code {old['code']})\nAfter:  {new['folder']} (code {new['code']})")
    print(f"Taken on {' / '.join(sorted(set(old['dates'].split('_'))))} in the ledgers' tax timezones.")
    nothing = ["Nothing differs in how the two were taken: a difference below is no library's."]
    for line in _environment_changes(old, new) or nothing:
        print(f"  {line}")
    print(flush=True)


def _environment_changes(old: dict, new: dict) -> list[str]:
    """One line for each thing two snapshots were taken with that differs."""
    lines = [f"{name}: {old[name]} → {new[name]}" for name in TAKEN_WITH if old[name] != new[name]]
    before, after = old["packages"], new["packages"]
    for name in sorted(set(before) | set(after)):
        if before.get(name) != after.get(name):
            lines.append(f"{name}: {before.get(name, 'not installed')} → {after.get(name, 'not installed')}")
    return lines


def _dates_today() -> str:
    """
    Today's date in each of the ledgers' tax timezones, which a snapshot taken
    now holds: a report prints the date in its ledger's zone, and a ledger's
    reports run to this year there. So a baseline is reused only while every
    one of those dates is unchanged, never across a midnight in one (#630).
    """
    return "_".join(datetime.now(ZoneInfo(zone)).date().isoformat() for zone in inputs.ZONES)


def _snapshot_code_digest() -> str:
    """Changes when the snapshot code or its ledger does, so an old snapshot isn't reused."""
    digest = hashlib.sha256()
    for name in ("equivalence_check.py", "equivalence_snapshot.py", "equivalence_inputs.py",
                 "equivalence_ledgers_1x.py"):
        digest.update((ROOT / "scripts" / name).read_bytes())
    digest.update((ROOT / "testdata" / "reference_ledger.json").read_bytes())
    return digest.hexdigest()[:8]


def _environment() -> dict:
    """The Python, SQLite, zlib and installed libraries a snapshot taken
    now is made with. A library's update changes what a snapshot holds (how
    a PDF is written or read back) while the code stays the same, so a kept
    snapshot is reused only under the same ones (#1064). Every version
    found is named: an upgrade can leave the old one's folder beside the
    new one's, and which of the two lists first says nothing of which is
    imported."""
    found: dict[str, set[str]] = {}
    for dist in metadata.distributions():
        if dist.metadata.get("Name"):
            name = re.sub(r"[-_.]+", "-", dist.metadata["Name"]).lower()
            found.setdefault(name, set()).add(dist.metadata.get("Version") or "no version")
    return {
        "python": platform.python_version(),
        "sqlite": sqlite3.sqlite_version,
        "zlib": zlib.ZLIB_RUNTIME_VERSION,
        "machine": f"{sys.platform} {platform.machine()}",
        "packages": {name: " and ".join(sorted(versions)) for name, versions in sorted(found.items())},
    }


def _environment_digest() -> str:
    return hashlib.sha256(json.dumps(_environment(), sort_keys=True).encode()).hexdigest()[:8]


def _take(root: Path, out: Path, bench: bool) -> Path:
    """Runs the snapshot of `root`'s code in a process of its own, into an
    emptied `out`: nothing an earlier snapshot left there is compared, and
    its "done" never vouches for one that failed part way."""
    print(f"Snapshot of {root} ...", flush=True)
    _empty(out)
    code = _code(root)  # before `out` holds anything: kept inside the checkout, it would be a change itself
    command = [sys.executable, str(Path(__file__).resolve()), "snapshot", "--root", str(root), "--out", str(out)]
    if bench:
        command.append("--bench")
    if subprocess.run(command, cwd=root).returncode:
        raise DidNotRun(f"The snapshot of {root} did not run: its error is above.")
    about = {"code": code, "snapshot_code": _snapshot_code_digest(), "dates": _dates_today(), **_environment()}
    (out / ABOUT).write_text(json.dumps(about, indent=1) + "\n")
    (out / "done").touch()
    return out


def _empty(out: Path) -> None:
    """Removes what `out` holds, never the folder: it may be the one the
    check was started in."""
    try:
        for item in out.iterdir() if out.is_dir() else ():
            if item.is_dir() and not item.is_symlink():
                shutil.rmtree(item)
            else:
                item.unlink()
    except OSError as error:
        raise CannotCompare(f"{out} can't be emptied for a new snapshot: {error.strerror or error}.") from None


def _code(root: Path) -> str:
    """`root`'s commit and, where its files aren't that commit's, the id of
    the tree they would make, untracked files included: two checkouts
    changed differently are never "the same code". Through an index of its
    own, so the checkout's is left as it was, and by git's own hashing: a
    changed PDF is no text to read."""
    commit = _git("rev-parse", "HEAD", cwd=root).strip()[:12]
    with tempfile.TemporaryDirectory(prefix="btctx-index-") as folder:
        index = {**os.environ, "GIT_INDEX_FILE": str(Path(folder) / "index")}
        _git("read-tree", "HEAD", cwd=root, env=index)
        _git("add", "--all", cwd=root, env=index)
        tree = _git("write-tree", cwd=root, env=index).strip()
    if tree == _git("rev-parse", "HEAD^{tree}", cwd=root).strip():
        return commit
    return f"{commit} with uncommitted changes (tree {tree[:8]})"


def _snapshot(root: Path, out: Path, bench: bool) -> int:
    """In the child process: `root`'s code first on the path, throwaway
    folders for everything the app writes, then the snapshot."""
    work = Path(tempfile.mkdtemp(prefix="btctx-snapshot-"))
    (work / "dist").mkdir()
    os.environ.update({
        "DATABASE_FILE": str(work / "btctx.db"),
        "BTCTX_FRONTEND_DIST": str(work / "dist"),
        "LOG_LEVEL": "ERROR",
    })
    for name in ("BTCTX_TIMEZONE", "BTCTX_PRICE_SOURCE", "DEBUG"):
        os.environ.pop(name, None)
    sys.path[:0] = [str(root), str(root / "mcp_server")]

    import equivalence_snapshot

    try:
        equivalence_snapshot.take(out, work, bench)
    finally:
        shutil.rmtree(work, ignore_errors=True)  # the throwaway database and files
    return 0


def _compare(base: Path, here: Path, bench: bool) -> int:
    """Every file either snapshot holds: one that only the second has is a
    difference too, and nothing compared is never "No difference"."""
    names = sorted({path.name for side in (base, here) for path in side.glob("*.json")} - {ABOUT, BENCH})
    if not names:
        raise CannotCompare(f"Nothing to compare: neither {base} nor {here} holds a snapshot's files.")
    if bench:
        for side in (base, here):
            if not (side / BENCH).exists():
                raise CannotCompare(f"{side} was taken without --bench: no recalculation time to compare.")
    differences = sum(_compare_file(base / name, here / name) for name in names)
    if bench:
        differences += _compare_bench(base / BENCH, here / BENCH)
    print("\nNo difference." if not differences else f"\n{differences} difference(s).")
    return 1 if differences else 0


def _compare_file(before: Path, after: Path) -> int:
    """Differences per top-level entry, each shown as a short diff."""
    for side, path in (("before", before), ("after", after)):
        if not path.exists():
            print(f"✗ {path.name}: missing {side}")
            return 1
    old, new = json.loads(before.read_text()), json.loads(after.read_text())
    if not old and not new:  # every file of a snapshot holds entries: an empty check is no pass
        print(f"✗ {before.name}: empty before and after")
        return 1
    differences = 0
    for key in sorted(set(old) | set(new)):
        # An entry one side lacks is no entry holding nothing (null)
        old_lines, new_lines = (_lines(side[key]) if key in side else [] for side in (old, new))
        if old_lines == new_lines:  # as text, so a change of key order counts
            continue
        if (before.stem, key) in DOCS_ONLY:
            print(f"~ {before.stem} → {key} (API docs text only, not counted)")
        else:
            differences += 1
            print(f"✗ {before.stem} → {key}")
        diff = difflib.unified_diff(old_lines, new_lines, "before", "after", lineterm="", n=2)
        for line in list(diff)[:DIFF_LINES]:
            print(f"    {line}")
    if not differences:
        print(f"✓ {before.stem}")
    return differences


def _lines(value) -> list:
    return json.dumps(value, indent=1, default=str, ensure_ascii=False).splitlines()


def _compare_bench(before: Path, after: Path) -> int:
    old, new = json.loads(before.read_text())["fastest"], json.loads(after.read_text())["fastest"]
    ratio = new / old
    verdict = "✓" if ratio <= SLOWER_ALLOWED else "✗"
    print(f"{verdict} recalculation: {old:.3f} s before, {new:.3f} s after ({ratio - 1:+.1%})")
    return 0 if verdict == "✓" else 1


def _git(*args: str, cwd: Path | None = None, env: dict | None = None) -> str:
    return subprocess.run(["git", *args], cwd=cwd or ROOT, env=env, check=True, capture_output=True, text=True).stdout


if __name__ == "__main__":
    sys.exit(main())
