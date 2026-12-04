"""
scripts/start9-pull.sh, run against local repositories and a stand-in `gh`
(no network). Once Start9 forks the mirror, the release workflow runs
`--check` and stops a release that would undo Start9's changes to their fork,
and the mirror job uses `--fork` to find the fork for the pull-request
reminder (the owner's request, 2026-09-29, for one that can't be forgotten).
"""

import os
import shutil
import subprocess
from pathlib import Path

import pytest

SCRIPT = Path(__file__).resolve().parents[2] / "scripts" / "start9-pull.sh"

FAKE_GH = """#!/bin/sh
case "$1 $2" in
  "pr list") printf '%s' "$FAKE_PR" ;;
  "api repos/"*/forks) printf '%s' "$FAKE_FORKS"; exit "${FAKE_API_EXIT:-0}" ;;
  "api repos/"*) echo "${FAKE_BRANCH:-main}" ;;
esac
"""


def git(cwd, *args):
    return subprocess.run(["git", *args], cwd=cwd, check=True, capture_output=True, text=True).stdout


@pytest.fixture
def repos(tmp_path, monkeypatch):
    """proj (BTCTX-MCP with startos/), mirror (startos/ at its root), fork (a clone of the mirror)."""
    for key, value in {
        "GIT_CONFIG_GLOBAL": os.devnull, "GIT_CONFIG_NOSYSTEM": "1",
        "GIT_AUTHOR_NAME": "t", "GIT_AUTHOR_EMAIL": "t@example.com",
        "GIT_COMMITTER_NAME": "t", "GIT_COMMITTER_EMAIL": "t@example.com",
    }.items():
        monkeypatch.setenv(key, value)
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    (bin_dir / "gh").write_text(FAKE_GH)
    (bin_dir / "gh").chmod(0o755)
    monkeypatch.setenv("PATH", f"{bin_dir}{os.pathsep}{os.environ['PATH']}")
    for var in ("START9_FORK", "START9_BRANCH", "FAKE_PR", "FAKE_FORKS", "FAKE_API_EXIT"):
        monkeypatch.delenv(var, raising=False)

    proj = tmp_path / "proj"
    (proj / "scripts").mkdir(parents=True)
    (proj / "startos").mkdir()
    shutil.copy(SCRIPT, proj / "scripts" / "start9-pull.sh")
    shutil.copy(SCRIPT.parent / "image_digest.py", proj / "scripts" / "image_digest.py")
    (proj / "startos" / "main.ts").write_text("one\ntwo\n")
    git(tmp_path, "init", "-q", "-b", "develop", str(proj))
    git(proj, "add", "-A")
    git(proj, "commit", "-qm", "package")

    mirror = tmp_path / "mirror"
    git(tmp_path, "init", "-q", "-b", "main", str(mirror))
    (mirror / "main.ts").write_text("one\ntwo\n")
    git(mirror, "add", "-A")
    git(mirror, "commit", "-qm", f"Sync from DigiMonk73/BTCTX-MCP@{git(proj, 'rev-parse', '--short', 'HEAD').strip()} (1.0.0:0)")

    fork = tmp_path / "fork"
    git(tmp_path, "clone", "-q", str(mirror), str(fork))
    monkeypatch.setenv("MIRROR_URL", str(mirror))
    monkeypatch.setenv("FORK_URL", str(fork))
    return proj, fork


def run(proj, *args, **env):
    return subprocess.run(
        ["bash", str(proj / "scripts" / "start9-pull.sh"), *args],
        capture_output=True, text=True, env={**os.environ, **env},
    )


def start9_changes(fork):
    (fork / "main.ts").write_text("one\ntwo, as Start9 wants it\n")
    git(fork, "commit", "-qam", "Start9's review fix")


FORKED = {"START9_FORK": "Start9-Community/BTCTX-StartOS", "START9_BRANCH": "main"}


def test_check_passes_before_start9_forks(repos):
    proj, _ = repos
    r = run(proj, "--check")
    assert r.returncode == 0 and "hasn't forked" in r.stdout


