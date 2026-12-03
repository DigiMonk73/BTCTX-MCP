"""
What we name to build with is pinned exactly (docs/MAINTENANCE.md, "Pinning"):
GitHub Actions by commit, Docker base images by digest, Python requirements
with ==. What ships (the Docker image, the Mac app, the connector's release
build) installs from locks that hold every indirect package too, with hashes.
The AI connector, installed next to other software, takes ranges instead,
each capped below the next major version. Dependabot proposes the updates, so
each line must also stay in a form Dependabot reads. startos/ keeps Start9's
template files as they are and is not checked here.
"""

import importlib.util
import os
import re
import subprocess
import sys
import tomllib
from pathlib import Path

import pytest
from packaging.requirements import Requirement
from packaging.utils import canonicalize_name
from packaging.version import Version

ROOT = Path(__file__).resolve().parents[2]
WORKFLOWS = sorted((ROOT / ".github/workflows").glob("*.y*ml"))
# Each requirements.in and the lock compiled from it (`make lock`).
LOCKED = ["backend", "desktop", ".github/release-tools"]
REQUIREMENTS = [ROOT / d / "requirements.in" for d in LOCKED] + [ROOT / "requirements-dev.txt"]
# The command `make lock` runs, as the lock's header records it: Dependabot
# re-runs it from there, so every platform (--universal) and Python >= 3.11
# stays covered when it updates a lock.
LOCK_COMMAND = (
    "uv pip compile --universal --python-version 3.11 --generate-hashes "
    "requirements.in --output-file requirements.txt"
)
INSTALLERS = [ROOT / "Dockerfile", ROOT / "desktop/build-mac.sh", *WORKFLOWS]
# What may be installed without hashes: the dev tools (pinned, not shipped)
# and the connector under test.
UNHASHED = {"-r", "requirements-dev.txt", "./mcp_server"}

_spec = importlib.util.spec_from_file_location("base_image_releases", ROOT / "scripts" / "base_image_releases.py")
base_image_releases = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(base_image_releases)

USES = re.compile(r"^\s*-?\s*uses:\s*[\"']?([^\s\"'#]+)")
# Dependabot's docker parser only reads a FROM at the start of the line.
FROM = re.compile(r"^FROM\s+(--platform=\S+\s+)?[^\s@:]+:[^\s@]+@sha256:[0-9a-f]{64}(\s|$)")
# A base image's tag names one upstream release, 3.13.18-slim, never a series
# (3.13-slim), which moves to the next release by itself (#1008)
EXACT_RELEASE = re.compile(r"^FROM\s+(?:--platform=\S+\s+)?[^\s@:]+:\d+\.\d+\.\d+(?:-[a-z0-9.-]+)?@")
REQUIREMENT = re.compile(r"^[A-Za-z0-9_.-]+(\[[^\]]+\])?==[^\s#*;,]+(\s*;[^#]*)?(\s+#.*)?$")


@pytest.mark.parametrize("path", WORKFLOWS, ids=lambda p: p.name)
def test_actions_are_pinned_to_a_commit(path):
    loose = []
    for n, line in enumerate(path.read_text().splitlines(), 1):
        used = USES.match(line)
        if not used or used.group(1).startswith("./"):
            continue
        ref = used.group(1)
        pinned = re.fullmatch(r"[^@]+@[0-9a-f]{40}", ref) and re.search(r"#\s*v?\d", line)
        if ref.startswith("docker://"):
            pinned = "@sha256:" in ref
        if not pinned:
            loose.append(f"{path.name}:{n}: {line.strip()}")
    assert loose == [], "pin each action to a full commit with its release as a comment: owner/action@<sha> # v1.2.3"


def dockerfile_froms() -> list[str]:
    """Every FROM line of the Dockerfile, however it is indented or cased."""
    return [line for line in (ROOT / "Dockerfile").read_text().splitlines() if re.match(r"\s*FROM\s", line, re.I)]


def test_docker_base_images_are_pinned_by_digest():
    froms = dockerfile_froms()
    loose = [line for line in froms if not FROM.match(line)]
    assert froms and loose == [], (
        "each FROM starts the line (Dependabot skips an indented one) and pins "
        f"tag and digest, python:3.13.18-slim@sha256:…: {loose}"
    )


