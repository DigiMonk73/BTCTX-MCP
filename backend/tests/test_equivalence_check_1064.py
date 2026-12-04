"""
scripts/equivalence_check.py is the tool that shows no figure moved, so it
has to run, compare what it says it compares, and say plainly when it
can't (#1064):

- Its default release was a fixed one (v1.2.2-1), whose snapshot stopped
  running once the snapshot code asked for what that release doesn't have.
  The default is the newest version tag in the checkout's history, and a
  snapshot that doesn't run is said in plain words, exit status 2.
- A kept snapshot was reused on the day a library changed, since its
  folder was named by commit, snapshot code and date alone. It is named by
  the installed libraries too.
- It compares two checkouts under one set of libraries, so a library
  update never showed. --keep takes one snapshot under each set, and
  --compare-kept compares the two.

And it still reports a planted difference, of every kind.
"""

import importlib.util
import json
import sqlite3
import subprocess
import sys
import zlib
from pathlib import Path
from types import SimpleNamespace

import pytest

SCRIPTS = Path(__file__).resolve().parents[2] / "scripts"
sys.path.insert(0, str(SCRIPTS))

_spec = importlib.util.spec_from_file_location("equivalence_check", SCRIPTS / "equivalence_check.py")
check = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(check)

COMMIT = "0123456789abcdef"
LEDGER = {"database": {"lots": [{"id": 1, "cost_basis_usd": "100.00"}]}, "api": {"gain": "25.00"}}


# The default release
def _repo(tmp_path, monkeypatch) -> Path:
    """An empty git repository standing in for this checkout."""
    monkeypatch.setattr(check, "ROOT", tmp_path)
    _git(tmp_path, "init", "-q", "-b", "develop")
    _commit(tmp_path, "first")
    return tmp_path


def _git(repo: Path, *args: str) -> None:
    identity = ["-c", "user.name=Test", "-c", "user.email=test@example.com", "-c", "commit.gpgsign=false",
                "-c", "tag.gpgsign=false"]
    subprocess.run(["git", *identity, *args], cwd=repo, check=True, capture_output=True)


def _commit(repo: Path, message: str) -> None:
    _git(repo, "commit", "-q", "--allow-empty", "-m", message)


def test_the_default_is_the_last_release_in_this_checkouts_history(tmp_path, monkeypatch):
    repo = _repo(tmp_path, monkeypatch)
    _git(repo, "tag", "v1.2.2-1")
    _commit(repo, "second")
    _git(repo, "tag", "v2.0.4")
    _git(repo, "tag", "pin/2.0.5-before-1130")  # a rollback pin is no release
    _commit(repo, "work since the release")
    assert check._last_release() == "v2.0.4"


def test_a_pre_release_counts_below_its_release(tmp_path, monkeypatch):
    repo = _repo(tmp_path, monkeypatch)
    _git(repo, "tag", "v2.0.4")
    _commit(repo, "second")
    _git(repo, "tag", "v2.1.0-beta.1")
    _git(repo, "tag", "v2.1.0-beta.2")
    assert check._last_release() == "v2.1.0-beta.2"
    _commit(repo, "third")
    _git(repo, "tag", "v2.1.0")
    assert check._last_release() == "v2.1.0"
    _git(repo, "tag", "v2.10.0")
    assert check._last_release() == "v2.10.0"  # by version, never by spelling: 2.10 is after 2.9


def test_a_release_this_checkout_doesnt_have_isnt_the_default(tmp_path, monkeypatch):
    repo = _repo(tmp_path, monkeypatch)
    _git(repo, "tag", "v2.0.4")
    _git(repo, "checkout", "-q", "-b", "elsewhere")
    _commit(repo, "a later release this checkout doesn't have")
    _git(repo, "tag", "v9.9.9")
    _git(repo, "checkout", "-q", "develop")
    assert check._last_release() == "v2.0.4"


