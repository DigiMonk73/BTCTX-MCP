"""
scripts/sync-startos-mirror.sh, run against local repositories and a
stand-in `gh` (no network). Once Start9 has forked the mirror, every change
reaches their fork by pull request from the mirror's main, so the sync
commit goes on top of their fork's branch: the pull request then shows only
our changes, not theirs undone (#29, after Start9 merged their review,
Start9-Community/BTCTX-StartOS#1).
"""

import os
import shutil
import subprocess
from pathlib import Path

import pytest

from backend.tests.registry_stand_in import DIGEST, MOVED, registry

SCRIPTS = Path(__file__).resolve().parents[2] / "scripts"
IMAGE = "ghcr.io/digimonk73/btctx-mcp:v1.2.4"
MANIFEST_TS = "export const manifest = setupManifest({{\n  images: {{\n    main: {{\n      source: {{\n" \
              "        dockerTag:{},\n      }},\n    }},\n  }},\n}})\n"


def tag(image, digest=None):
    """A manifest's tag: beside dockerTag, or with its digest on a line of
    its own, as the package's formatter puts a long one."""
    return f"\n          '{image}@{digest}'" if digest else f" '{image}'"

FAKE_GH = """#!/bin/sh
case "$1 $2" in
  "pr list") printf '%s' "$FAKE_PR" ;;
  "api repos/"*/forks) printf '%s' "$FAKE_FORKS" ;;
  "api repos/"*) echo main ;;
esac
"""

FORKED = {"START9_FORK": "Start9-Community/BTCTX-StartOS", "START9_BRANCH": "main"}
BASE = "".join(f"line {n}\n" for n in range(1, 11))
THEIRS = BASE.replace("line 2\n", "line 2, as Start9 wants it\n")
CURRENT_TS = "export const current = VersionInfo.of({\n  version: '1.2.4:1',\n})\n"


def git(cwd, *args):
    return subprocess.run(["git", *args], cwd=cwd, check=True, capture_output=True, text=True).stdout.strip()


def write_package(root, main_ts, digest=None):
    """The package as startos/ has it; the mirror's has the image's digest
    beside its tag (#1009)."""
    (root / "startos" / "versions").mkdir(parents=True, exist_ok=True)
    (root / "startos" / "versions" / "current.ts").write_text(CURRENT_TS)
    (root / "startos" / "manifest").mkdir(exist_ok=True)
    (root / "startos" / "manifest" / "index.ts").write_text(MANIFEST_TS.format(tag(IMAGE, digest)))
    (root / "main.ts").write_text(main_ts)


@pytest.fixture
def repos(tmp_path, monkeypatch):
    """proj (BTCTX-MCP with startos/), mirror (bare, startos/ at its root), fork (a clone of the mirror)."""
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
    for var in ("START9_FORK", "START9_BRANCH", "FAKE_FORKS", "FAKE_PR", "MIRROR_BRANCH"):
        monkeypatch.delenv(var, raising=False)

    proj = tmp_path / "proj"
    (proj / "scripts").mkdir(parents=True)
    for name in ("sync-startos-mirror.sh", "start9-pull.sh", "image_digest.py"):
        shutil.copy(SCRIPTS / name, proj / "scripts" / name)
    write_package(proj / "startos", BASE)
    git(tmp_path, "init", "-q", "-b", "develop", str(proj))
    git(proj, "add", "-A")
    git(proj, "commit", "-qm", "package")

    seed = tmp_path / "seed"
    git(tmp_path, "init", "-q", "-b", "main", str(seed))
    write_package(seed, BASE, DIGEST)
    git(seed, "add", "-A")
    git(seed, "commit", "-qm", "Sync from DigiMonk73/BTCTX-MCP@aaaaaaa (1.2.4:0)")
    mirror = tmp_path / "mirror.git"
    git(tmp_path, "clone", "-q", "--bare", str(seed), str(mirror))

    fork = tmp_path / "fork"
    git(tmp_path, "clone", "-q", str(mirror), str(fork))
    monkeypatch.setenv("MIRROR_URL", str(mirror))
    monkeypatch.setenv("FORK_URL", str(fork))
    with registry() as address:
        monkeypatch.setenv("IMAGE_REGISTRY_URL", address)
        yield proj, mirror, fork, tmp_path / "out"


def run(proj, out, *args, **env):
    r = subprocess.run(
        ["bash", str(proj / "scripts" / "sync-startos-mirror.sh"), *args, str(out)],
        capture_output=True, text=True, env={**os.environ, **env},
    )
    assert r.returncode == 0, r.stderr
    return r


def start9_review(fork):
    """Start9 changes their fork, as their review did."""
    (fork / "main.ts").write_text(THEIRS)
    git(fork, "commit", "-qam", "Start9's review")
    return git(fork, "rev-parse", "HEAD")