def test_check_passes_when_the_fork_matches_the_mirror(repos):
    proj, _ = repos
    r = run(proj, "--check", **FORKED)
    assert r.returncode == 0 and "nothing to take" in r.stdout


def test_check_stops_a_release_that_would_undo_start9s_changes(repos):
    proj, fork = repos
    start9_changes(fork)
    r = run(proj, "--check", **FORKED)
    assert r.returncode == 1
    assert "scripts/start9-pull.sh --apply" in r.stderr


def test_check_passes_once_their_changes_are_committed_in_startos(repos):
    proj, fork = repos
    start9_changes(fork)
    (proj / "startos" / "main.ts").write_text("one\ntwo, as Start9 wants it\n")
    assert run(proj, "--check", **FORKED).returncode == 1, "uncommitted changes don't count: the release builds HEAD"
    git(proj, "commit", "-qam", "Take Start9's changes")
    r = run(proj, "--check", **FORKED)
    assert r.returncode == 0 and "are in startos/" in r.stdout


def test_check_passes_when_we_changed_their_lines_after_taking_them(repos):
    """Taken in one commit, then edited (as #29 did to their AGENTS.md): HEAD alone
    no longer un-applies their patch, the commit that took it does."""
    proj, fork = repos
    start9_changes(fork)
    (proj / "startos" / "main.ts").write_text("one\ntwo, as Start9 wants it\n")
    git(proj, "commit", "-qam", "Take Start9's changes")
    (proj / "startos" / "main.ts").write_text("one\ntwo, as Start9 wants it, and as we do\n")
    git(proj, "commit", "-qam", "Ours on top")
    r = run(proj, "--check", **FORKED)
    assert r.returncode == 0, r.stderr
    assert "taken in" in r.stdout and "Take Start9's changes" in r.stdout


def test_check_passes_after_our_sync_before_start9_merges_it(repos, tmp_path):
    """The mirror built on their branch and they haven't committed since: the
    difference is ours, waiting on them (a docs-only sync between releases)."""
    proj, fork = repos
    mirror = tmp_path / "mirror"
    (mirror / "main.ts").write_text("one\ntwo\nthree, ours\n")
    git(mirror, "commit", "-qam", "Sync from DigiMonk73/BTCTX-MCP@abcdef0 (1.0.0:1)")
    r = run(proj, "--check", **FORKED)
    assert r.returncode == 0, r.stderr
    assert "already in the mirror" in r.stdout


def test_check_still_stops_when_we_changed_their_lines_without_taking_them(repos):
    proj, fork = repos
    start9_changes(fork)
    (proj / "startos" / "main.ts").write_text("one\ntwo, as we do\n")
    git(proj, "commit", "-qam", "Ours, not theirs")
    assert run(proj, "--check", **FORKED).returncode == 1


def test_check_stops_when_start9_changed_their_fork_while_our_pull_request_is_open(repos):
    """Theirs can't be told from ours then. Passing would let the sync merge
    their commits into the mirror without their content, and later checks
    would take them as already in the mirror's history."""
    proj, fork = repos
    start9_changes(fork)
    r = run(proj, "--check", FAKE_PR="#3 BitcoinTX v1.2.3", **FORKED)
    assert r.returncode == 1 and "still open" in r.stderr


def test_check_fails_when_the_forks_cant_be_listed(repos):
    proj, _ = repos
    r = run(proj, "--check", FAKE_API_EXIT="1")
    assert r.returncode == 1, "a release must not pass the check just because GitHub didn't answer"


def test_fork_finds_start9s_fork_and_its_default_branch(repos):
    proj, _ = repos
    r = run(proj, "--fork", FAKE_FORKS="Start9-Community/btctx-startos\n", FAKE_BRANCH="master")
    assert r.returncode == 0 and r.stdout.strip() == "Start9-Community/btctx-startos master"
    assert run(proj, "--fork").stdout == "", "nothing before the fork exists"


def test_apply_brings_their_changes_into_startos(repos):
    proj, fork = repos
    start9_changes(fork)
    r = run(proj, "--apply", **FORKED)
    assert r.returncode == 0, r.stderr
    assert (proj / "startos" / "main.ts").read_text() == "one\ntwo, as Start9 wants it\n"