def test_an_older_lines_release_merged_in_last_isnt_the_default(tmp_path, monkeypatch):
    """1.x's latest merged into the 2.0 build is the nearest tag, and a
    release whose snapshot doesn't run."""
    repo = _repo(tmp_path, monkeypatch)
    _git(repo, "checkout", "-q", "-b", "1.x")
    _commit(repo, "a 1.x fix")
    _git(repo, "checkout", "-q", "develop")
    _commit(repo, "2.0's work")
    _git(repo, "tag", "v2.0.0-alpha.3")
    _commit(repo, "more of 2.0's work")
    _git(repo, "tag", "v1.2.10", "1.x")
    _git(repo, "merge", "-q", "--no-ff", "-m", "1.x into 2.0", "1.x")
    assert check._last_release() == "v2.0.0-alpha.3"


def test_only_a_release_tag_is_the_default(tmp_path, monkeypatch):
    repo = _repo(tmp_path, monkeypatch)
    _git(repo, "tag", "v2.0.4")
    for other in ("v10-old-experiment", "v3.0-step-3", "v2.0.5.dev", "version-9"):
        _git(repo, "tag", other)
    assert check._last_release() == "v2.0.4"


def test_no_fixed_release_is_left_as_the_default():
    assert not hasattr(check, "BASELINE")
    assert "v1.2.2-1" not in (SCRIPTS / "equivalence_check.py").read_text()


def _main(monkeypatch, *argv: str) -> int:
    monkeypatch.setattr(sys, "argv", ["equivalence_check.py", *argv])
    return check.main()


def test_a_checkout_without_release_tags_says_so(tmp_path, monkeypatch, capsys):
    _repo(tmp_path, monkeypatch)
    assert _main(monkeypatch) == 2
    said = capsys.readouterr().err
    assert "No release tag" in said and "git fetch --tags" in said and "--against" in said
    assert "git fetch --unshallow" in said  # a shallow clone's history may stop short of the tag


def test_a_name_git_doesnt_know_says_so(tmp_path, monkeypatch, capsys):
    _repo(tmp_path, monkeypatch)
    monkeypatch.setattr(check, "STORE", tmp_path / "store")
    assert _main(monkeypatch, "--against", "v0.0.0") == 2
    assert "git knows no commit named v0.0.0" in capsys.readouterr().err


def _stores(monkeypatch, tmp_path) -> None:
    """The script's own folder and git, away from this checkout's."""
    monkeypatch.setattr(check, "STORE", tmp_path)
    monkeypatch.setattr(check, "_git", lambda *args, **kwargs: f"{COMMIT}\n")


def _child(returncode: int, write=None):
    """Stands in for the snapshot's own process."""
    def run(command, cwd, **kwargs):
        out = Path(command[command.index("--out") + 1])
        out.mkdir(parents=True, exist_ok=True)
        if write:
            write(out)
        return SimpleNamespace(returncode=returncode)

    return run


def test_a_release_whose_snapshot_doesnt_run_is_said_in_plain_words(monkeypatch, tmp_path, capsys):
    _stores(monkeypatch, tmp_path)
    monkeypatch.setattr(check.subprocess, "run", _child(1))
    assert _main(monkeypatch, "--against", "v1.2.2-1") == 2  # never 1: no difference was found
    said = capsys.readouterr().err
    assert "The snapshot of v1.2.2-1 did not run" in said and "--against" in said
    assert "Traceback" not in said
    assert not list(tmp_path.glob("*/done"))


def test_a_snapshot_that_fails_part_way_is_never_taken_for_a_finished_one(monkeypatch, tmp_path):
    """--fresh over a finished snapshot, the retake failing part way: the
    old "done" beside half of the new files would vouch for them, and the
    next run compare with that."""
    _stores(monkeypatch, tmp_path)
    monkeypatch.setattr(check.subprocess, "run", _child(0, lambda out: (out / "golden.json").write_text("{}")))
    kept = check._baseline_snapshot("v2.0.4", bench=False, fresh=False)
    assert (kept / "done").exists() and (kept / "golden.json").exists()
    assert json.loads((kept / check.ABOUT).read_text())["packages"]  # the release's snapshot says how it was taken too

    monkeypatch.setattr(check.subprocess, "run", _child(1, lambda out: (out / "meta.json").write_text("{}")))
    with pytest.raises(check.CannotCompare):
        check._baseline_snapshot("v2.0.4", bench=False, fresh=True)
    assert not (kept / "done").exists()
    assert not (kept / "golden.json").exists()  # nothing of the earlier snapshot beside the new one's files