def test_docker_base_images_name_an_exact_release():
    """#1008, Start9's packaging guide (every FROM in a Dockerfile): the tag
    beside each digest names an exact release (python:3.13.18-slim), never a
    series. That it is the release the digest holds can't be told from the
    text, since Docker reads the digest alone: scripts/base_image_releases.py
    asks the images, in CI's Docker job."""
    froms = dockerfile_froms()
    series = [line for line in froms if not EXACT_RELEASE.match(line)]
    assert froms and series == [], f"name the release, python:3.13.18-slim@sha256:…, not its series: {series}"


@pytest.mark.parametrize("line, exact", [
    ("FROM python:3.13.18-slim@sha256:" + "0" * 64 + " AS backend", True),
    ("FROM --platform=$BUILDPLATFORM node:24.22.3-slim@sha256:" + "0" * 64 + " AS frontend-builder", True),
    ("FROM python:3.13-slim@sha256:" + "0" * 64 + " AS backend", False),
    ("FROM node:24-slim@sha256:" + "0" * 64, False),
    ("FROM python:slim@sha256:" + "0" * 64, False),
    ("FROM python:3.13.18-slim", False),  # no digest: the digest test's, and no "@" here either
])
def test_what_counts_as_an_exact_release(line, exact):
    assert bool(EXACT_RELEASE.match(line)) is exact


def test_the_release_check_reads_every_base_image():
    """scripts/base_image_releases.py compares each FROM's tag with what its
    image says: it must find every FROM here, with the release its tag names,
    or CI's check passes on what it never read."""
    images = base_image_releases.base_images((ROOT / "Dockerfile").read_text())
    assert len(images) == len(dockerfile_froms()) == 2
    assert {image.name for image in images} == set(base_image_releases.VERSION_COMMAND)
    assert all(image.release and image.tag.startswith(image.release) for image in images)


def test_a_tag_that_names_another_release_is_reported():
    """Docker builds python:3.13.99-slim@<3.13.18's digest> without a word:
    the check says so, and says nothing when each tag is its image's release."""
    digest = "sha256:" + "ab" * 32
    text = (f"FROM --platform=$BUILDPLATFORM node:24.22.3-slim@{digest} AS a\n"
            f"FROM python:3.13.99-slim@{digest} AS b\nFROM python:3.13-slim@{digest} AS c\n")
    images = base_image_releases.base_images(text)
    held = {"node": "24.22.3", "python": "3.13.18"}
    found = base_image_releases.differences(images, lambda image: held[image.name])
    assert len(found) == 2
    assert "python:3.13.99-slim names 3.13.99" in found[0] and "holds 3.13.18" in found[0]
    assert "python:3.13-slim names no exact release" in found[1]
    assert base_image_releases.differences(images[:1], lambda image: held[image.name]) == []


# A stand-in for `docker run … --version`: what each base image prints, or Docker's failure
STAND_IN_DOCKER = """#!/bin/sh
case "$*" in
  "run --rm --entrypoint python python@sha256:"*" --version") echo "Python $SAYS_PYTHON" ;;
  "run --rm --entrypoint node node@sha256:"*" --version") echo "v$SAYS_NODE" ;;
  *) echo "toomanyrequests: $*" >&2; exit 125 ;;
esac
"""


@pytest.mark.parametrize("says_python, says_node, status, printed", [
    (None, None, 0, "✓ node {node}, python {python}: each tag names its digest's release"),
    ("3.13.0", None, 1, "✗ python:{python}-slim names {python}, but"),
    (None, "", 1, "no release in what it said"),
])
def test_the_release_check_asks_each_image_and_fails_on_a_difference(tmp_path, says_python, says_node, status, printed):
    """The script as CI runs it, with a stand-in for docker: it asks each
    pinned image by its digest, passes when both say their tag's release,
    and exits 1 when one says another or nothing."""
    images = {image.name: image.release for image in base_image_releases.base_images((ROOT / "Dockerfile").read_text())}
    docker = tmp_path / "docker"
    docker.write_text(STAND_IN_DOCKER)
    docker.chmod(0o755)
    env = os.environ | {
        "PATH": f"{tmp_path}{os.pathsep}{os.environ['PATH']}",
        "SAYS_PYTHON": images["python"] if says_python is None else says_python,
        "SAYS_NODE": images["node"] if says_node is None else says_node,
    }
    ran = subprocess.run([sys.executable, str(ROOT / "scripts" / "base_image_releases.py")],
                         env=env, capture_output=True, text=True)
    assert ran.returncode == status, ran.stdout + ran.stderr
    assert printed.format(**images) in ran.stdout + ran.stderr