def test_every_message_sends_their_changes_through_develop():
    """Start9's changes come back through develop, as every change does since
    staging retired (#901; before it, #836 sent them through staging)."""
    assert "staging" not in SCRIPT.read_text()


def test_apply_runs_on_a_branch_cut_from_develop(repos):
    """develop takes changes only by pull request, so --apply runs on a branch."""
    proj, fork = repos
    start9_changes(fork)
    git(proj, "switch", "-qc", "start9-changes")
    r = run(proj, "--apply", **FORKED)
    assert r.returncode == 0, r.stderr
    assert (proj / "startos" / "main.ts").read_text() == "one\ntwo, as Start9 wants it\n"
    assert "pull request into develop" in r.stdout


def test_apply_is_refused_on_main(repos):
    proj, fork = repos
    start9_changes(fork)
    git(proj, "switch", "-qc", "main")
    r = run(proj, "--apply", **FORKED)
    assert r.returncode == 1 and "on main" in r.stderr
    assert (proj / "startos" / "main.ts").read_text() == "one\ntwo\n"


def take_record(proj, fork):
    """What --apply writes, committed with the take-back."""
    (proj / "scripts" / "start9-taken").write_text(git(fork, "rev-parse", "HEAD"))


def test_apply_records_what_it_took(repos):
    proj, fork = repos
    start9_changes(fork)
    run(proj, "--apply", **FORKED)
    assert (proj / "scripts" / "start9-taken").read_text().strip() == git(fork, "rev-parse", "HEAD").strip()


def test_check_passes_after_a_squash_merged_take_back(repos):
    """GitHub squashes the take-back and our edits of their lines into one commit
    (#48): the record, not the history, says what was taken."""
    proj, fork = repos
    start9_changes(fork)
    (proj / "startos" / "main.ts").write_text("one\ntwo, as Start9 wants it, and as we do\n")
    take_record(proj, fork)
    git(proj, "add", "-A")
    git(proj, "commit", "-qm", "Take Start9's review, and our edits (squashed)")
    r = run(proj, "--check", **FORKED)
    assert r.returncode == 0, r.stderr
    assert "nothing new since" in r.stdout


def test_a_record_not_committed_doesnt_count(repos):
    proj, fork = repos
    start9_changes(fork)
    (proj / "startos" / "main.ts").write_text("one\ntwo, as we do\n")
    git(proj, "commit", "-qam", "ours")
    take_record(proj, fork)
    assert run(proj, "--check", **FORKED).returncode == 1


def test_only_what_start9_did_since_the_record_counts(repos):
    proj, fork = repos
    start9_changes(fork)
    (proj / "startos" / "main.ts").write_text("one\ntwo, as Start9 wants it, and as we do\n")
    take_record(proj, fork)
    git(proj, "add", "-A")
    git(proj, "commit", "-qm", "taken, squashed")
    (fork / "extra.ts").write_text("new from Start9\n")
    git(fork, "add", "-A")
    git(fork, "commit", "-qm", "Start9 again")
    r = run(proj, "--check", **FORKED)
    assert r.returncode == 1, "their newer change isn't in startos/"
    r = run(proj, "--apply", **FORKED)
    assert r.returncode == 0, r.stderr
    assert (proj / "startos" / "extra.ts").read_text() == "new from Start9\n"
    assert (proj / "startos" / "main.ts").read_text() == "one\ntwo, as Start9 wants it, and as we do\n", "the old change isn't applied again"
    assert (proj / "scripts" / "start9-taken").read_text().strip() == git(fork, "rev-parse", "HEAD").strip()