# A kept snapshot and the installed libraries
def _environment(**packages) -> dict:
    return {"python": "3.13.1", "sqlite": "3.50.0", "zlib": "1.3.1", "machine": "linux x86_64",
            "packages": {"pypdf": "7.1.1", "reportlab": "5.1.2", **packages}}


def _baseline_folder(monkeypatch, tmp_path, environment: dict) -> Path:
    _stores(monkeypatch, tmp_path)
    monkeypatch.setattr(check, "_environment", lambda: environment)
    monkeypatch.setattr(check, "_take", lambda root, out, bench: (out.mkdir(parents=True), (out / "done").touch()))
    return check._baseline_snapshot("v2.0.4", bench=False, fresh=False)


def test_a_kept_snapshot_isnt_reused_under_another_library(monkeypatch, tmp_path):
    before = _baseline_folder(monkeypatch, tmp_path, _environment())
    assert _baseline_folder(monkeypatch, tmp_path, _environment(pypdf="7.2.0")) != before
    assert _baseline_folder(monkeypatch, tmp_path, {**_environment(), "python": "3.14.0"}) != before
    assert _baseline_folder(monkeypatch, tmp_path, {**_environment(), "sqlite": "3.51.0"}) != before
    assert _baseline_folder(monkeypatch, tmp_path, {**_environment(), "zlib": "1.3.2"}) != before
    assert _baseline_folder(monkeypatch, tmp_path, _environment(tzdata="2026.7")) != before  # one more installed


def test_a_kept_snapshot_is_reused_under_the_same_libraries(monkeypatch, tmp_path):
    taken = []
    _stores(monkeypatch, tmp_path)
    monkeypatch.setattr(check, "_environment", _environment)
    monkeypatch.setattr(check, "_take", lambda root, out, bench: (taken.append(out), out.mkdir(), (out / "done").touch()))
    assert check._baseline_snapshot("v2.0.4", False, False) == check._baseline_snapshot("v2.0.4", False, False)
    assert len(taken) == 1


def test_the_environment_is_what_is_installed_here():
    from importlib.metadata import version

    environment = check._environment()
    assert environment["packages"]["pypdf"] == version("pypdf")
    assert environment["packages"]["reportlab"] == version("reportlab")
    assert environment["packages"]["sqlalchemy"] == version("sqlalchemy")
    assert environment["python"] == ".".join(str(part) for part in sys.version_info[:3])
    assert environment["sqlite"] == sqlite3.sqlite_version
    assert environment["zlib"] == zlib.ZLIB_RUNTIME_VERSION  # it compresses every PDF's streams
    # One name however a package spells its own (python-multipart, python_multipart)
    assert all(name == name.lower() and "_" not in name and "." not in name for name in environment["packages"])


def _installed(folder: Path, name: str, version: str) -> None:
    """A package's metadata folder, as pip leaves one."""
    info = folder / f"{name}-{version}.dist-info"
    info.mkdir(parents=True)
    (info / "METADATA").write_text(f"Metadata-Version: 2.1\nName: {name}\nVersion: {version}\n")


def test_an_upgrade_that_left_the_old_versions_folder_names_both(monkeypatch, tmp_path):
    """One of the two named alone would be whichever lists first, which
    may not be the one imported, and may not change when the other does."""
    _installed(tmp_path, "Made_Up.Library", "1.0")
    monkeypatch.syspath_prepend(str(tmp_path))
    assert check._environment()["packages"]["made-up-library"] == "1.0"
    alone = check._environment_digest()
    _installed(tmp_path, "made-up-library", "1.1")
    assert check._environment()["packages"]["made-up-library"] == "1.0 and 1.1"
    assert check._environment_digest() != alone


def test_a_package_folder_without_a_version_is_named_not_an_error(monkeypatch, tmp_path):
    info = tmp_path / "half_installed-0.dist-info"
    info.mkdir()
    (info / "METADATA").write_text("Metadata-Version: 2.1\nName: half-installed\n")
    monkeypatch.syspath_prepend(str(tmp_path))
    assert check._environment()["packages"]["half-installed"] == "no version"


