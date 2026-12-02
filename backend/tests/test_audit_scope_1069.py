"""
The dependency audit reads every npm lock this repository holds (#1069):
`make audit-deps` and CI's audit job run `npm audit --audit-level=high` in
each folder with a package-lock.json. The StartOS package's was left out
until an advisory for one of its build tools showed only on the Security
tab; docs/MAINTENANCE.md ("Audit scope") says what is audited.
"""

import re
import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
AUDIT = "cd {folder} && npm audit --audit-level=high"


def npm_locks() -> list[str]:
    """The folders whose package-lock.json is in the repository."""
    listed = subprocess.run(["git", "ls-files", "--", "package-lock.json", "*/package-lock.json"],
                            cwd=ROOT, capture_output=True, text=True, check=True).stdout.split()
    return sorted(str(Path(path).parent) for path in listed)


def make_recipe(target: str) -> list[str]:
    """The commands of one Makefile target."""
    body = (ROOT / "Makefile").read_text().split(f"\n{target}:", 1)[1].split("\n", 1)[1]
    return [line.strip() for line in re.match(r"(?:\t.*\n)*", body)[0].splitlines()]


def ci_job(job: str) -> str:
    """One of ci.yml's jobs: its block."""
    body = (ROOT / ".github/workflows/ci.yml").read_text().split("\njobs:\n", 1)[1]
    parts = re.split(r"^  ([a-z][a-z0-9-]*):\n", body, flags=re.M)
    return dict(zip(parts[1::2], parts[2::2]))[job]


def ci_job_steps(job: str) -> list[str]:
    """Each step of one of ci.yml's jobs, whole: a step that is only a
    command reads `run: <command>`, with no `if:` or `continue-on-error:`
    beside it."""
    steps = ci_job(job).split("\n    steps:\n", 1)[1]
    steps = re.sub(r"^[ \t]*#.*\n?", "", steps, flags=re.M)  # a comment line is no part of a step
    return [step.strip() for step in re.split(r"^      - ", steps, flags=re.M)[1:]]


def test_the_repository_has_the_two_npm_locks():
    # A third lock must be put into the audit, or named here with why not
    assert npm_locks() == ["frontend", "startos"]


@pytest.mark.parametrize("folder", ["frontend", "startos"])
def test_make_audit_deps_reads_each_npm_lock(folder):
    assert AUDIT.format(folder=folder) in make_recipe("audit-deps")


@pytest.mark.parametrize("folder", ["frontend", "startos"])
def test_cis_audit_job_reads_each_npm_lock(folder):
    assert "run: " + AUDIT.format(folder=folder) in ci_job_steps("audit")


def test_cis_audit_job_cannot_pass_with_a_finding():
    assert "continue-on-error" not in ci_job("audit")


def test_the_audit_job_counts_for_ci_passed():
    # A red audit must stop a merge: "CI passed" needs the job
    body = (ROOT / ".github/workflows/ci.yml").read_text().split("\n  ci-passed:\n", 1)[1]
    needs = re.search(r"^    needs: \[([^\]]*)\]", body, flags=re.M)
    assert needs and "audit" in [job.strip() for job in needs[1].split(",")]


@pytest.mark.parametrize("doc", ["docs/MAINTENANCE.md", "docs/STARTOS-PACKAGE.md"])
def test_the_docs_say_the_package_is_audited(doc):
    text = " ".join((ROOT / doc).read_text().split())
    assert "#1069" in text
    assert "doesn't scan it" not in text
