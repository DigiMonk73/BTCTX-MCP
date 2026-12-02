"""
backend/tests/test_branch_rules.py

The pre-push branch rules (.githooks/branch-rules.sh, AGENTS.md "Branches"):
main only fast-forwards to commits already on GitHub's develop
(origin/develop) and is never deleted, rewound or force-pushed; 2.0 is
never deleted, rewound or force-pushed, and a pin/* tag (the 2.0 build's
pin/2.0-*, maintenance's pin/<version>-before-<N>) is never moved or deleted
(a new one is fine); staging, retired (#901), is only ever
deleted, never pushed to. Other AI
assistants work in this repo too, so the rule is enforced, not just written
down.

History in a temp repo: A (main) -> B (develop, also origin/develop) -> D (on
a local develop only, never pushed: develop takes changes by pull request);
C branches off A. Each case feeds the script the line git gives pre-push.
"""

import os
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

SCRIPT = Path(__file__).resolve().parents[2] / ".githooks" / "branch-rules.sh"
ZERO = "0" * 40

pytestmark = pytest.mark.skipif(
    not (shutil.which("git") and shutil.which("bash")), reason="needs git and bash"
)


@pytest.fixture(scope="module")
def repo(tmp_path_factory):
    path = tmp_path_factory.mktemp("branches")
    env = {**os.environ, "GIT_CONFIG_GLOBAL": os.devnull, "GIT_CONFIG_NOSYSTEM": "1"}

    def git(*args):
        return subprocess.run(
            ["git", "-c", "user.name=t", "-c", "user.email=t@t", "-c", "commit.gpgsign=false", *args],
            cwd=path, env=env, check=True, capture_output=True, text=True,
        ).stdout.strip()

    git("init", "-q", "-b", "main")
    git("commit", "-q", "--allow-empty", "-m", "A")
    a = git("rev-parse", "HEAD")
    git("checkout", "-q", "-b", "develop")
    git("commit", "-q", "--allow-empty", "-m", "B")
    b = git("rev-parse", "HEAD")
    git("update-ref", "refs/remotes/origin/develop", b)
    git("commit", "-q", "--allow-empty", "-m", "D")
    d = git("rev-parse", "HEAD")
    git("checkout", "-q", "-b", "other", a)
    git("commit", "-q", "--allow-empty", "-m", "C")
    c = git("rev-parse", "HEAD")
    return path, env, {"A": a, "B": b, "C": c, "D": d, "0": ZERO}


def push(repo, *lines):
    path, env, sha = repo
    stdin = "".join(
        f"{ref} {sha[local]} {ref} {sha[remote]}\n" for ref, local, remote in lines
    )
    return subprocess.run(
        ["bash", str(SCRIPT)], cwd=path, env=env, input=stdin, capture_output=True, text=True
    )


@pytest.mark.parametrize(
    "lines",
    [
        [("refs/heads/main", "B", "A")],       # fast-forward to develop
        [("refs/heads/main", "B", "0")],       # main created at a develop commit
        [("refs/heads/develop", "B", "A")],    # other branches aren't checked
        [("refs/heads/develop", "C", "B")],
        [("refs/heads/2.0", "B", "A")],        # 2.0 moves on
        [("refs/heads/2.0", "B", "0")],        # 2.0 created
        [("refs/heads/2.0-b1-yardsticks", "A", "B")],  # a step's branch isn't 2.0
        [("refs/tags/pin/2.0-step-1", "B", "0")],      # a new pin
        [("refs/tags/pin/2.0-step-1", "B", "B")],      # a pin pushed again unchanged
        [("refs/tags/pin/2.0.5-before-1100", "B", "0")],  # a maintenance pin
        [("refs/tags/v1.2.9", "B", "0")],      # other tags aren't checked here
        [("refs/heads/staging", "0", "B")],    # the retired staging deleted
        [],                                    # make check-fast: no refs
    ],
)
def test_allowed(repo, lines):
    assert push(repo, *lines).returncode == 0


@pytest.mark.parametrize(
    "lines, message",
    [
        ([("refs/heads/main", "C", "A")], "only takes commits already on GitHub's develop"),
        ([("refs/heads/develop", "B", "A"), ("refs/heads/main", "C", "A")],
         "only takes commits already on GitHub's develop"),
        ([("refs/heads/main", "D", "A")], "only takes commits already on GitHub's develop"),
        ([("refs/heads/main", "0", "A")], "can't be deleted"),
        ([("refs/heads/main", "A", "B")], "can't be rewound or force-pushed"),
        ([("refs/heads/2.0", "0", "B")], "2.0 can't be deleted"),
        ([("refs/heads/2.0", "A", "B")], "2.0 can't be rewound or force-pushed"),
        ([("refs/heads/2.0", "C", "B")], "2.0 can't be rewound or force-pushed"),
        ([("refs/heads/develop", "B", "A"), ("refs/heads/2.0", "C", "B")],
         "2.0 can't be rewound or force-pushed"),
        ([("refs/tags/pin/2.0-step-1", "C", "B")], "pin/2.0-step-1 can't be moved or deleted"),
        ([("refs/tags/pin/2.0-step-2a", "0", "B")], "pin/2.0-step-2a can't be moved or deleted"),
        ([("refs/tags/pin/2.0.5-before-1100", "C", "B")],
         "pin/2.0.5-before-1100 can't be moved or deleted"),
        ([("refs/tags/pin/2.0.5-before-1100", "0", "B")],
         "pin/2.0.5-before-1100 can't be moved or deleted"),
        ([("refs/heads/staging", "B", "A")], "staging is retired"),
        ([("refs/heads/staging", "B", "0")], "staging is retired"),
    ],
)
def test_refused(repo, lines, message):
    result = push(repo, *lines)
    assert result.returncode != 0
    assert message in result.stderr


def test_pre_push_hook_unsets_the_repository_variables():
    """Else the tests it runs inherit GIT_DIR and `git init` the repository being pushed."""
    hook = SCRIPT.with_name("pre-push").read_text()
    assert "unset $(git rev-parse --local-env-vars)" in hook


def test_suite_run_from_a_worktree_hook_leaves_the_repository_alone(tmp_path):
    """The throwaway-repository tests, run with the GIT_DIR a hook gets in a worktree."""
    main = tmp_path / "main"
    for args in (["init", "-q", str(main)],
                 ["-C", str(main), "commit", "-q", "--allow-empty", "-m", "c"],
                 ["-C", str(main), "worktree", "add", "-q", str(tmp_path / "wt")]):
        subprocess.run(["git", "-c", "user.name=t", "-c", "user.email=t@example.com", *args],
                       check=True, capture_output=True)
    config = (main / ".git" / "config").read_text()
    root = Path(__file__).resolve().parents[2]
    result = subprocess.run(
        [sys.executable, "-m", "pytest", "-q", "-p", "no:cacheprovider",
         f"{__file__}::test_allowed", "backend/tests/test_start9_pull.py"],
        cwd=root, env={**os.environ, "GIT_DIR": str(main / ".git" / "worktrees" / "wt")},
        capture_output=True, text=True,
    )
    assert result.returncode == 0, result.stdout[-2000:]
    assert (main / ".git" / "config").read_text() == config