def test_the_release_check_fails_when_docker_does_and_shows_dockers_own_words(tmp_path):
    """A pull refused or no daemon: exit 1, never a pass, and Docker's
    message reaches the log, where CI's reader finds why."""
    docker = tmp_path / "docker"
    docker.write_text("#!/bin/sh\necho 'toomanyrequests: slow down' >&2\nexit 125\n")
    docker.chmod(0o755)
    env = os.environ | {"PATH": f"{tmp_path}{os.pathsep}{os.environ['PATH']}"}
    ran = subprocess.run([sys.executable, str(ROOT / "scripts" / "base_image_releases.py")],
                         env=env, capture_output=True, text=True)
    assert ran.returncode == 1
    assert "toomanyrequests: slow down" in ran.stderr and "docker run failed (125)" in ran.stderr


def test_dependabot_keeps_the_base_images_within_their_series():
    """Python 3.13 and Node 24 change only on purpose (MAINTENANCE.md): of the
    Dockerfile's images Dependabot may propose a newer release of the same
    series, never the next one. And the frontend is built with the Node CI
    runs (the Python image has the same check below)."""
    entries = (ROOT / ".github/dependabot.yml").read_text()
    docker = re.search(r"- package-ecosystem: docker\n(?:(?!  - package-ecosystem).*\n)*", entries).group(0)
    assert docker.count("package-ecosystem") == 1
    rules = dict(re.findall(r'- dependency-name: (\w+)\n\s+update-types: \[(.*?)\]', docker))
    assert rules == {
        "python": '"version-update:semver-major", "version-update:semver-minor"',
        "node": '"version-update:semver-major"',
    }
    node = re.search(r"node:(\d+)\.\d+\.\d+-slim@", (ROOT / "Dockerfile").read_text()).group(1)
    named = {v for w in WORKFLOWS for v in re.findall(r"node-version:\s*[\"']?(\d+)", w.read_text())}
    assert named == {node}


def python_skips(dependabot: str) -> dict[str, list[str]]:
    """Each package a `uv` or `pip` entry of dependabot.yml ignores, with its rule's settings, comments left out."""
    skips: dict[str, list[str]] = {}
    for entry in dependabot.split("\n  - package-ecosystem: ")[1:]:
        if entry.split("\n", 1)[0] not in ("uv", "pip") or "\n    ignore:\n" not in entry:
            continue
        # The ignore block ends at the entry's next setting; a rule needs no comment above it to count
        block = re.split(r"\n    (?=\S)", entry.split("\n    ignore:", 1)[1])[0]
        for rule in re.split(r"\n      - dependency-name: ", block)[1:]:
            name, _, rest = rule.partition("\n")
            settings = [line.strip() for line in rest.splitlines() if line.strip() and not line.strip().startswith("#")]
            skips.setdefault(name.strip(), []).extend(settings or ["(the whole package)"])
    return skips


def test_a_skip_is_read_with_or_without_a_comment_above_it():
    """The reader itself: a first rule with no comment, a bare package name, and a setting after the block."""
    example = (
        "version: 2\nupdates:\n"
        "  - package-ecosystem: pip\n    directory: /a\n    ignore:\n"
        "      - dependency-name: one\n"
        "      # why\n      - dependency-name: two\n        versions: [\"1.2.3\"]\n"
        "      - dependency-name: three\n        update-types: [\"version-update:semver-minor\"]\n"
        "    allow:\n      - dependency-name: four\n"
        "  - package-ecosystem: npm\n    directory: /b\n    ignore:\n      - dependency-name: five\n"
    )
    assert python_skips(example) == {
        "one": ["(the whole package)"],
        "two": ['versions: ["1.2.3"]'],
        "three": ['update-types: ["version-update:semver-minor"]'],
    }


