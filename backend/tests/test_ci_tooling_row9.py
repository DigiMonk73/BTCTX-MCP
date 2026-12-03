"""
Row 9's tooling (#972): the .dmg check tried again when hdiutil can't open
the image it just made (#946), and the IRS forms watch every day in December
and January, when the next year's final forms usually come.

And #1096: another process held a lock on the image past every try, so a
fresh copy is verified then and takes the image's place. The .dmg that's
left has always passed hdiutil verify.

And #1101: a Mac job GitHub never gave a runner. Nothing of ours causes or
mends it, so the guides say how to tell it and what to do in a release run,
and the last tests here hold their words to the workflows.
"""

import os
import re
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

from backend.tests.test_texts_2_0_357 import flat

ROOT = Path(__file__).resolve().parents[2]
MAC_APP = ROOT / "scripts" / "mac-app.sh"
IRS_WATCH = (ROOT / ".github" / "workflows" / "irs-forms-watch.yml").read_text()
CI = (ROOT / ".github" / "workflows" / "ci.yml").read_text()
RELEASE = (ROOT / ".github" / "workflows" / "release.yml").read_text()
NO_RUNNER = "The job was not acquired by Runner of type hosted even after multiple attempts"
DMG = "BitcoinTX-macOS.dmg"
COPY = "BitcoinTX-macOS.copy.dmg"

pytestmark = pytest.mark.skipif(shutil.which("bash") is None, reason="needs bash")
on_a_mac = pytest.mark.skipif(sys.platform != "darwin" or shutil.which("hdiutil") is None, reason="hdiutil's macOS")

# A stand-in hdiutil: `verify` fails on the image its first $FAILS times as
# #946's did, on a copy of it its first $COPY_FAILS times, then passes
FAKE_HDIUTIL = """#!/usr/bin/env bash
[ "$1" = verify ] || exit 2
count_file="$FAKE_DIR/verified-$2"
n=$(( $(cat "$count_file" 2>/dev/null || echo 0) + 1 ))
echo "$n" > "$count_file"
case "$2" in *.copy.dmg) fails="$COPY_FAILS" ;; *) fails="$FAILS" ;; esac
if [ "$n" -le "$fails" ]; then
  echo "hdiutil: verify failed - Resource temporarily unavailable" >&2
  exit 1
fi
echo "checksum of \\"$2\\" is VALID" >&2
"""


def verify_dmg(folder: Path, env: dict) -> subprocess.CompletedProcess:
    """mac-app.sh's verify_dmg on the image in the folder, without a pause between tries."""
    return subprocess.run(["bash", "-c", f'source "{MAC_APP}" && verify_dmg {DMG}'], cwd=folder,
                          env={**os.environ, **env, "DMG_VERIFY_PAUSE": "0", "RUNNER_ENVIRONMENT": ""},
                          capture_output=True, text=True, timeout=60)


def verify(tmp_path: Path, fails: int, copy_fails: int = 0) -> tuple[subprocess.CompletedProcess, int, int]:
    """verify_dmg with the stand-in: its result, and how often it verified the image and a copy."""
    bin_dir, work = tmp_path / "bin", tmp_path / "work"
    bin_dir.mkdir()
    work.mkdir()
    (bin_dir / "hdiutil").write_text(FAKE_HDIUTIL)
    (bin_dir / "hdiutil").chmod(0o755)
    (work / DMG).write_bytes(b"the image")
    run = verify_dmg(work, {"PATH": f"{bin_dir}:{os.environ['PATH']}", "FAKE_DIR": str(tmp_path),
                            "FAILS": str(fails), "COPY_FAILS": str(copy_fails)})

    def times(name: str) -> int:
        count = tmp_path / f"verified-{name}"
        return int(count.read_text()) if count.exists() else 0

    return run, times(DMG), times(COPY)


def test_a_dmg_hdiutil_cant_open_yet_is_verified_again(tmp_path):
    run, tries, copy_tries = verify(tmp_path, fails=1)
    assert run.returncode == 0, run.stderr
    assert tries == 2 and "is VALID" in run.stderr
    assert copy_tries == 0 and "fresh copy" not in run.stderr  # the image itself passed: no copy
    assert sorted(f.name for f in (tmp_path / "work").iterdir()) == [DMG]


def test_a_dmg_that_never_verifies_still_fails(tmp_path):
    run, tries, copy_tries = verify(tmp_path, fails=99, copy_fails=99)
    assert run.returncode != 0
    assert tries == 5 and copy_tries == 5
    assert "hdiutil verify failed on BitcoinTX-macOS.dmg and on a fresh copy of it" in run.stderr
    assert not (tmp_path / "work" / COPY).exists()  # no unverified copy left to mistake for the image


def test_a_dmg_held_past_every_try_is_verified_as_a_fresh_copy(tmp_path):
    """#1096: five tries on the image failed. The copy that passes becomes the image."""
    work = tmp_path / "work"
    run, tries, copy_tries = verify(tmp_path, fails=99)
    assert run.returncode == 0, run.stderr
    assert tries == 5 and copy_tries == 1
    assert "never passed on BitcoinTX-macOS.dmg: verifying a fresh copy" in run.stderr
    assert sorted(f.name for f in work.iterdir()) == [DMG]
    assert (work / DMG).read_bytes() == b"the image"