def test_the_environment_reads_the_same_twice():
    assert check._environment_digest() == check._environment_digest()


# Two kept snapshots, one under each set of libraries
def _kept(folder: Path, environment: dict | None = None, ledger: dict | None = None, **about) -> Path:
    """A finished snapshot of one ledger, as --keep leaves it."""
    folder.mkdir()
    (folder / "golden.json").write_text(json.dumps(LEDGER if ledger is None else ledger))
    described = {"code": COMMIT[:12], "snapshot_code": "aaaaaaaa", "dates": "2026-12-04_2026-12-04",
                 **(environment or _environment()), **about}
    (folder / check.ABOUT).write_text(json.dumps(described))
    (folder / "done").touch()
    return folder


def test_keep_takes_this_checkouts_snapshot_and_says_how_it_was_taken(monkeypatch, tmp_path):
    monkeypatch.setattr(check, "_git", lambda *args, **kwargs: f"{COMMIT}\n")
    monkeypatch.setattr(check, "_environment", _environment)
    monkeypatch.setattr(check.subprocess, "run", _child(0, lambda out: (out / "golden.json").write_text("{}")))
    out = tmp_path / "before"
    assert _main(monkeypatch, "--keep", str(out)) == 0
    assert (out / "done").exists() and (out / "golden.json").exists()
    about = json.loads((out / check.ABOUT).read_text())
    assert about["code"] == COMMIT[:12]
    assert about["packages"]["pypdf"] == "7.1.1"
    assert about["snapshot_code"] == check._snapshot_code_digest()
    assert about["dates"] == check._dates_today()


def _checkout(tmp_path, monkeypatch) -> Path:
    """A repository with one committed file."""
    (tmp_path / "checkout").mkdir()
    repo = _repo(tmp_path / "checkout", monkeypatch)
    (repo / "main.py").write_text("RATE = 1\n")
    _git(repo, "add", "main.py")
    _commit(repo, "the app")
    return repo


def _status(repo: Path) -> str:
    return subprocess.run(["git", "status", "--porcelain"], cwd=repo, check=True, capture_output=True, text=True).stdout


def test_a_checkout_with_uncommitted_changes_says_so_and_tells_them_apart(tmp_path, monkeypatch):
    repo = _checkout(tmp_path, monkeypatch)
    commit = check._code(repo)
    assert len(commit) == 12 and "uncommitted" not in commit

    (repo / "main.py").write_text("RATE = 2\n")
    changed = check._code(repo)
    assert changed.startswith(f"{commit} with uncommitted changes (tree ")
    assert check._code(repo) == changed
    (repo / "main.py").write_text("RATE = 3\n")
    assert check._code(repo) not in (commit, changed)  # never "the same code"

    (repo / "main.py").write_text("RATE = 1\n")
    assert check._code(repo) == commit  # put back: the commit's files again


def test_a_new_files_content_counts_and_the_checkouts_own_index_is_left_alone(tmp_path, monkeypatch):
    repo = _checkout(tmp_path, monkeypatch)
    (repo / "new_module.py").write_text("RATE = 1\n")
    one = check._code(repo)
    assert "uncommitted changes" in one
    (repo / "new_module.py").write_text("RATE = 2\n")
    assert check._code(repo) != one  # by what the file holds, never its name alone
    assert _status(repo) == "?? new_module.py\n"  # still untracked, nothing staged


def test_a_changed_file_that_isnt_text_is_no_error(tmp_path, monkeypatch):
    """A PDF made again during a library update: its bytes read as text
    would end the run in a decoding error after the whole snapshot."""
    repo = _checkout(tmp_path, monkeypatch)
    (repo / "instructions.pdf").write_bytes(b"%PDF-1.4\n\xe9\xff caf\xe9")
    _git(repo, "add", "instructions.pdf")
    _commit(repo, "the instructions")
    (repo / "instructions.pdf").write_bytes(b"%PDF-1.4\n\xe9\xfe caf\xe9")
    (repo / "main.py").write_bytes(b"RATE = 1  # caf\xe9\n")
    assert "uncommitted changes" in check._code(repo)