def our_change_with_theirs(proj):
    """startos/ after scripts/start9-pull.sh --apply and a change of ours."""
    (proj / "startos" / "main.ts").write_text(THEIRS.replace("line 10\n", "line 10, ours\n"))
    git(proj, "commit", "-qam", "Take Start9's review, change line 10")


def test_the_sync_commit_goes_on_top_of_start9s_fork(repos):
    proj, mirror, fork, out = repos
    theirs = start9_review(fork)
    our_change_with_theirs(proj)
    r = run(proj, out, "--push", **FORKED)
    assert "Fast-forwarded" in r.stdout
    head = git(mirror, "rev-parse", "main")
    assert git(mirror, "rev-parse", "main~1") == theirs, "a fast-forward to their fork, then our one commit"
    assert git(mirror, "rev-list", "--merges", "main") == ""
    # What a pull request from the mirror's main to their fork shows: only ours.
    assert git(mirror, "diff", "--name-only", theirs, head) == "main.ts"
    assert git(mirror, "diff", "--numstat", theirs, head) == "1\t1\tmain.ts"


def test_an_open_pull_request_of_ours_leaves_the_mirror_as_it_is(repos):
    """Their branch is behind the mirror, already in it: no merge, no fast-forward."""
    proj, mirror, _, out = repos
    (proj / "startos" / "main.ts").write_text(BASE + "ours, not merged yet\n")
    git(proj, "commit", "-qam", "ours")
    run(proj, out, "--push", **FORKED)
    before = git(mirror, "rev-parse", "main")
    shutil.rmtree(out)

    (proj / "startos" / "main.ts").write_text(BASE + "ours, not merged yet\nmore\n")
    git(proj, "commit", "-qam", "more")
    r = run(proj, out, FAKE_PR="#3 BitcoinTX v1.2.5", **FORKED)
    assert "already in the mirror" in r.stdout
    assert git(out, "rev-parse", "HEAD~1") == before


def test_a_diverged_fork_is_merged_keeping_startos_as_the_content(repos):
    """E.g. Start9 squash-merged a pull request of ours: their branch is no longer behind or ahead."""
    proj, mirror, fork, out = repos
    # A pull request of ours that they squash instead of merging.
    (proj / "startos" / "main.ts").write_text(BASE + "ours\n")
    git(proj, "commit", "-qam", "ours")
    run(proj, out, "--push")
    (fork / "main.ts").write_text(BASE + "ours\n")
    git(fork, "commit", "-qam", "Squashed: ours")
    theirs = git(fork, "rev-parse", "HEAD")
    shutil.rmtree(out)

    (proj / "startos" / "main.ts").write_text(BASE + "ours\nmore\n")
    git(proj, "commit", "-qam", "more")
    r = run(proj, out, **FORKED)
    assert "diverged" in r.stderr
    git(out, "merge-base", "--is-ancestor", theirs, "HEAD")
    assert (out / "main.ts").read_text() == BASE + "ours\nmore\n"
    assert git(out, "diff", theirs, "HEAD") == git(out, "diff", "HEAD~1", "HEAD")


def test_before_start9_forks_the_sync_is_unchanged(repos):
    proj, mirror, _, out = repos
    before = git(mirror, "rev-parse", "main")
    our_change_with_theirs(proj)
    run(proj, out, "--push")
    assert git(mirror, "rev-parse", "main~1") == before
    assert (out / "main.ts").read_text() == THEIRS.replace("line 10\n", "line 10, ours\n")


def test_the_fork_is_found_through_github(repos):
    proj, mirror, fork, out = repos
    theirs = start9_review(fork)
    our_change_with_theirs(proj)
    run(proj, out, "--push", FAKE_FORKS="Start9-Community/BTCTX-StartOS\n")
    assert git(mirror, "rev-parse", "main~1") == theirs


def test_a_sync_that_would_undo_start9s_changes_stops(repos):
    """A docs-only sync by hand runs no release check: the sync does it itself."""
    proj, mirror, fork, out = repos
    before = git(mirror, "rev-parse", "main")
    start9_review(fork)
    (proj / "startos" / "main.ts").write_text(BASE.replace("line 10\n", "line 10, ours\n"))
    git(proj, "commit", "-qam", "ours, without theirs")
    r = subprocess.run(
        ["bash", str(proj / "scripts" / "sync-startos-mirror.sh"), "--push", str(out)],
        capture_output=True, text=True, env={**os.environ, **FORKED},
    )
    assert r.returncode == 1
    assert "start9-pull.sh --apply" in r.stderr
    assert git(mirror, "rev-parse", "main") == before, "nothing pushed"


