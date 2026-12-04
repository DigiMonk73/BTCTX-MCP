"""
The Mac app's data and log folders (desktop/desktop_paths.py).

The installed app's data folder holds the owner's real ledger, so a test
build must be able to run on a throwaway folder: BTCTX_DESKTOP_DATA_DIR.
"""

import os
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "desktop"))
import desktop_paths  # noqa: E402


@pytest.fixture(autouse=True)
def a_release(monkeypatch):
    """BitcoinTX's own defaults, whatever VERSION is: from 2.0's first
    pre-release (an alpha, then a beta) it's BitcoinTX Preview's, whose own
    are test_preview_app_532.py's."""
    monkeypatch.setattr(desktop_paths, "app_version", lambda: "2.0.0")


def test_default_is_application_support(monkeypatch, tmp_path):
    monkeypatch.delenv(desktop_paths.DATA_DIR_ENV, raising=False)
    monkeypatch.setenv("HOME", str(tmp_path))
    assert desktop_paths.data_dir() == tmp_path / "Library" / "Application Support" / "BitcoinTX"
    assert desktop_paths.log_dir() == tmp_path / "Library" / "Logs" / "BitcoinTX"


def test_test_data_folder_keeps_data_and_log_out_of_home(monkeypatch, tmp_path):
    home = tmp_path / "home"
    home.mkdir()
    monkeypatch.setenv("HOME", str(home))
    monkeypatch.setenv(desktop_paths.DATA_DIR_ENV, str(tmp_path / "test-data"))

    assert desktop_paths.data_dir() == tmp_path / "test-data"
    assert (tmp_path / "test-data").is_dir()
    assert desktop_paths.log_dir() == tmp_path / "test-data" / "logs"
    assert list(home.iterdir()) == []


def test_a_test_run_calls_itself_bitcointx_test(monkeypatch, tmp_path):
    """Its window and messages say "BitcoinTX Test", so nothing it shows is
    taken for the installed app's (the owner once quit the real app after
    a test copy's message)."""
    monkeypatch.delenv(desktop_paths.DATA_DIR_ENV, raising=False)
    assert desktop_paths.app_name() == "BitcoinTX"
    monkeypatch.setenv(desktop_paths.DATA_DIR_ENV, str(tmp_path))
    assert desktop_paths.app_name() == "BitcoinTX Test"


def test_blank_override_means_the_default(monkeypatch, tmp_path):
    monkeypatch.setenv("HOME", str(tmp_path))
    monkeypatch.setenv(desktop_paths.DATA_DIR_ENV, "  ")
    assert desktop_paths.data_dir_override() is None
    assert desktop_paths.data_dir() == tmp_path / "Library" / "Application Support" / "BitcoinTX"


def test_a_relative_folder_is_made_absolute(monkeypatch, tmp_path):
    """The backend joins a relative DATABASE_FILE to the project, while
    mcp.json and the log would follow the current directory: one folder,
    absolute, keeps them together."""
    monkeypatch.setenv("HOME", str(tmp_path))
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv(desktop_paths.DATA_DIR_ENV, "rel-data")
    assert desktop_paths.data_dir() == tmp_path.resolve() / "rel-data"
    assert desktop_paths.log_dir() == tmp_path.resolve() / "rel-data" / "logs"


def test_entrypoint_takes_its_folders_from_desktop_paths():
    source = (Path(__file__).resolve().parents[2] / "desktop" / "entrypoint.py").read_text()
    assert "Path.home" not in source
    assert "Application Support" not in source
    assert "app_support = data_dir()" in source
    assert "bring_forward=data_dir_override() is None" in source
    assert "title=app_name()" in source  # "BitcoinTX Test" on a test run (#142)


SCRIPT = Path(__file__).resolve().parents[2] / "desktop" / "run-test-build.sh"


def _fake_app(tmp_path) -> Path:
    """An "app" whose binary writes down the folder and port it was given."""
    app = tmp_path / "Fake.app"
    binary = app / "Contents" / "MacOS" / "BitcoinTX"
    binary.parent.mkdir(parents=True)
    binary.write_text('#!/bin/sh\necho "$BTCTX_DESKTOP_DATA_DIR $BTCTX_DESKTOP_PORT" > "$RAN"\necho "$HOME" >> "$RAN"\n')
    binary.chmod(0o755)
    return app