def test_a_skipped_python_release_is_named_and_has_its_row():
    """A skip (MAINTENANCE.md, "When an update breaks something") names the
    versions that break: one exact release, or everything from a version up.
    Never the package as a whole, an update type or a release line ("7.2.*"),
    each of which holds back releases that may be fine: the next release must
    still come (#1065). A shortened version ("7.2") is refused too: it can be
    read either way. Each has its row in "Deferred upgrades", which says when
    to take it, the pin is not on a skipped release, and the guide says from
    when a rule holds."""
    guide = (ROOT / "docs/MAINTENANCE.md").read_text()
    deferred = guide.split("\n### Deferred upgrades\n", 1)[1].split("\n## ", 1)[0]
    pins = {m[1].lower(): Version(m[2]) for m in re.finditer(r"^([A-Za-z0-9_.-]+)(?:\[[^\]]*\])?==([^\s;]+)", (ROOT / "backend/requirements.in").read_text(), re.M)}
    skips = python_skips((ROOT / ".github/dependabot.yml").read_text())
    for name, settings in skips.items():
        assert len(settings) == 1 and settings[0].startswith("versions: ["), f"{name}: a skip names its versions, and only them, once"
        versions = re.findall(r'"([^"]+)"', settings[0])
        assert versions, name
        for version in versions:
            assert re.fullmatch(r"\d+\.\d+\.\d+|>=\d+(\.\d+){1,2}", version), f"{name}: {version} is neither one exact release nor a version and up"
            if name in pins:
                skipped = pins[name] >= Version(version[2:]) if version.startswith(">=") else pins[name] == Version(version)
                assert not skipped, f"{name} is pinned to {pins[name]}, which {version} skips"
        assert f"\n| `{name}` |" in deferred, f"{name} is skipped in dependabot.yml: give it a row in Deferred upgrades"
    assert set(skips) == {"sqlalchemy", "pypdf"}  # a new skip: its issue and its row, then here
    assert "**The rule holds only once `main` has it**" in guide


def test_the_image_runs_the_python_ci_names():
    """The image's Python is the newest the test matrix runs, and every
    workflow job that sets up one Python sets up that one (#425): the smoke,
    click-through and audit jobs stand in for the image, so a Python moved in
    one place and not the others fails here. One job alone runs another on
    purpose: the AI connector's tests on the oldest Python it accepts (#985),
    which is its requires-python's."""
    image = re.search(r"^FROM python:(\d+\.\d+)\.\d+-slim@", (ROOT / "Dockerfile").read_text(), re.M).group(1)
    ci = (ROOT / ".github/workflows/ci.yml").read_text()
    matrix = re.findall(r'"([\d.]+)"', re.search(r"^\s+python: \[(.*?)\]", ci, re.M).group(1))
    assert image == max(matrix, key=lambda v: tuple(map(int, v.split("."))))
    connector = re.search(r"^  connector:\n(?:(?!^  \S).*\n)*", ci, re.M).group(0)
    oldest = re.search(r'requires-python = ">=(\d+\.\d+)"', (ROOT / "mcp_server/pyproject.toml").read_text()).group(1)
    assert re.findall(r'python-version: "([\d.]+)"', connector) == [oldest]
    named = {(w.name, v) for w in WORKFLOWS
             for v in re.findall(r"python-version:\s*[\"']?(\d+\.\d+)", w.read_text().replace(connector, ""))}
    assert named and {v for _, v in named} == {image}, sorted(named)


@pytest.mark.parametrize("path", REQUIREMENTS, ids=lambda p: str(p.relative_to(ROOT)))
def test_requirements_are_exact(path):
    loose = [
        line for line in path.read_text().splitlines()
        if line.strip() and not line.lstrip().startswith(("#", "-c "))
        and not REQUIREMENT.match(line)
    ]
    assert loose == [], f"pin with ==: {loose}"


def locked_entries(directory: str) -> list[tuple[str, str, str]]:
    """(name, version, the entry's text) for each package in a lock."""
    text = (ROOT / directory / "requirements.txt").read_text()
    entries = re.split(r"\n(?=[A-Za-z0-9])", text.split("\n", 2)[2])
    return [(*re.match(r"([^=\s]+)==([^\s;]+)", e).groups(), e) for e in entries]


def locked_versions(directory: str) -> dict[str, set[str]]:
    versions: dict[str, set[str]] = {}
    for name, version, _ in locked_entries(directory):
        versions.setdefault(canonicalize_name(name), set()).add(version)
    return versions