def _real_git_and(child):
    """git as it is, and `child` standing in for the snapshot's own process."""
    run = subprocess.run

    def either(command, **kwargs):
        return run(command, **kwargs) if command[0] == "git" else child(command, **kwargs)

    return either


def test_a_snapshot_kept_inside_the_checkout_isnt_a_change_of_its_own(monkeypatch, tmp_path):
    repo = _checkout(tmp_path, monkeypatch)
    monkeypatch.setattr(check, "_environment", _environment)
    monkeypatch.setattr(check, "_snapshot_code_digest", lambda: "aaaaaaaa")
    wrote = _child(0, lambda out: (out / "golden.json").write_text("{}"))
    monkeypatch.setattr(check.subprocess, "run", _real_git_and(wrote))
    check._take(repo, repo / "kept", bench=False)
    assert json.loads((repo / "kept" / check.ABOUT).read_text())["code"] == check._git("rev-parse", "HEAD").strip()[:12]


def test_keep_takes_a_relative_folder_from_where_it_was_asked(monkeypatch, tmp_path):
    """The snapshot's own process runs from the checkout: a relative folder
    handed on as given would be written there, beside the code."""
    written = []
    monkeypatch.setattr(check, "_git", lambda *args, **kwargs: f"{COMMIT}\n")
    monkeypatch.setattr(check.subprocess, "run", _child(0, written.append))
    monkeypatch.chdir(tmp_path)
    assert _main(monkeypatch, "--keep", "before") == 0
    assert written == [tmp_path / "before"]
    assert (tmp_path / "before" / "done").exists()


def test_keep_into_the_folder_it_was_started_in_keeps_that_folder(monkeypatch, tmp_path):
    """Named "" or ".": emptied, never removed and made again, which would
    leave the shell in a folder that is no longer there. And no folder
    named is never taken for no --keep at all."""
    written = []
    monkeypatch.setattr(check, "_git", lambda *args, **kwargs: f"{COMMIT}\n")
    monkeypatch.setattr(check.subprocess, "run", _child(0, written.append))
    monkeypatch.setattr(check, "_both_snapshots", lambda *args: pytest.fail("a comparison was run"))
    here = tmp_path / "here"
    here.mkdir()
    monkeypatch.chdir(here)
    folder = here.stat().st_ino
    assert _main(monkeypatch, "--keep", "") == 0
    assert written == [here] and (here / "done").exists()
    assert here.stat().st_ino == folder


def test_a_folder_that_cant_be_emptied_stops_the_snapshot_in_plain_words(monkeypatch, tmp_path, capsys):
    """Its old "done" would otherwise stay beside the new snapshot's files."""
    _stores(monkeypatch, tmp_path)
    monkeypatch.setattr(check.subprocess, "run", _child(0, lambda out: (out / "golden.json").write_text("{}")))
    kept = check._baseline_snapshot("v2.0.4", bench=False, fresh=False)

    def refuse(path):
        raise PermissionError(13, "Permission denied", str(path))

    monkeypatch.setattr(Path, "unlink", refuse)
    monkeypatch.setattr(check.subprocess, "run", lambda *args, **kwargs: pytest.fail("the snapshot was taken"))
    assert _main(monkeypatch, "--against", "v2.0.4", "--fresh") == 2
    assert f"{kept} can't be emptied for a new snapshot: Permission denied." in capsys.readouterr().err


def test_keep_never_empties_a_folder_that_holds_something(monkeypatch, tmp_path, capsys):
    (tmp_path / "notes.txt").write_text("mine")
    monkeypatch.setattr(check.subprocess, "run", _child(0))
    assert _main(monkeypatch, "--keep", str(tmp_path)) == 2
    assert (tmp_path / "notes.txt").read_text() == "mine"
    assert "already holds something" in capsys.readouterr().err