def _run_script(tmp_path, *args, data=None, build_answers=False):
    """The script, in a test home. Its check that no test build still answers
    on its port (curl, before --fresh) meets a fake curl: the machine's real
    port 8766 is never asked, so a test build left open there fails no test
    (tests stay hermetic). build_answers: the fake curl says one does."""
    import os
    import subprocess

    fake_bin = tmp_path / "fake-bin"
    fake_bin.mkdir(exist_ok=True)
    curl = fake_bin / "curl"
    answer = "exit 0" if build_answers else "exit 7"  # 7: couldn't connect
    curl.write_text(f'#!/bin/sh\necho "$@" >> "$CURL_ASKED"\n{answer}\n')
    curl.chmod(0o755)
    env = {**os.environ, "HOME": str(tmp_path), "TMPDIR": str(tmp_path / "tmp"), "RAN": str(tmp_path / "ran"),
           "PATH": f"{fake_bin}{os.pathsep}{os.environ.get('PATH', '')}", "CURL_ASKED": str(tmp_path / "curl-asked")}
    env.pop("BTCTX_TEST_DATA_DIR", None)
    if data is not None:
        env["BTCTX_TEST_DATA_DIR"] = str(data)
    return subprocess.run(["bash", str(SCRIPT), *args], env=env, capture_output=True, text=True)


def test_every_launch_gets_the_same_test_folder_and_port(tmp_path):
    """Run twice from fresh shells (nothing exported): both launches get the
    one test folder, never Application Support, and port 8766."""
    app = _fake_app(tmp_path)
    folder = (tmp_path / "tmp" / "btctx-test-build")
    for _ in range(2):
        r = _run_script(tmp_path, "--app", str(app))
        assert r.returncode == 0, r.stderr
        # An older build ignores the data folder; HOME keeps it in there too
        assert (tmp_path / "ran").read_text().split() == [str(folder.resolve()), "8766",
                                                          str(folder.resolve() / "home")]
    assert _run_script(tmp_path, "--where").stdout.strip() == str(folder.resolve())


def _real_folder(home: Path) -> Path:
    """The installed app's data folder under a fake HOME, holding a ledger."""
    real = home / "Library" / "Application Support" / "BitcoinTX"
    (real / "backups").mkdir(parents=True)
    (real / "btctx.db").write_text("the real ledger")
    return real


def _untouched(real: Path) -> bool:
    return (real / "btctx.db").read_text() == "the real ledger" and (real / "backups").is_dir() \
        and not (real / ".btctx-test-folder").exists()


def _case_insensitive(tmp_path) -> bool:
    (tmp_path / "CaseCheck").write_text("")
    return (tmp_path / "casecheck").exists()


@pytest.mark.parametrize("spelling", ["exact", "subfolder", "relative", "case", "dotdot", "dot", "newline"])
def test_the_installed_apps_folder_is_refused_however_spelled(tmp_path, monkeypatch, spelling):
    """--fresh on the real folder would delete the ledger: it is refused by
    name (any case: macOS file systems ignore it) and by identity."""
    if spelling == "case" and not _case_insensitive(tmp_path):
        pytest.skip("case-sensitive file system: another case is another folder")
    app, real = _fake_app(tmp_path), _real_folder(tmp_path)
    support = tmp_path / "Library" / "Application Support"
    data = {"exact": real, "subfolder": real / "sub", "relative": "Library/Application Support/BitcoinTX",
            "case": tmp_path / "library" / "application support" / "bitcointx",
            # through a folder that doesn't exist yet: resolved only once mkdir made it
            "dotdot": f"{support}/missing/../BitcoinTX", "dot": f"{support}/missing/./../BitcoinTX",
            "newline": f"{support}/missing/..\n/BitcoinTX/newsub"}[spelling]
    monkeypatch.chdir(tmp_path)
    r = _run_script(tmp_path, "--app", str(app), "--fresh", data=data)
    assert r.returncode == 1 and "refusing" in r.stderr, r.stderr
    assert not (tmp_path / "ran").exists() and _untouched(real)
    assert not (real / "sub").exists() and not (real / "newsub").exists()
    assert not (support / "missing").exists()