@pytest.mark.parametrize("directory", LOCKED)
def test_locks_hold_hashes_for_every_platform(directory):
    header = (ROOT / directory / "requirements.txt").read_text().splitlines()[1]
    assert header == f"#    {LOCK_COMMAND}", f"recompile {directory}/requirements.txt with `make lock`"
    unhashed = [name for name, _, entry in locked_entries(directory) if "--hash=sha256:" not in entry]
    assert unhashed == [], f"every package in the lock needs its hashes: {unhashed}"


@pytest.mark.parametrize("directory", LOCKED)
def test_locks_match_their_pins(directory):
    locked = locked_versions(directory)
    stale = []
    for line in (ROOT / directory / "requirements.in").read_text().splitlines():
        line = line.split("#")[0].strip()
        if not line or line.startswith("-c "):
            continue
        req = Requirement(line)
        if {spec.version for spec in req.specifier} != locked.get(canonicalize_name(req.name), set()):
            stale.append(str(req))
    assert stale == [], f"{directory}/requirements.txt is older than its pins: run `make lock` ({stale})"


def test_mac_lock_agrees_with_the_backend_lock():
    """The Mac build installs both locks together, so a package in both is one version."""
    backend, desktop = locked_versions("backend"), locked_versions("desktop")
    differ = {name: (backend[name], desktop[name]) for name in backend.keys() & desktop.keys()
              if backend[name] != desktop[name]}
    assert differ == {}, f"run `make lock`: desktop/ is held to backend/'s versions ({differ})"


@pytest.mark.parametrize("path", INSTALLERS, ids=lambda p: p.name)
def test_installs_check_hashes(path):
    unchecked = [
        line.strip() for line in path.read_text().splitlines()
        if re.search(r"\bpip install\b", line) and "--require-hashes" not in line
        and not set(line.split("pip install", 1)[1].split("#")[0].split()) <= UNHASHED
    ]
    assert unchecked == [], f"install from a lock with --require-hashes: {unchecked}"


def test_docker_image_installs_the_lock_without_building():
    install = next(line for line in (ROOT / "Dockerfile").read_text().splitlines() if "pip install" in line)
    assert "--require-hashes" in install and "--only-binary :all:" in install
    assert install.endswith("-r requirements.txt")


def test_connector_release_builds_inside_its_setuptools_range():
    tomllib = pytest.importorskip("tomllib")
    build_system = tomllib.loads((ROOT / "mcp_server/pyproject.toml").read_text())["build-system"]
    (setuptools,) = map(Requirement, build_system["requires"])
    assert any(spec.operator == "<" for spec in setuptools.specifier), "cap setuptools below its next major"
    (locked,) = locked_versions(".github/release-tools")["setuptools"]
    assert locked in setuptools.specifier, (
        f"release.yml builds with setuptools {locked}, outside mcp_server/pyproject.toml's {setuptools.specifier}"
    )


def test_connector_ranges_are_capped():
    project = tomllib.loads((ROOT / "mcp_server/pyproject.toml").read_text())["project"]
    # tzdata is timezone data numbered by year (2026.4): it is meant to float.
    uncapped = [
        dep for dep in map(Requirement, project["dependencies"])
        if dep.name != "tzdata"
        and not any(spec.operator in ("<", "<=", "==", "~=") for spec in dep.specifier)
    ]
    assert uncapped == [], f"cap each connector dependency below its next major version: {uncapped}"


def test_connector_zone_rules_are_at_least_the_apps():
    """The connector reads the tax timezone by the tzdata package's rules
    alone, as the app does (#908): a floor below the app's pin would let an
    older package already installed beside it read a zone whose rules
    changed since by the old ones. It still floats upward, uncapped."""
    project = tomllib.loads((ROOT / "mcp_server/pyproject.toml").read_text())["project"]
    (tzdata,) = [dep for dep in map(Requirement, project["dependencies"]) if dep.name == "tzdata"]
    (pinned,) = locked_versions("backend")["tzdata"]
    floors = [Version(spec.version) for spec in tzdata.specifier if spec.operator == ">="]
    assert floors and max(floors) >= Version(pinned), (
        f"raise mcp_server/pyproject.toml's tzdata to >={pinned}, the app's pin (backend/requirements.in)"
    )
    assert not any(spec.operator in ("<", "<=", "==", "~=") for spec in tzdata.specifier), "leave tzdata uncapped"