def test_keep_takes_it_again_when_a_midnight_falls_during_it(monkeypatch, tmp_path):
    """A snapshot begun before a midnight in a ledger's zone holds both
    dates: its reports would differ from any other snapshot's (#661)."""
    dates = iter(["2026-12-04", "2026-12-05", "2026-12-05", "2026-12-05"])
    taken = []
    monkeypatch.setattr(check, "_dates_today", lambda: next(dates))
    monkeypatch.setattr(check, "_take", lambda root, out, bench: taken.append(root))
    assert check._keep(tmp_path / "before", bench=False) == 0
    assert taken == [check.ROOT, check.ROOT]


def test_two_kept_snapshots_are_compared_and_the_libraries_that_differ_named(monkeypatch, tmp_path, capsys):
    before = _kept(tmp_path / "before")
    after = _kept(tmp_path / "after", {**_environment(pypdf="7.2.0", pillow="13.0.0"), "zlib": "1.3.2"},
                  code="fedcba987654")
    assert _main(monkeypatch, "--compare-kept", str(before), str(after)) == 0
    said = capsys.readouterr().out
    # What each is of, so a pair left from an earlier day is seen for what it is
    assert f"Before: {before} (code {COMMIT[:12]})" in said and f"After:  {after} (code fedcba987654)" in said
    assert "Taken on 2026-12-04 in the ledgers' tax timezones." in said
    assert "pypdf: 7.1.1 → 7.2.0" in said and "zlib: 1.3.1 → 1.3.2" in said
    assert "pillow: not installed → 13.0.0" in said
    assert "reportlab" not in said  # the same in both
    assert "No difference." in said


def test_a_library_that_changes_what_the_app_produces_is_a_difference(monkeypatch, tmp_path, capsys):
    before = _kept(tmp_path / "before")
    changed = {**LEDGER, "api": {"gain": "25.01"}}
    after = _kept(tmp_path / "after", _environment(pypdf="7.2.0"), changed)
    assert _main(monkeypatch, "--compare-kept", str(before), str(after)) == 1
    said = capsys.readouterr().out
    assert "✗ golden → api" in said and '- "gain": "25.00"' in said and '+ "gain": "25.01"' in said


def test_two_snapshots_of_the_same_environment_say_so(monkeypatch, tmp_path, capsys):
    before, after = _kept(tmp_path / "before"), _kept(tmp_path / "after")
    assert _main(monkeypatch, "--compare-kept", str(before), str(after)) == 0
    assert "Nothing differs in how the two were taken" in capsys.readouterr().out


def test_one_snapshot_given_twice_isnt_compared_with_itself(monkeypatch, tmp_path, capsys):
    before = _kept(tmp_path / "before")
    monkeypatch.chdir(tmp_path)
    assert _main(monkeypatch, "--compare-kept", str(before), "before") == 2  # however it is spelled
    assert "given twice" in capsys.readouterr().err
    (tmp_path / "link").symlink_to(before, target_is_directory=True)
    assert _main(monkeypatch, "--compare-kept", str(before), str(tmp_path / "link")) == 2


def test_snapshots_from_different_days_arent_compared(monkeypatch, tmp_path, capsys):
    """A report prints its date: every report would differ, and none by a library."""
    before = _kept(tmp_path / "before")
    after = _kept(tmp_path / "after", dates="2026-12-05_2026-12-04")
    assert _main(monkeypatch, "--compare-kept", str(before), str(after)) == 2
    assert "different dates" in capsys.readouterr().err


def test_snapshots_by_different_snapshot_code_arent_compared(monkeypatch, tmp_path, capsys):
    before = _kept(tmp_path / "before")
    after = _kept(tmp_path / "after", snapshot_code="bbbbbbbb")
    assert _main(monkeypatch, "--compare-kept", str(before), str(after)) == 2
    assert "different snapshot code or test ledgers" in capsys.readouterr().err


def test_an_unfinished_snapshot_isnt_compared(monkeypatch, tmp_path, capsys):
    before, after = _kept(tmp_path / "before"), _kept(tmp_path / "after")
    (after / "done").unlink()
    assert _main(monkeypatch, "--compare-kept", str(before), str(after)) == 2
    assert f"{after} holds no finished snapshot" in capsys.readouterr().err
    assert _main(monkeypatch, "--compare-kept", str(before), str(tmp_path / "nowhere")) == 2