def test_the_fresh_copy_gets_its_tries_too(tmp_path):
    run, tries, copy_tries = verify(tmp_path, fails=99, copy_fails=2)
    assert run.returncode == 0, run.stderr
    assert tries == 5 and copy_tries == 3


@pytest.fixture(scope="module")
def real_image(tmp_path_factory) -> bytes:
    """A small disk image made by the real hdiutil, as `package` makes the app's (once: it takes seconds)."""
    folder = tmp_path_factory.mktemp("image")
    (folder / "src").mkdir()
    (folder / "src" / "file").write_bytes(os.urandom(200_000))
    subprocess.run(["hdiutil", "create", "-volname", "T", "-srcfolder", "src", "-ov", "-format", "UDZO", DMG],
                   cwd=folder, check=True, capture_output=True, timeout=120)
    return (folder / DMG).read_bytes()


HOLD = "import fcntl, sys, time; f = open(sys.argv[1], 'rb'); fcntl.flock(f, fcntl.LOCK_EX); print('held', flush=True); time.sleep(120)"


@on_a_mac
@pytest.mark.xdist_group("hdiutil")
def test_the_real_hdiutil_verifies_a_copy_of_an_image_another_process_holds(tmp_path, real_image):
    """What #1096's run met, made here: an exclusive lock on the image, held by another process."""
    image = tmp_path / DMG
    image.write_bytes(real_image)
    inode = image.stat().st_ino
    holder = subprocess.Popen([sys.executable, "-c", HOLD, str(image)], stdout=subprocess.PIPE, text=True)
    try:
        assert holder.stdout.readline().strip() == "held"
        run = verify_dmg(tmp_path, {})
    finally:
        holder.kill()
        holder.wait()
    # CI's own words (run 46967323144), five times, then the copy's checksum
    assert run.stderr.count('unable to recognize "BitcoinTX-macOS.dmg" as a disk image. (Resource temporarily unavailable)') == 5
    assert run.returncode == 0, run.stderr
    assert 'checksum of "BitcoinTX-macOS.copy.dmg" is VALID' in run.stderr
    # The image at the path is the verified copy: another file, the same bytes
    assert image.stat().st_ino != inode and image.read_bytes() == real_image
    assert not (tmp_path / COPY).exists()


@on_a_mac
@pytest.mark.xdist_group("hdiutil")
def test_the_real_hdiutil_fails_a_broken_image_and_its_copy(tmp_path, real_image):
    (tmp_path / DMG).write_bytes(real_image[:-600])  # its last block, which says what it is, cut off
    run = verify_dmg(tmp_path, {})
    assert run.returncode != 0
    assert "hdiutil verify failed on BitcoinTX-macOS.dmg and on a fresh copy of it" in run.stderr
    assert not (tmp_path / COPY).exists()


def test_the_package_step_verifies_through_it():
    script = MAC_APP.read_text()
    assert 'verify_dmg "$stem.dmg"' in script
    assert 'hdiutil verify "$stem' not in script  # only through verify_dmg


def test_the_irs_watch_runs_daily_in_december_and_january():
    assert 'cron: "0 14 * 12,1 *"' in IRS_WATCH
    assert 'cron: "0 14 * 2-11 1"' in IRS_WATCH


def test_the_guides_say_what_a_mac_job_without_a_runner_looks_like_and_needs():
    testing = flat((ROOT / "docs" / "TESTING.md").read_text())
    releasing = flat((ROOT / "docs" / "RELEASING.md").read_text())
    for guide in (testing, releasing):
        for words in (NO_RUNNER, "#1101", "`gh run rerun <run id> --failed`"):
            assert flat(words) in guide, words
    assert "Never push the branch again" in releasing


def job(workflow: str, name: str) -> str:
    """One job of a workflow file: from its name to the next job's."""
    assert f"\n  {name}:\n" in workflow, name
    return re.split(r"\n  [\w-]+:\n", workflow.split(f"\n  {name}:\n", 1)[1], maxsplit=1)[0]


def test_what_the_guides_say_of_the_workflows_is_so():
    # "the Mac jobs have no time limit of ours": none that could be taken for GitHub's 15 minutes
    for mac_job in (job(CI, "macos-app"), job(CI, "audit-macos"), job(RELEASE, "macos")):
        assert "runs-on: macos-latest" in mac_job and "timeout-minutes" not in mac_job
    # "nothing is tagged or released until the Mac and StartOS builds have both passed"
    assert "  release:\n    needs: [check, macos, s9pk]\n" in RELEASE
    # A release run is never cancelled by a newer one; a re-run takes its place in line
    assert "group: release-${{ github.ref }}\n  cancel-in-progress: false\n" in RELEASE
    # The step the release guide names, and the same script in both workflows
    assert "name: Unsigned .dmg and .zip (same steps as ci.yml)" in RELEASE
    assert RELEASE.count('scripts/mac-app.sh package >> "$GITHUB_OUTPUT"') == 1
    assert CI.count('scripts/mac-app.sh package >> "$GITHUB_OUTPUT"') == 1