def test_start9_changes_during_our_open_pull_request_stop_the_sync(repos):
    """Merging their commits then (keeping our tree) would record them as taken
    without their content: the sync stops instead, and nothing is pushed."""
    proj, mirror, fork, out = repos
    (proj / "startos" / "main.ts").write_text(BASE + "ours, not merged yet\n")
    git(proj, "commit", "-qam", "ours")
    run(proj, out, "--push", **FORKED)
    before = git(mirror, "rev-parse", "main")
    shutil.rmtree(out)
    start9_review(fork)

    (proj / "startos" / "main.ts").write_text(BASE + "ours, not merged yet\nmore\n")
    git(proj, "commit", "-qam", "more")
    r = subprocess.run(
        ["bash", str(proj / "scripts" / "sync-startos-mirror.sh"), "--push", str(out)],
        capture_output=True, text=True, env={**os.environ, "FAKE_PR": "#3 BitcoinTX v1.2.5", **FORKED},
    )
    assert r.returncode == 1 and "still open" in r.stderr
    assert git(mirror, "rev-parse", "main") == before, "nothing pushed"


def test_the_mirrors_manifest_carries_the_images_digest(repos):
    """startos/ keeps the plain tag; only the copy sent to the mirror gets
    the digest, so Start9's later build fetches the image this release
    published (#1009)."""
    proj, mirror, _, out = repos
    manifest = proj / "startos" / "startos" / "manifest" / "index.ts"
    manifest.write_text(MANIFEST_TS.format(tag(IMAGE.replace("1.2.4", "1.2.5"))))
    git(proj, "commit", "-qam", "1.2.5")
    r = run(proj, out, "--push")
    line = f"dockerTag: 'ghcr.io/digimonk73/btctx-mcp:v1.2.5@{DIGEST}',"
    assert f"The mirror's image: {line}" in r.stdout
    assert git(mirror, "show", "main:startos/manifest/index.ts") == MANIFEST_TS.format(
        tag("ghcr.io/digimonk73/btctx-mcp:v1.2.5", DIGEST)).strip()
    assert git(mirror, "diff", "--numstat", "main~1", "main") == "1\t1\tstartos/manifest/index.ts"
    assert "@sha256" not in manifest.read_text()
    assert git(proj, "status", "--porcelain") == ""


def test_a_sync_with_nothing_new_adds_no_commit(repos):
    """The same tag gives the same digest: a docs-only sync between
    releases changes nothing in the manifest."""
    proj, mirror, _, out = repos
    before = git(mirror, "rev-parse", "main")
    r = run(proj, out, "--push")
    assert "Mirror already matches startos/" in r.stdout
    assert git(mirror, "rev-parse", "main") == before


def sync(proj, out):
    return subprocess.run(["bash", str(proj / "scripts" / "sync-startos-mirror.sh"), "--push", str(out)],
                          capture_output=True, text=True)


def test_without_the_digest_nothing_is_committed_or_pushed(repos, monkeypatch):
    """The registry out of reach, or the image not published yet: the sync
    stops before it changes the mirror's folder, so the next run in that
    folder goes through."""
    proj, mirror, _, out = repos
    (proj / "startos" / "main.ts").write_text(THEIRS)
    git(proj, "commit", "-qam", "a change to send")
    before = git(mirror, "rev-parse", "main")
    address = os.environ["IMAGE_REGISTRY_URL"]
    monkeypatch.setenv("IMAGE_REGISTRY_URL", "http://127.0.0.1:9")  # the discard port: nothing answers
    r = sync(proj, out)
    assert r.returncode != 0 and "image_digest.py: can't reach 127.0.0.1:9" in r.stderr
    assert "Pushed" not in r.stdout and "Committed" not in r.stdout
    assert git(mirror, "rev-parse", "main") == before
    assert git(out, "status", "--porcelain") == ""
    monkeypatch.setenv("IMAGE_REGISTRY_URL", address)
    again = sync(proj, out)
    assert again.returncode == 0 and "Pushed" in again.stdout, again.stderr
    assert git(mirror, "show", "main:main.ts") == THEIRS.strip()


def test_a_tag_that_was_moved_stops_the_sync(repos, monkeypatch):
    """The mirror has a digest for this tag and the registry now gives
    another: what the digest is there to catch. Nothing is written over
    it, not even at a docs-only sync."""
    proj, mirror, _, out = repos
    (proj / "startos" / "notes.txt").write_text("A word more.\n")
    git(proj, "add", "-A")
    git(proj, "commit", "-qm", "a note")
    before = git(mirror, "rev-parse", "main")
    with registry(MOVED) as address:
        monkeypatch.setenv("IMAGE_REGISTRY_URL", address)
        r = sync(proj, out)
    assert r.returncode != 0 and "the tag was moved, or Start9 wrote another digest" in r.stderr
    assert f"the mirror has {DIGEST} for {IMAGE}" in r.stderr
    assert git(mirror, "rev-parse", "main") == before