WHOLE = {"code": "0123", "snapshot_code": "aaaaaaaa", "dates": "2026-12-04", "python": "3", "sqlite": "3", "zlib": "1",
         "machine": "linux", "packages": {}}


@pytest.mark.parametrize("about", [
    "", "not json", "[]", "{}", '{"code": "0123", "packages": {}}',
    json.dumps(sorted(WHOLE)),                 # the names alone, in a list
    json.dumps({**WHOLE, "packages": None}),   # no packages named
])
def test_a_snapshot_that_doesnt_say_how_it_was_taken_isnt_compared(monkeypatch, tmp_path, capsys, about):
    before, after = _kept(tmp_path / "before"), _kept(tmp_path / "after")
    (after / check.ABOUT).write_text(about)
    assert _main(monkeypatch, "--compare-kept", str(before), str(after)) == 2
    assert f"{after} holds no finished snapshot" in capsys.readouterr().err
    (after / check.ABOUT).write_text(json.dumps(WHOLE))
    assert _main(monkeypatch, "--compare-kept", str(after), str(after)) == 2  # whole: read, then refused as one folder
    assert "given twice" in capsys.readouterr().err


def test_a_snapshot_cant_say_it_is_kept_somewhere_else(tmp_path):
    kept = _kept(tmp_path / "before")
    about = json.loads((kept / check.ABOUT).read_text())
    (kept / check.ABOUT).write_text(json.dumps({**about, "folder": "/somewhere/else"}))
    assert check._about_kept(kept)["folder"] == str(kept)


def test_a_recalculation_time_that_wasnt_taken_isnt_compared(monkeypatch, tmp_path, capsys):
    before, after = _kept(tmp_path / "before"), _kept(tmp_path / "after")
    (before / check.BENCH).write_text(json.dumps({"fastest": 1.0}))
    assert _main(monkeypatch, "--compare-kept", str(before), str(after), "--bench") == 2
    said = capsys.readouterr()
    assert f"{after} was taken without --bench" in said.err
    assert "golden" not in said.out  # said before anything is compared, never after a page of results


# A planted difference, of every kind, is reported
def _sides(tmp_path, before: dict, after: dict) -> tuple[Path, Path]:
    sides = []
    for name, files in (("before", before), ("after", after)):
        folder = tmp_path / name
        folder.mkdir()
        for file, content in files.items():
            (folder / f"{file}.json").write_text(json.dumps(content))
        sides.append(folder)
    return sides[0], sides[1]


def _compared(tmp_path, capsys, before: dict, after: dict) -> tuple[int, str]:
    status = check._compare(*_sides(tmp_path, before, after), bench=False)
    return status, capsys.readouterr().out


def test_the_same_snapshots_are_no_difference(tmp_path, capsys):
    status, said = _compared(tmp_path, capsys, {"golden": LEDGER, "meta": {"a": 1}}, {"golden": LEDGER, "meta": {"a": 1}})
    assert status == 0
    assert "✓ golden" in said and "✓ meta" in said and "No difference." in said


def test_a_cent_moved_deep_in_a_ledger_is_reported(tmp_path, capsys):
    planted = json.loads(json.dumps(LEDGER))
    planted["database"]["lots"][0]["cost_basis_usd"] = "100.01"
    status, said = _compared(tmp_path, capsys, {"golden": LEDGER}, {"golden": planted})
    assert status == 1
    assert "✗ golden → database" in said and "1 difference(s)." in said
    assert '-   "cost_basis_usd": "100.00"' in said and '+   "cost_basis_usd": "100.01"' in said
    assert "✗ golden → api" not in said  # only what moved


@pytest.mark.parametrize("planted", [
    {**LEDGER, "reports": {"2024": "a new entry"}},                       # an entry only the second has
    {"database": LEDGER["database"]},                                    # an entry only the first has
    {**LEDGER, "api": {"gain": 25.0}},                                    # a number where text was
    {**LEDGER, "api": {"gain": "25.00", "loss": None}},                   # a field added, empty
    {**LEDGER, "reports": None},                                          # an entry added, empty
    {**LEDGER, "database": {"lots": []}},                                 # a row gone
    {**LEDGER, "database": {"lots": LEDGER["database"]["lots"] * 2}},     # a row twice
])
def test_each_kind_of_change_within_a_ledger_is_reported(tmp_path, capsys, planted):
    status, said = _compared(tmp_path, capsys, {"golden": LEDGER}, {"golden": planted})
    assert status == 1 and "✗ golden → " in said