def test_a_real_folder_that_is_a_symlink_is_refused(tmp_path):
    """The real folder moved elsewhere and linked back: its target is refused too."""
    app = _fake_app(tmp_path)
    moved = tmp_path / "elsewhere" / "BitcoinTX"
    (moved / "backups").mkdir(parents=True)
    (moved / "btctx.db").write_text("the real ledger")
    support = tmp_path / "Library" / "Application Support"
    support.mkdir(parents=True)
    (support / "BitcoinTX").symlink_to(moved)
    r = _run_script(tmp_path, "--app", str(app), "--fresh", data=moved)
    assert r.returncode == 1 and "installed app's data folder" in r.stderr, r.stderr
    assert _untouched(moved)


def test_a_folder_the_script_didnt_make_is_refused(tmp_path):
    """BTCTX_TEST_DATA_DIR pointing at a folder with other things in it (here
    the home folder): --fresh would delete its backups/ and logs/."""
    app = _fake_app(tmp_path)
    (tmp_path / "backups").mkdir()
    (tmp_path / "backups" / "photos.zip").write_text("keep")
    r = _run_script(tmp_path, "--app", str(app), "--fresh", data=tmp_path)
    assert r.returncode == 1 and "isn't a test folder" in r.stderr, r.stderr
    assert (tmp_path / "backups" / "photos.zip").exists()


# root opens a folder whatever its mode, so chmod 000 can't lock it out
# (Claude Code's cloud runs as root). GitHub runs as a normal user, and
# CI's Python job fails if this skip ever shows up there
@pytest.mark.skipif(hasattr(os, "geteuid") and os.geteuid() == 0, reason="root: chmod 000 locks nothing out")
def test_a_folder_it_cant_open_is_refused(tmp_path):
    """physical() can't resolve a path through a folder it can't open: it
    stops, instead of using what is left of the path."""
    app = _fake_app(tmp_path)
    locked = tmp_path / "locked"
    (locked / "inner").mkdir(parents=True)
    locked.chmod(0o000)
    try:
        r = _run_script(tmp_path, "--app", str(app), data=locked / "inner" / "data")
    finally:
        locked.chmod(0o755)
    assert r.returncode == 1 and "can't open" in r.stderr and not (tmp_path / "ran").exists(), r.stderr


def test_ci_fails_if_the_folder_lock_test_is_skipped():
    """The skip above is for the cloud's root alone: GitHub's Python job
    runs the test by itself and fails on a skip."""
    ci = (Path(__file__).resolve().parents[2] / ".github" / "workflows" / "ci.yml").read_text()
    python_job = ci.split("\n  python:\n", 1)[1].split("\n  python-guard:\n", 1)[0]
    step = python_job.split("- name: The folder-lock test ran, not skipped as root", 1)[1].split("\n      - ", 1)[0]
    assert "if: ${{ matrix.shard == 1 }}" in step
    assert "test_desktop_paths.py::test_a_folder_it_cant_open_is_refused" in step
    assert "grep -q SKIPPED" in step and "exit 1" in step


def test_background_returns_and_keeps_the_app_output(tmp_path):
    import time

    app = _fake_app(tmp_path)
    data = tmp_path / "test-data"
    r = _run_script(tmp_path, "--app", str(app), "--background", data=data)
    assert r.returncode == 0 and "started, pid" in r.stdout, r.stderr
    for _ in range(50):
        if (tmp_path / "ran").exists():
            break
        time.sleep(0.1)
    assert (tmp_path / "ran").read_text().split()[:2] == [str(data.resolve()), "8766"]
    assert (data / "logs" / "run-test-build.out").exists()


def test_fresh_empties_only_what_the_app_keeps(tmp_path):
    app = _fake_app(tmp_path)
    data = tmp_path / "test-data"
    (data / "backups").mkdir(parents=True)
    (data / ".btctx-test-folder").write_text("")
    (data / "btctx.db").write_text("old test ledger")
    (data / "notes.txt").write_text("not the app's")
    r = _run_script(tmp_path, "--app", str(app), "--fresh", data=data)
    assert r.returncode == 0, r.stderr
    assert sorted(p.name for p in data.iterdir()) == [".btctx-test-folder", "home", "notes.txt"]


def test_fresh_is_refused_while_a_test_build_answers(tmp_path):
    """--fresh empties the folder a running test build is using: refused,
    nothing removed."""
    app = _fake_app(tmp_path)
    data = tmp_path / "test-data"
    data.mkdir()
    (data / ".btctx-test-folder").write_text("")
    (data / "btctx.db").write_text("old test ledger")
    r = _run_script(tmp_path, "--app", str(app), "--fresh", data=data, build_answers=True)
    assert r.returncode != 0 and "a BitcoinTX still answers on port 8766: quit it before --fresh" in r.stderr
    assert (data / "btctx.db").read_text() == "old test ledger"
    assert "http://127.0.0.1:8766/api/health" in (tmp_path / "curl-asked").read_text()  # the test build's port
    assert not (tmp_path / "ran").exists()  # the app never started


