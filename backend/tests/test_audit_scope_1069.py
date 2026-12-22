"""
The dependency audit reads every npm lock this repository holds (#1069) and
keeps any temporary vulnerability exception narrow and pinned (#1194):
`make audit-deps` and CI's audit jobs run `pip-audit` on the locks and dev
tools plus `npm audit --audit-level=high` in each folder with a
package-lock.json; docs/MAINTENANCE.md ("Audit scope") says what is audited.
"""

import os
import re
import shlex
import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
AUDIT = "cd {folder} && npm audit --audit-level=high"
# Temporary exception for unpatched pillow==13.0.0 (docs/MAINTENANCE.md, "Audit scope"; #1194).
PILLOW_EXCEPTION = "CVE-2026-137940"
PILLOW_PIN = "13.0.0"
IGNORED_DIRS = {".git", ".venv", "__pycache__", "build", "dist", "node_modules"}
CODE_SUFFIXES = {".py", ".spec", ".sh", ".mako"}
LOCK_AUDIT_COMMANDS = [
    (
        "ci.yml:audit",
        f"pip-audit --disable-pip --ignore-vuln {PILLOW_EXCEPTION}"
        " -r backend/requirements.txt -r desktop/requirements.txt"
        " -r .github/release-tools/requirements.txt",
    ),
    (
        "ci.yml:audit-macos",
        f"pip-audit --disable-pip --ignore-vuln {PILLOW_EXCEPTION}"
        " -r backend/requirements.txt -r desktop/requirements.txt",
    ),
    (
        "Makefile:audit-deps",
        f"$(PY) -m pip_audit --disable-pip --ignore-vuln {PILLOW_EXCEPTION}"
        " -r backend/requirements.txt -r desktop/requirements.txt"
        " -r .github/release-tools/requirements.txt",
    ),
]
OTHER_AUDIT_COMMANDS = [
    ("ci.yml:audit", "pip-audit -r requirements-dev.txt"),
    ("ci.yml:audit", AUDIT.format(folder="frontend")),
    ("ci.yml:audit", AUDIT.format(folder="startos")),
    ("Makefile:audit-deps", "$(PY) -m pip_audit -r requirements-dev.txt"),
    ("Makefile:audit-deps", AUDIT.format(folder="frontend")),
    ("Makefile:audit-deps", AUDIT.format(folder="startos")),
]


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


def audit_commands() -> list[tuple[str, str]]:
    """Every pip-audit / npm audit command across CI audit jobs and Makefile."""
    found: list[tuple[str, str]] = []
    for job in ("audit", "audit-macos"):
        for step in ci_job_steps(job):
            if "pip-audit" in step or "pip_audit" in step or "npm audit" in step:
                is_single_run = step.startswith("run: ") and "\n" not in step
                cmd = step.removeprefix("run: ") if is_single_run else step
                found.append((f"ci.yml:{job}", cmd))
    for line in make_recipe("audit-deps"):
        if "pip_audit" in line or "pip-audit" in line or "npm audit" in line:
            found.append(("Makefile:audit-deps", line))
    return found


def ignored_vulns(command: str) -> list[str]:
    """All vulnerability IDs passed to --ignore-vuln in one audit command."""
    tokens = shlex.split(command)
    ids: list[str] = []
    i = 0
    while i < len(tokens):
        token = tokens[i]
        if token == "--ignore-vuln":
            ids.append(tokens[i + 1] if i + 1 < len(tokens) else "")
            i += 2
            continue
        if token.startswith("--ignore-vuln="):
            ids.append(token.split("=", 1)[1])
        i += 1
    return ids


def code_files_in(folder: str) -> list[Path]:
    """All Python, spec, shell and template source files under one folder."""
    files: list[Path] = []
    for dirpath, dirnames, filenames in os.walk(ROOT / folder):
        # Prune build and virtualenv directories before descending into them.
        dirnames[:] = [d for d in sorted(dirnames) if d not in IGNORED_DIRS]
        base = Path(dirpath)
        for name in sorted(filenames):
            path = base / name
            if path.suffix.lower() in CODE_SUFFIXES:
                files.append(path)
    return files


def test_the_repository_has_the_two_npm_locks():
    # A third lock must be put into the audit, or named here with why not
    assert npm_locks() == ["frontend", "startos"]


@pytest.mark.parametrize("folder", ["frontend", "startos"])
def test_make_audit_deps_reads_each_npm_lock(folder):
    assert AUDIT.format(folder=folder) in make_recipe("audit-deps")


@pytest.mark.parametrize("folder", ["frontend", "startos"])
def test_cis_audit_job_reads_each_npm_lock(folder):
    assert "run: " + AUDIT.format(folder=folder) in ci_job_steps("audit")