def test_fields_in_another_order_are_reported(tmp_path, capsys):
    """A CSV's columns and a form's fields are read in their order."""
    row = {"id": 1, "amount": "0.5"}
    turned = {"amount": "0.5", "id": 1}
    status, said = _compared(tmp_path, capsys, {"golden": {"csv": row}}, {"golden": {"csv": turned}})
    assert status == 1 and "✗ golden → csv" in said


def test_a_ledger_only_one_side_has_is_reported(tmp_path, capsys):
    """Either side's: going by the first's files alone, one only the second
    holds is never looked at."""
    status, said = _compared(tmp_path, capsys, {"golden": LEDGER, "chosen": LEDGER}, {"golden": LEDGER})
    assert status == 1 and "✗ chosen.json: missing after" in said
    for folder in (tmp_path / "before", tmp_path / "after"):
        for file in folder.iterdir():
            file.unlink()
        folder.rmdir()
    status, said = _compared(tmp_path, capsys, {"golden": LEDGER}, {"golden": LEDGER, "chosen": LEDGER})
    assert status == 1 and "✗ chosen.json: missing before" in said


@pytest.mark.parametrize("empty", [{}, []])
def test_a_file_that_holds_nothing_on_both_sides_is_reported(tmp_path, capsys, empty):
    """The same snapshot code writes both sides: one that wrote nothing
    would otherwise compare equal, ledger after ledger."""
    status, said = _compared(tmp_path, capsys, {"golden": empty, "meta": {"a": 1}}, {"golden": empty, "meta": {"a": 1}})
    assert status == 1 and "✗ golden.json: empty before and after" in said and "✓ meta" in said


def test_nothing_to_compare_is_never_no_difference(tmp_path):
    """An empty check is no pass."""
    with pytest.raises(check.CannotCompare, match="Nothing to compare"):
        check._compare(*_sides(tmp_path, {}, {}), bench=False)
    # How each was taken, and the recalculation time, are none of what the app produces
    (tmp_path / "before" / check.ABOUT).write_text("{}")
    (tmp_path / "after" / check.BENCH).write_text("{}")
    with pytest.raises(check.CannotCompare, match="Nothing to compare"):
        check._compare(tmp_path / "before", tmp_path / "after", bench=False)


def test_how_a_snapshot_was_taken_is_never_counted_as_a_difference(tmp_path, capsys):
    before = _kept(tmp_path / "before")
    after = _kept(tmp_path / "after", _environment(pypdf="7.2.0"))
    assert check._compare(before, after, bench=False) == 0
    assert check.ABOUT not in capsys.readouterr().out


def test_the_api_docs_text_is_listed_and_not_counted_and_the_ais_text_is(tmp_path, capsys):
    before = {"meta": {"openapi_descriptions": {"/a": "old words"}, "mcp_tools": [{"description": "old words"}]}}
    docs = {"meta": {"openapi_descriptions": {"/a": "new words"}, "mcp_tools": [{"description": "old words"}]}}
    status, said = _compared(tmp_path, capsys, before, docs)
    assert status == 0 and "~ meta → openapi_descriptions (API docs text only, not counted)" in said
    for folder in (tmp_path / "before", tmp_path / "after"):
        (folder / "meta.json").unlink()
        folder.rmdir()
    ai = {"meta": {"openapi_descriptions": {"/a": "old words"}, "mcp_tools": [{"description": "new words"}]}}
    status, said = _compared(tmp_path, capsys, before, ai)
    assert status == 1 and "✗ meta → mcp_tools" in said


def test_the_docs_show_how_a_library_update_is_compared():
    testing = (SCRIPTS.parent / "docs" / "TESTING.md").read_text()
    assert "--keep" in testing and "--compare-kept" in testing
    assert "against v1.2.2-1" not in testing