def test_an_unknown_option_is_refused(tmp_path):
    r = _run_script(tmp_path, "--frsh")
    assert r.returncode == 2 and "unknown option" in r.stderr


INSTALLED_IDS = (desktop_paths.APP_ID, desktop_paths.PREVIEW_APP_ID)
on_a_mac = pytest.mark.skipif(sys.platform != "darwin", reason="the copy needs macOS's PlistBuddy and codesign")


def _app_with_id(tmp_path, bundle_id, runs_until=None) -> Path:
    """A build as CI makes it, an Info.plist naming its id: its binary writes
    down the id of the bundle it runs from, and that bundle's Contents.
    runs_until: it keeps running until that file exists, as an app still
    starting does."""
    import plistlib

    app = tmp_path / "unpacked" / "BitcoinTX.app"
    binary = app / "Contents" / "MacOS" / "BitcoinTX"
    binary.parent.mkdir(parents=True)
    wait = f'while [ ! -e "{runs_until}" ]; do sleep 0.1; done\n' if runs_until else ""
    binary.write_text('#!/bin/sh\nhere="$(cd "$(dirname "$0")/.." && pwd -P)"\n'
                      '/usr/libexec/PlistBuddy -c "Print :CFBundleIdentifier" "$here/Info.plist" > "$RAN"\n'
                      'echo "$here" >> "$RAN"\n' + wait)
    binary.chmod(0o755)
    (app / "Contents" / "Info.plist").write_bytes(plistlib.dumps(
        {"CFBundleIdentifier": bundle_id, "CFBundleExecutable": "BitcoinTX", "CFBundlePackageType": "APPL"}))
    return app


@on_a_mac
@pytest.mark.parametrize("installed_id", INSTALLED_IDS)
def test_a_build_runs_as_a_copy_with_its_own_bundle_id(tmp_path, installed_id):
    """WebKit keeps an app's cookies by bundle id: a build run under the
    installed app's id logged the installed app out (#924). It runs as a
    copy in the test folder, with an id of its own, re-signed ad hoc, and the
    build itself is left as it was."""
    import plistlib
    import subprocess

    app = _app_with_id(tmp_path, installed_id)
    data = tmp_path / "test-data"
    r = _run_script(tmp_path, "--app", str(app), data=data)
    assert r.returncode == 0, r.stderr
    ran_id, ran_from = (tmp_path / "ran").read_text().split("\n")[:2]
    assert ran_id == f"{installed_id}.test-build" and ran_id not in INSTALLED_IDS
    copy = (data / "test-app" / "BitcoinTX.app").resolve()
    assert Path(ran_from) == copy / "Contents"
    assert f"bundle id {ran_id}" in r.stdout
    assert plistlib.loads((app / "Contents" / "Info.plist").read_bytes())["CFBundleIdentifier"] == installed_id
    assert subprocess.run(["codesign", "--verify", "--strict", str(copy)], capture_output=True).returncode == 0


@on_a_mac
def test_a_second_launch_goes_to_the_copy_that_is_open(tmp_path):
    """MAC-5's second launch, while the first answers: the copy in use stays
    as it is, and the launch is its (which says it's already open). A test
    run from another build that answers is refused."""
    app = _app_with_id(tmp_path, desktop_paths.APP_ID)
    data = tmp_path / "test-data"
    assert _run_script(tmp_path, "--app", str(app), data=data).returncode == 0
    copy = data / "test-app" / "BitcoinTX.app"
    (copy / "Contents" / "in-use").write_text("")
    (tmp_path / "ran").unlink()
    r = _run_script(tmp_path, "--app", str(app), data=data, build_answers=True)
    assert r.returncode == 0 and (copy / "Contents" / "in-use").exists(), r.stderr
    # The launch was the copy's, under its own id: never the build's (#924)
    assert (tmp_path / "ran").read_text().split("\n")[:2] == [f"{desktop_paths.APP_ID}.test-build",
                                                             str(copy.resolve() / "Contents")]
    other = _app_with_id(tmp_path / "other", desktop_paths.APP_ID)
    (tmp_path / "ran").unlink()
    r = _run_script(tmp_path, "--app", str(other), data=data, build_answers=True)
    assert r.returncode == 1 and "isn't this build's test copy" in r.stderr, r.stderr
    assert not (tmp_path / "ran").exists() and (copy / "Contents" / "in-use").exists()