@pytest.mark.parametrize("job", ["audit", "audit-macos"])
def test_cis_audit_job_cannot_pass_with_a_finding(job):
    assert "continue-on-error" not in ci_job(job)


def test_the_audit_job_counts_for_ci_passed():
    # A red audit must stop a merge: "CI passed" needs the job
    body = (ROOT / ".github/workflows/ci.yml").read_text().split("\n  ci-passed:\n", 1)[1]
    needs = re.search(r"^    needs: \[([^\]]*)\]", body, flags=re.M)
    assert needs and "audit" in [job.strip() for job in needs[1].split(",")]


def test_only_the_three_lock_audits_ignore_the_pillow_advisory():
    # Only the three commands reading backend/requirements.txt carry the single
    # temporary Pillow exception; dev-tools and npm audits carry none (#1194).
    commands = audit_commands()
    assert sorted(commands) == sorted(LOCK_AUDIT_COMMANDS + OTHER_AUDIT_COMMANDS)
    for _, cmd in LOCK_AUDIT_COMMANDS:
        assert ignored_vulns(cmd) == [PILLOW_EXCEPTION]
    for _, cmd in OTHER_AUDIT_COMMANDS:
        assert ignored_vulns(cmd) == []
        assert "--ignore" not in cmd


def test_no_other_workflow_or_make_target_ignores_a_vulnerability():
    # Catch any --ignore-vuln (including pip-audit's argparse abbreviations
    # such as --ig or --ignore, without matching shasum's --ignore-missing)
    # added outside the three pinned lock audit commands.
    ignore_flag = re.compile(
        r"--ig(?:n(?:o(?:r(?:e(?:-v(?:u(?:l(?:n)?)?)?)?)?)?)?)?(?:(?:=|\s+)(\S+)|(?=\s|$))"
    )
    workflows = sorted(
        p for p in (ROOT / ".github/workflows").iterdir() if p.suffix in {".yml", ".yaml"}
    )
    sources = [ROOT / "Makefile", *workflows]
    found: list[tuple[str, list[str]]] = []
    for path in sources:
        non_comments = "\n".join(
            line for line in path.read_text().splitlines() if not line.lstrip().startswith("#")
        )
        ids = ignore_flag.findall(non_comments)
        if ids:
            found.append((path.relative_to(ROOT).as_posix(), ids))
    assert found == [
        ("Makefile", [PILLOW_EXCEPTION]),
        (".github/workflows/ci.yml", [PILLOW_EXCEPTION, PILLOW_EXCEPTION]),
    ]


def test_pillow_exception_fails_once_pillow_is_updated():
    # Updating pillow past 13.0.0 — or adding pillow to desktop/ or
    # release-tools — must break this test so the temporary exception is
    # removed or re-checked (#1194).
    backend_lock = (ROOT / "backend/requirements.txt").read_text()
    pillow_lines = re.findall(r"(?im)^pillow\b.*", backend_lock)
    assert len(pillow_lines) == 1
    assert re.findall(r"(?im)^pillow==([^\s\\;]+)", backend_lock) == [PILLOW_PIN]
    for other_lock in ("desktop/requirements.txt", ".github/release-tools/requirements.txt"):
        assert re.findall(r"(?im)^pillow\b.*", (ROOT / other_lock).read_text()) == []


def test_no_app_code_uses_imagemath():
    # CVE-2026-137940 is in PIL.ImageMath / PIL._imagingmath; fail if BitcoinTX
    # ever imports or names either module.
    this_file = Path(__file__).resolve()
    hits = [
        path.relative_to(ROOT).as_posix()
        for folder in ("backend", "desktop", "mcp_server")
        for path in code_files_in(folder)
        if path.resolve() != this_file
        and re.search(r"imag(?:e|ing)math", path.read_text(errors="ignore"), re.I)
    ]
    assert hits == []


@pytest.mark.parametrize("doc", ["docs/MAINTENANCE.md", "docs/STARTOS-PACKAGE.md"])
def test_the_docs_say_the_package_is_audited(doc):
    text = " ".join((ROOT / doc).read_text().split())
    assert "#1069" in text
    assert "doesn't scan it" not in text


def test_maintenance_guide_documents_the_pillow_exception():
    guide = (ROOT / "docs/MAINTENANCE.md").read_text()
    scope = guide.split("### Audit scope", 1)[1].split("\n---", 1)[0]
    assert PILLOW_EXCEPTION in scope
    assert f"pillow=={PILLOW_PIN}" in scope
    assert "#1194" in scope
    assert "with no exceptions" not in " ".join(scope.split())
    assert "it has none today" not in " ".join(guide.split())