def test_the_record_is_set_aside_once_a_sync_is_built_on_it(repos, tmp_path):
    """After our next sync (built on their branch) and their merge of it, the
    mirror's main is the base again: our own edits never show as theirs."""
    proj, fork = repos
    start9_changes(fork)
    (proj / "startos" / "main.ts").write_text("one\ntwo, as Start9 wants it, and as we do\n")
    take_record(proj, fork)
    git(proj, "add", "-A")
    git(proj, "commit", "-qm", "taken, squashed")
    mirror = tmp_path / "mirror"
    git(mirror, "pull", "-q", "--ff-only", str(fork), "HEAD")
    (mirror / "main.ts").write_text("one\ntwo, as Start9 wants it, and as we do\n")
    git(mirror, "commit", "-qam", "Sync from DigiMonk73/BTCTX-MCP@abcdef0 (1.0.0:1)")
    git(fork, "pull", "-q", "--no-rebase", "--no-ff", "--no-edit", str(mirror), "main")
    r = run(proj, "--check", **FORKED)
    assert r.returncode == 0, r.stderr
    r = run(proj, **FORKED)
    assert "nothing to take" in r.stdout, f"our own edit shown as Start9's: {r.stdout}"


def test_a_record_committed_without_the_take_back_doesnt_count(repos):
    proj, fork = repos
    start9_changes(fork)
    take_record(proj, fork)
    git(proj, "add", "-A")
    git(proj, "commit", "-qm", "only the record")
    assert run(proj, "--check", **FORKED).returncode == 1


IMAGE = "ghcr.io/digimonk73/btctx-mcp:v1.0.0"
MANIFEST_TS = ("export const manifest = setupManifest({{\n  images: {{\n    main: {{\n      source: {{\n"
               "        dockerTag:{},\n      }},\n      arch: ['x86_64', 'aarch64'],\n    }},\n  }},\n}})\n")
PLAIN = f" '{IMAGE}'"
WITH_DIGEST = f"\n          '{IMAGE}@sha256:{'ab' * 32}'"  # on its own line, as the formatter puts a long one


def manifests(proj, fork):
    """The package's manifest in each: startos/ with the plain tag, the
    mirror and Start9's fork with the image's digest beside it (#1009)."""
    mirror = Path(os.environ["MIRROR_URL"])
    (proj / "startos" / "startos" / "manifest").mkdir(parents=True)
    (proj / "startos" / "startos" / "manifest" / "index.ts").write_text(MANIFEST_TS.format(PLAIN))
    git(proj, "add", "-A")
    git(proj, "commit", "-qm", "the manifest")
    (mirror / "startos" / "manifest").mkdir(parents=True)
    (mirror / "startos" / "manifest" / "index.ts").write_text(MANIFEST_TS.format(WITH_DIGEST))
    git(mirror, "add", "-A")
    git(mirror, "commit", "-qm", f"Sync from DigiMonk73/BTCTX-MCP@{git(proj, 'rev-parse', '--short', 'HEAD').strip()} (1.0.0:0)")
    git(fork, "pull", "-q")
    return proj / "startos" / "startos" / "manifest" / "index.ts", fork / "startos" / "manifest" / "index.ts"


def test_their_change_beside_the_images_digest_is_taken_without_the_digest(repos):
    """The mirror's tag has the digest, on a line of its own; startos/'s
    doesn't. Their change to the line under it must still apply here, and
    count as taken."""
    proj, fork = repos
    ours, theirs = manifests(proj, fork)
    theirs.write_text(theirs.read_text().replace("'aarch64']", "'aarch64', 'riscv64']"))
    git(fork, "commit", "-qam", "Start9 adds an architecture")
    assert run(proj, "--check", **FORKED).returncode == 1
    git(proj, "switch", "-qc", "start9-changes")
    applied = run(proj, "--apply", **FORKED)
    assert applied.returncode == 0, applied.stderr
    assert ours.read_text() == MANIFEST_TS.format(PLAIN).replace("'aarch64']", "'aarch64', 'riscv64']")
    git(proj, "add", "-A")
    git(proj, "commit", "-qm", "Take Start9's architecture")
    assert run(proj, "--check", **FORKED).returncode == 0


def test_a_digest_of_theirs_is_nothing_to_take(repos):
    """startos/ holds no digest: one Start9 writes on their fork changes
    no line of ours."""
    proj, fork = repos
    _, theirs = manifests(proj, fork)
    theirs.write_text(theirs.read_text().replace("ab" * 32, "cd" * 32))
    git(fork, "commit", "-qam", "Start9 pins another digest")
    checked = run(proj, "--check", **FORKED)
    assert checked.returncode == 0 and "nothing to take" in checked.stdout