def test_a_tag_the_mirror_has_without_a_digest_keeps_its_line(repos, tmp_path, monkeypatch):
    """The mirror as it is before its first digest, or after Start9 took one
    off: a docs-only sync changes no line of the manifest (a build would
    start there), and asks no registry."""
    proj, mirror, fork, out = repos
    plain = tmp_path / "plain"
    git(tmp_path, "clone", "-q", str(mirror), str(plain))
    (plain / "startos" / "manifest" / "index.ts").write_text(MANIFEST_TS.format(tag(IMAGE)))
    git(plain, "commit", "-qam", "Sync from DigiMonk73/BTCTX-MCP@bbbbbbb (1.2.4:0)")
    git(plain, "push", "-q", "origin", "HEAD:main")
    git(fork, "pull", "-q")
    (proj / "startos" / "notes.txt").write_text("A word more.\n")
    git(proj, "add", "-A")
    git(proj, "commit", "-qm", "a note")
    monkeypatch.setenv("IMAGE_REGISTRY_URL", "http://127.0.0.1:9")
    r = run(proj, out, "--push")
    assert f"The mirror's image: dockerTag: '{IMAGE}', kept without a digest" in r.stdout
    assert git(mirror, "diff", "--name-only", "main~1", "main") == "notes.txt"
    assert "@sha256" not in git(mirror, "show", "main:startos/manifest/index.ts")


def squashed_then(fork, manifest_tag):
    """Start9 squash-merges what the mirror has (so their branch diverges
    from it, as at every release), then writes the image's tag their way."""
    (fork / "main.ts").write_text(BASE + "ours\n")
    git(fork, "commit", "-qam", "Squashed: ours")
    (fork / "startos" / "manifest" / "index.ts").write_text(MANIFEST_TS.format(manifest_tag))
    git(fork, "commit", "-qam", "Start9 changes the image's line")


def a_release_of_ours(proj, out):
    (proj / "startos" / "main.ts").write_text(BASE + "ours\n")
    git(proj, "commit", "-qam", "ours")
    run(proj, out, "--push")
    shutil.rmtree(out)


def test_a_digest_start9_took_off_stays_off_for_that_version(repos, monkeypatch):
    """Their fork has the tag alone: the next sync keeps it so, and asks no
    registry. Putting ours back would undo their change in the pull request."""
    proj, mirror, fork, out = repos
    a_release_of_ours(proj, out)
    squashed_then(fork, tag(IMAGE))
    (proj / "startos" / "notes.txt").write_text("A word more.\n")
    git(proj, "add", "-A")
    git(proj, "commit", "-qm", "a note")
    monkeypatch.setenv("IMAGE_REGISTRY_URL", "http://127.0.0.1:9")
    r = run(proj, out, "--push", **FORKED)
    assert "diverged" in r.stderr and "kept without a digest" in r.stdout
    assert "@sha256" not in git(mirror, "show", "main:startos/manifest/index.ts")
    assert git(mirror, "diff", "--name-only", git(fork, "rev-parse", "HEAD"), "main") == "notes.txt"


def test_another_digest_of_start9s_stops_the_sync(repos):
    proj, mirror, fork, out = repos
    a_release_of_ours(proj, out)
    squashed_then(fork, tag(IMAGE, "sha256:" + "ef" * 32))
    (proj / "startos" / "notes.txt").write_text("A word more.\n")
    git(proj, "add", "-A")
    git(proj, "commit", "-qm", "a note")
    before = git(mirror, "rev-parse", "main")
    r = subprocess.run(["bash", str(proj / "scripts" / "sync-startos-mirror.sh"), "--push", str(out)],
                       capture_output=True, text=True, env={**os.environ, **FORKED})
    assert r.returncode != 0 and f"Start9's fork has sha256:{'ef' * 32} for {IMAGE}" in r.stderr
    assert git(mirror, "rev-parse", "main") == before


def test_a_new_version_gets_its_digest_whatever_the_fork_says(repos):
    """A tag the mirror doesn't have yet is new: their fork already naming
    it alone doesn't switch the digest off."""
    proj, mirror, fork, out = repos
    newer = IMAGE.replace("1.2.4", "1.2.5")
    (fork / "startos" / "manifest" / "index.ts").write_text(MANIFEST_TS.format(tag(newer)))
    git(fork, "commit", "-qam", "Start9 names the next version")
    (proj / "startos" / "startos" / "manifest" / "index.ts").write_text(MANIFEST_TS.format(tag(newer)))
    git(proj, "commit", "-qam", "1.2.5")
    r = run(proj, out, "--push", **FORKED)
    assert f"dockerTag: '{newer}@{DIGEST}'," in r.stdout
    assert f"{newer}@{DIGEST}" in git(mirror, "show", "main:startos/manifest/index.ts")
