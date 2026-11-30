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
    """Whether a line of the repository's own .gitignore ignores the path."""
    # this computer's own ignore files don't count: the global one is switched off, and a
    # rule from .git/info/exclude is told apart by the file git names as the rule's source
    asked = ["git", "-c", "core.excludesFile=/dev/null", "check-ignore", "-v", "--no-index", path]
    answer = subprocess.run(asked, cwd=ROOT, capture_output=True, text=True)
    assert answer.returncode in (0, 1), answer.stderr  # 1 is git's "not ignored"; anything else is git failing
    return answer.stdout.startswith(".gitignore:")


def tracked_files():
    return subprocess.run(["git", "ls-files"], cwd=ROOT, capture_output=True, text=True, check=True).stdout.splitlines()


def test_no_local_settings_file_is_tracked():
    assert [path for path in tracked_files() if Path(path).name == LOCAL_SETTINGS] == []


@pytest.mark.parametrize("folder", [".claude", "backend/.claude", "frontend/.claude", "startos/.claude"])
def test_the_repository_ignores_the_local_settings_file(folder):
    assert ignored_by_the_repository(f"{folder}/{LOCAL_SETTINGS}")


@pytest.mark.parametrize("shared", [".claude/launch.json", ".claude/rules/tax-and-security.md"])
def test_the_shared_claude_files_are_tracked_and_not_ignored(shared):
    # ignoring all of .claude/ would also keep the rules every session reads out of a commit
    assert not ignored_by_the_repository(shared)
    assert shared in tracked_files()


def test_the_image_gets_no_claude_folder():
    # backend/ is copied whole into the image (Dockerfile): a .claude/ folder inside it would go along
    lines = (ROOT / ".dockerignore").read_text().splitlines()
    assert ".claude/" in lines
    assert "**/.claude/" in lines
