"""
Claude Code saves every "don't ask again" command, whole, in
.claude/settings.local.json: a token typed into a command is saved with it
(GitGuardian, 2026-11-25, found thousands of them in public repositories
and Docker images). The file belongs to one computer. This repository's own
ignore files keep it out of a commit and out of the image on any computer,
not only on one whose own git settings happen to ignore it.
"""

import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
LOCAL_SETTINGS = "settings.local.json"


def ignored_by_the_repository(path):
    """Whether the repository's own .gitignore ignores the path: this computer's git ignore file is left out."""
    asked = ["git", "-c", "core.excludesFile=/dev/null", "check-ignore", "-q", "--no-index", path]
    return subprocess.run(asked, cwd=ROOT, capture_output=True).returncode == 0


def test_no_local_settings_file_is_tracked():
    tracked = subprocess.run(["git", "ls-files"], cwd=ROOT, capture_output=True, text=True, check=True).stdout
    assert [path for path in tracked.splitlines() if Path(path).name == LOCAL_SETTINGS] == []


@pytest.mark.parametrize("folder", [".claude", "backend/.claude", "frontend/.claude", "startos/.claude"])
def test_the_repository_ignores_the_local_settings_file(folder):
    assert ignored_by_the_repository(f"{folder}/{LOCAL_SETTINGS}")


@pytest.mark.parametrize("shared", [".claude/launch.json", ".claude/rules/tax-and-security.md"])
def test_the_shared_claude_files_stay_tracked(shared):
    # ignoring all of .claude/ would also keep the rules every session reads out of a commit
    assert not ignored_by_the_repository(shared)


def test_the_image_gets_no_claude_folder():
    # backend/ is copied whole into the image (Dockerfile): a .claude/ folder inside it would go along
    lines = (ROOT / ".dockerignore").read_text().splitlines()
    assert ".claude/" in lines
    assert "**/.claude/" in lines