@on_a_mac
def test_a_copy_still_starting_is_never_made_again(tmp_path):
    """A second launch while the first copy runs but doesn't answer yet
    (still starting, or slower than curl's 2 seconds): making the copy anew
    would delete the bundle the app runs from. It is refused, and the copy
    stays (the review, #957)."""
    import time

    stop = tmp_path / "stop"
    app = _app_with_id(tmp_path, desktop_paths.APP_ID, runs_until=stop)
    data = tmp_path / "test-data"
    try:
        first = _run_script(tmp_path, "--app", str(app), "--background", data=data)
        assert first.returncode == 0, first.stderr
        copy = data / "test-app" / "BitcoinTX.app"
        for _ in range(50):
            if (tmp_path / "ran").exists():
                break
            time.sleep(0.1)
        (copy / "Contents" / "in-use").write_text("")
        # In the background, so a launch that wrongly goes ahead can't hang the test
        r = _run_script(tmp_path, "--app", str(app), "--background", data=data)
        assert r.returncode == 1 and "is still running but doesn't answer on port 8766" in r.stderr, r.stderr
        assert (copy / "Contents" / "in-use").exists()
    finally:
        stop.write_text("")


@on_a_mac
def test_fresh_keeps_the_data_of_a_copy_still_starting(tmp_path):
    """--fresh while a copy runs without answering yet: refused before it
    deletes anything (the re-check, #957)."""
    import time

    stop = tmp_path / "stop"
    app = _app_with_id(tmp_path, desktop_paths.APP_ID, runs_until=stop)
    data = tmp_path / "test-data"
    try:
        assert _run_script(tmp_path, "--app", str(app), "--background", data=data).returncode == 0
        for _ in range(50):
            if (tmp_path / "ran").exists():
                break
            time.sleep(0.1)
        (data / "btctx.db").write_text("the test ledger")
        r = _run_script(tmp_path, "--app", str(app), "--fresh", "--background", data=data)
        assert r.returncode == 1 and "is still running but doesn't answer on port 8766" in r.stderr, r.stderr
        assert (data / "btctx.db").read_text() == "the test ledger"
    finally:
        stop.write_text("")


@on_a_mac
@pytest.mark.parametrize("fresh", [False, True])
def test_the_copy_itself_is_refused_as_the_build(tmp_path, fresh):
    """Making the copy anew deletes the old one: given as --app, it would be
    deleted before it was copied. With --fresh, refused before the test data
    goes, and for that reason (round 3, #957)."""
    app = _app_with_id(tmp_path, desktop_paths.APP_ID)
    data = tmp_path / "test-data"
    assert _run_script(tmp_path, "--app", str(app), data=data).returncode == 0
    copy = data / "test-app" / "BitcoinTX.app"
    (data / "btctx.db").write_text("the test ledger")
    r = _run_script(tmp_path, "--app", str(copy), *(["--fresh"] if fresh else []), data=data)
    assert r.returncode == 1 and "this script's own copy" in r.stderr, r.stderr
    assert (copy / "Contents" / "Info.plist").exists()
    assert (data / "btctx.db").read_text() == "the test ledger"


def test_no_doc_runs_a_build_s_binary_by_itself():
    """Run on a Mac with BitcoinTX installed, a build's binary opens the real
    ledger: the docs launch builds only through run-test-build.sh (the
    installed app, or the installed BitcoinTX Preview, may be run from
    /Applications)."""
    root = Path(__file__).resolve().parents[2]
    skipped = {".claude", ".git", ".venv", "node_modules", "dist", "build"}  # other worktrees, packages
    offenders = [
        f"{doc.relative_to(root)}:{n}"
        for doc in root.rglob("*.md") if not skipped & set(doc.relative_to(root).parts)
        for n, line in enumerate(doc.read_text(errors="ignore").splitlines(), start=1)
        if "Contents/MacOS/BitcoinTX" in line
        and not any(f"/Applications/{app}.app" in line for app in ("BitcoinTX", "BitcoinTX Preview"))
    ]
    assert offenders == []