def test_a_tag_of_theirs_is_theirs_to_take(repos):
    """Only the digest is left out: another image tag on their fork is a
    change like any other."""
    proj, fork = repos
    _, theirs = manifests(proj, fork)
    theirs.write_text(theirs.read_text().replace("v1.0.0", "v1.0.1"))
    git(fork, "commit", "-qam", "Start9 names another version")
    assert run(proj, "--check", **FORKED).returncode == 1


def test_a_comparison_that_fails_stops_the_check(repos, tmp_path):
    """Their manifest read as empty would hide their changes: a release
    must stop, never pass, when the digest can't be taken out."""
    proj, fork = repos
    _, theirs = manifests(proj, fork)
    theirs.write_text(theirs.read_text().replace("'aarch64']", "'aarch64', 'riscv64']"))
    git(fork, "commit", "-qam", "Start9 adds an architecture")
    broken = tmp_path / "broken"
    broken.mkdir()
    (broken / "python3").write_text("#!/bin/sh\nexit 127\n")
    (broken / "python3").chmod(0o755)
    checked = run(proj, "--check", **FORKED, PATH=f"{broken}{os.pathsep}{os.environ['PATH']}")
    assert checked.returncode == 1 and "can't read" in checked.stderr and "nothing to take" not in checked.stdout
    # Their side read after ours: a failure there stops it as well
    (broken / "python3").write_text(f"#!/bin/sh\n[ -e {broken}/once ] && exit 127\ntouch {broken}/once\n"
                                    f"exec {shutil.which('python3')} \"$@\"\n")
    theirs_failed = run(proj, "--check", **FORKED, PATH=f"{broken}{os.pathsep}{os.environ['PATH']}")
    assert theirs_failed.returncode == 1 and "can't read Start9-Community/BTCTX-StartOS's manifest" in theirs_failed.stderr
    (proj / "scripts" / "image_digest.py").unlink()
    assert run(proj, "--check", **FORKED).returncode == 1


def test_a_manifest_of_theirs_that_isnt_utf8_is_taken_as_it_is(repos):
    proj, fork = repos
    ours, theirs = manifests(proj, fork)
    theirs.write_bytes(theirs.read_bytes() + b"// caf\xe9\n")
    git(fork, "commit", "-qam", "Start9 adds a comment")
    assert run(proj, "--check", **FORKED).returncode == 1
    git(proj, "switch", "-qc", "start9-changes")
    assert run(proj, "--apply", **FORKED).returncode == 0
    assert ours.read_bytes() == MANIFEST_TS.format(PLAIN).encode() + b"// caf\xe9\n"


def test_a_second_image_of_theirs_leaves_ours_plain(repos):
    """Only BitcoinTX's digest is left out, wherever else dockerTag stands."""
    proj, fork = repos
    ours, theirs = manifests(proj, fork)
    sidecar = "export const tor = { dockerTag: 'ghcr.io/other/tor:v1' }\n"
    theirs.write_text(theirs.read_text() + sidecar)
    git(fork, "commit", "-qam", "Start9 adds an image")
    git(proj, "switch", "-qc", "start9-changes")
    assert run(proj, "--apply", **FORKED).returncode == 0
    assert ours.read_text() == MANIFEST_TS.format(PLAIN) + sidecar


def test_another_digest_on_their_fork_is_said(repos):
    """Nothing to take, but never silent: the sync then goes by their line
    for that tag (a tag alone stays alone, another digest stops it)."""
    proj, fork = repos
    _, theirs = manifests(proj, fork)
    theirs.write_text(MANIFEST_TS.format(PLAIN))
    git(fork, "commit", "-qam", "Start9 takes the digest off")
    checked = run(proj, "--check", **FORKED)
    assert checked.returncode == 0
    assert (f"Note: for the image's tag btctx-mcp:v1.0.0, Start9-Community/BTCTX-StartOS has no digest, "
            f"the mirror sha256:{'ab' * 32}.") in checked.stderr
    # The same line on both, or another version on theirs: nothing to say
    git(fork, "revert", "--no-edit", "HEAD")
    assert "Note:" not in run(proj, "--check", **FORKED).stderr
