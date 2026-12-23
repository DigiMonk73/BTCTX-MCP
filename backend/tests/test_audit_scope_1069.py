"""
The dependency audit reads every npm lock this repository holds (#1069) and
keeps any temporary vulnerability exception narrow and pinned (#1194, #1065):
`make audit-deps` and CI's audit jobs run `pip-audit` on the locks and dev
tools plus `npm audit --audit-level=high` in each folder with a
package-lock.json; docs/MAINTENANCE.md ("Audit scope") says what is audited.
"""

import ast
import re
import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
AUDIT = "cd {folder} && npm audit --audit-level=high"
# Temporary exceptions for unpatched pillow==13.0.0 (#1194) and deferred
# pypdf==7.1.1 (#1065); see docs/MAINTENANCE.md ("Audit scope").
PILLOW_EXCEPTION = "CVE-2026-137940"
PILLOW_PIN = "13.0.0"
PYPDF_PIN = "7.1.1"
PYPDF_EXCEPTIONS = (
    "GHSA-vxwm-8m4v-3m2w",
    "GHSA-8228-3pmm-p2wh",
    "GHSA-q8xc-gmv4-62h9",
    "GHSA-q6rc-4jr6-xr5p",
    "GHSA-qhwx-25gm-r8w7",
    "GHSA-cqgj-xrgp-fjxw",
    "GHSA-897p-rv66-3vvf",
    "GHSA-rvrg-hgq3-7xhv",
    "GHSA-rv89-cpj4-746j",
)
ALL_EXCEPTIONS = (PILLOW_EXCEPTION, *PYPDF_EXCEPTIONS)
IGNORE_FLAGS = " ".join(f"--ignore-vuln {vuln_id}" for vuln_id in ALL_EXCEPTIONS)
CODE_SUFFIXES = {".py", ".spec", ".sh", ".mako"}
PYPDF_IMPORTERS = [
    "backend/routers/reports.py",
    "backend/services/reports/draft_forms.py",
    "backend/services/reports/pdf_form_filler.py",
]
LOCK_AUDIT_COMMANDS = [
    (
        "ci.yml:audit",
        f"pip-audit --disable-pip {IGNORE_FLAGS}"
        " -r backend/requirements.txt -r desktop/requirements.txt"
        " -r .github/release-tools/requirements.txt",
    ),
    (
        "ci.yml:audit-macos",
        f"pip-audit --disable-pip {IGNORE_FLAGS}"
        " -r backend/requirements.txt -r desktop/requirements.txt",
    ),
    (
        "Makefile:audit-deps",
        f"$(PY) -m pip_audit --disable-pip {IGNORE_FLAGS}"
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


def tracked_code_files(*folders: str) -> list[Path]:
    """Tracked Python, spec, shell and template files under the named folders."""
    out = subprocess.run(
        ["git", "ls-files", "-z", "--", *folders],
        cwd=ROOT,
        capture_output=True,
        check=True,
    ).stdout
    files: list[Path] = []
    for raw in out.split(b"\0"):
        if not raw:
            continue
        path = ROOT / raw.decode()
        if path.is_file() and path.suffix.lower() in CODE_SUFFIXES:
            files.append(path)
    return sorted(files)


def imports_pypdf(path: Path) -> bool:
    """Whether a Python file imports pypdf statically or via import_module/__import__."""
    tree = ast.parse(path.read_text(), filename=str(path))
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            if any(a.name == "pypdf" or a.name.startswith("pypdf.") for a in node.names):
                return True
        elif isinstance(node, ast.ImportFrom):
            if node.module and (node.module == "pypdf" or node.module.startswith("pypdf.")):
                return True
        elif isinstance(node, ast.Call) and node.args:
            func = node.func
            name = func.id if isinstance(func, ast.Name) else (
                func.attr if isinstance(func, ast.Attribute) else ""
            )
            arg = node.args[0]
            if name in {"import_module", "__import__"} and isinstance(arg, ast.Constant):
                if isinstance(arg.value, str) and (
                    arg.value == "pypdf" or arg.value.startswith("pypdf.")
                ):
                    return True
    return False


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


def test_only_the_three_lock_audits_carry_the_temporary_exceptions():
    # Only the three commands reading backend/requirements.txt carry the exact
    # pinned Pillow (#1194) and pypdf (#1065) exceptions; dev-tools and npm
    # audits carry none.
    assert sorted(audit_commands()) == sorted(LOCK_AUDIT_COMMANDS + OTHER_AUDIT_COMMANDS)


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
    expected = list(ALL_EXCEPTIONS)
    assert found == [
        ("Makefile", expected),
        (".github/workflows/ci.yml", expected + expected),
    ]


@pytest.mark.parametrize(("package", "pin"), [("pillow", PILLOW_PIN), ("pypdf", PYPDF_PIN)])
def test_temporary_exceptions_fail_once_pinned_packages_move(package, pin):
    # Updating pillow past 13.0.0 (#1194) or pypdf past 7.1.1 (#1065) — or
    # adding either to desktop/ or release-tools — must break this test so the
    # temporary exceptions are removed or re-checked in the same pull request.
    backend_lock = (ROOT / "backend/requirements.txt").read_text()
    lines = re.findall(rf"(?im)^{package}\b.*", backend_lock)
    assert len(lines) == 1
    assert re.findall(rf"(?im)^{package}==([^\s\\;]+)", backend_lock) == [pin]
    for other_lock in ("desktop/requirements.txt", ".github/release-tools/requirements.txt"):
        assert re.findall(rf"(?im)^{package}\b.*", (ROOT / other_lock).read_text()) == []


def test_no_app_code_uses_imagemath():
    # CVE-2026-137940 is in PIL.ImageMath / PIL._imagingmath; fail if BitcoinTX
    # ever imports or names either module.
    this_file = Path(__file__).resolve()
    hits = [
        path.relative_to(ROOT).as_posix()
        for path in tracked_code_files("backend", "desktop", "mcp_server")
        if path.resolve() != this_file
        and re.search(r"imag(?:e|ing)math", path.read_text(errors="ignore"), re.I)
    ]
    assert hits == []


def test_pypdf_is_imported_only_by_the_three_report_modules():
    # The temporary pypdf==7.1.1 exception (#1065) relies on pypdf reading only
    # bundled IRS templates, admin-installed drafts, and the app's own output:
    # fail if any new non-test module starts importing pypdf.
    importers = [
        path.relative_to(ROOT).as_posix()
        for path in tracked_code_files("backend", "desktop", "mcp_server")
        if path.suffix.lower() == ".py"
        and not path.relative_to(ROOT).as_posix().startswith("backend/tests/")
        and imports_pypdf(path)
    ]
    assert importers == PYPDF_IMPORTERS


@pytest.mark.parametrize("doc", ["docs/MAINTENANCE.md", "docs/STARTOS-PACKAGE.md"])
def test_the_docs_say_the_package_is_audited(doc):
    text = " ".join((ROOT / doc).read_text().split())
    assert "#1069" in text
    assert "doesn't scan it" not in text


def test_maintenance_guide_documents_the_temporary_exceptions():
    guide = (ROOT / "docs/MAINTENANCE.md").read_text()
    scope = guide.split("### Audit scope", 1)[1].split("\n---", 1)[0]
    for vuln_id in ALL_EXCEPTIONS:
        assert vuln_id in scope
    assert f"pillow=={PILLOW_PIN}" in scope
    assert f"pypdf=={PYPDF_PIN}" in scope
    assert "#1194" in scope
    assert "#1065" in scope
    assert "with no exceptions" not in " ".join(scope.split())
    assert "it has none today" not in " ".join(guide.split())
