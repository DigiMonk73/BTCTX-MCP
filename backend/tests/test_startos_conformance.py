"""
The StartOS package keeps Start9's packaging rules (owner's rule, 2026-09-29):
Start9 forks startos/ (through the DigiMonk73/BTCTX-StartOS mirror) into its
community registry and reviews it against its packaging guide,
https://docs.start9.com/packaging (project-structure.md, writing-readmes.md,
writing-instructions.md, versions.md, maintaining-a-package.md). These are the
rules a script can check; what the README and instructions say is still read
against the guide by hand.
"""

import json
import re
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
PKG = ROOT / "startos"

# project-structure.md: the root layout every package has.
LAYOUT = [
    ".github/workflows/build.yml",
    ".github/workflows/pr-retarget.yml",
    ".github/workflows/tagAndRelease.yml",
    ".github/workflows/release.yml",
    ".github/workflows/syncNext.yml",
    ".dockerignore",
    ".gitignore",
    ".prettierrc",
    "AGENTS.md",
    "CLAUDE.md",
    "instructions.md",
    "LICENSE",
    "Makefile",
    "package.json",
    "package-lock.json",
    "README.md",
    "SECURITY.md",
    "tsconfig.json",
    "UPDATING.md",
]

# writing-readmes.md: "Use the headings below verbatim, in this order."
README_HEADINGS = [
    "Table of Contents",
    "Image and Container Runtime",
    "Volume and Data Layout",
    "File Models",
    "Dependencies",
    "Network Access and Interfaces",
    "Installation and First-Run Flow",
    "Actions",
    "Tasks",
    "Health Checks",
    "Backups and Restore",
    "Limitations and Differences",
    "Quick Reference for AI Consumers",
]

# Three dot-separated numbers that aren't part of an IP address (10.0.3.1).
VERSION = re.compile(r"(?<![\d.])v?\d+\.\d+\.\d+(?![.\d])")

# writing-instructions.md: "Exactly `- [Title](URL)`, optionally followed by
# ` — a few words` ... and nothing else on the line."
DOC_BULLET = re.compile(r"- \[[^\]]+\]\((https?://[^)\s]+)\)(?: [—–-] \S.*)?")


def read(name):
    return (PKG / name).read_text()


def h2(text):
    return re.findall(r"^## (.+?)\s*$", text, re.M)


@pytest.mark.parametrize("name", LAYOUT)
def test_the_standard_file_is_there(name):
    assert (PKG / name).is_file(), f"startos/{name} is part of Start9's package layout"


def test_prettierrc_names_the_sdk_config():
    # project-structure.md: "one line naming the SDK's shared Prettier config"
    assert read(".prettierrc").strip() == '"@start9labs/start-sdk/prettier.config.json"'


def test_assets_is_there_and_not_empty():
    assets = PKG / "assets"
    assert assets.is_dir() and any(p.is_file() for p in assets.iterdir()), (
        "startos/assets/ must exist with at least one file, or the build fails"
    )


def test_claude_md_only_imports_agents_md():
    assert read("CLAUDE.md").strip() == "@AGENTS.md"


def the_icon():
    # start-cli packs the one file named icon.* at the root (more than one is
    # an error); project-structure.md: .svg, .png, .jpg or .webp, at most 40 KiB.
    icons = [p for p in PKG.iterdir() if p.is_file() and p.stem.lower() == "icon"]
    assert len(icons) == 1, f"one icon file at startos/, found {[p.name for p in icons]}"
    return icons[0]


def test_one_icon_of_an_accepted_type_at_most_40_kib():
    icon = the_icon()
    assert icon.suffix.lower() in {".svg", ".png", ".jpg", ".webp"}, icon.name
    assert icon.stat().st_size <= 40 * 1024, f"{icon.name}: {icon.stat().st_size} bytes"


def test_readme_opens_with_the_logo_title_and_scoping_note():
    text = read("README.md")
    assert text.startswith(f'<p align="center">\n  <img src="{the_icon().name}"')
    assert "\n# BitcoinTX on StartOS\n" in text
    assert "> Everything not listed in this document should behave the same as upstream" in text


def test_readme_has_the_fixed_headings_in_order():
    assert h2(read("README.md")) == README_HEADINGS


def test_every_readme_section_opens_with_prose():
    # "One or two sentences between the heading and the first table or
    # subsection." The table of contents is only its links.
    sections = re.split(r"^## .+$", read("README.md"), flags=re.M)[1:]
    for heading, body in zip(README_HEADINGS, sections):
        if heading == "Table of Contents":
            continue
        first = next(line for line in body.splitlines() if line.strip())
        assert not first.startswith(("|", "#", "```", "- ", "* ")), f"'## {heading}' opens with: {first}"


@pytest.mark.parametrize("name", ["README.md", "instructions.md"])
def test_no_version_numbers(name):
    assert VERSION.findall(read(name)) == [], f"Start9: no version numbers in {name}"


def test_instructions_documentation_links_parse():
    text = read("instructions.md")
    assert "\n## Documentation\n" in text
    section = text.split("\n## Documentation\n", 1)[1].split("\n## ", 1)[0]
    bullets = [line for line in section.splitlines() if line.startswith(("- ", "* "))]
    assert bullets, "without a bullet that parses, Start9 indexes no docs for the package"
    for line in bullets:
        m = DOC_BULLET.fullmatch(line)
        assert m, f"doesn't parse as '- [Title](URL) — a few words': {line}"
        url = m.group(1)
        # A /blob/ link is fetched as one page only when it ends in the
        # file's extension; with an #anchor it would be crawled as a site.
        assert "#" not in url, url
        assert not re.search(r"/blob/[0-9a-f]{40}/", url), f"commit-pinned: {url}"


def test_instructions_describe_the_service_as_it_is():
    # writing-instructions.md: "After updating from an older release…",
    # "now uses…", "no longer…" is releaseNotes; versions.md: release notes are
    # "the only home for what an update asks of the user".
    update_words = re.compile(
        r"\bafter (?:updating|(?:an?|the|this|each|every) (?:\w+ )?update)\b|\bnow uses\b|\bno longer\b",
        re.I,
    )
    assert update_words.findall(read("instructions.md")) == []


def test_instructions_say_what_to_do_behind_a_tunnel():
    # writing-instructions.md, "Connections the service starts itself": the
    # public price sites would learn the server's address, so someone using a
    # tunnel for privacy is told to send outbound traffic there too, and
    # someone using it for another reason that nothing changes. It says what to
    # do, not where: the setting's place moves between StartOS releases.
    text = read("instructions.md")
    assert "send its outbound traffic through that tunnel too" in text
    assert "If you use a tunnel for another reason" in text
    assert "Set Outbound Gateway" not in text


def store_descriptions(name: str) -> dict[str, str]:
    """One of manifest/i18n.ts's descriptions, by locale: each a single- or
    double-quoted string (Prettier double-quotes a text holding an apostrophe)."""
    block = re.search(rf"export const {name} = \{{(.*?)\n\}}", read("startos/manifest/i18n.ts"), re.S).group(1)
    found = re.findall(r"""(\w\w_\w\w):\s*(?:'((?:[^'\\]|\\.)*)'|"((?:[^"\\]|\\.)*)")""", block)
    return {locale: re.sub(r"\\(.)", r"\1", single or double) for locale, single, double in found}


def start9_length(text: str) -> int:
    """A description's length as start-cli counts it: UTF-8 bytes (Rust's
    str::len in start-core's s9pk/v2/manifest.rs, Description::validate), so
    "ł", "é" and "’" count two or three (#792)."""
    return len(text.encode("utf-8"))


def test_store_descriptions_keep_start9s_limits():
    # manifest.md, "How long each one may be": short 120 and long 2,000 in
    # every locale (an overrun fails the build), counted as start-cli counts
    # them; the English short well inside the tile's two lines (about 80
    # characters), and not opening with the service's name, which the tile
    # shows just above it.
    locales = {"en_US", "es_ES", "de_DE", "pl_PL", "fr_FR"}
    short, long = store_descriptions("short"), store_descriptions("long")
    assert set(short) == set(long) == locales
    for locale in locales:
        assert start9_length(short[locale]) <= 120, (locale, start9_length(short[locale]))
        assert start9_length(long[locale]) <= 2000, (locale, start9_length(long[locale]))
        assert not short[locale].startswith("BitcoinTX"), locale
    assert len(short["en_US"]) <= 80, len(short["en_US"])


def test_start9s_limits_count_bytes_not_characters():
    # #792: 1,941 characters of Polish were 2,025 bytes, and start-cli
    # refused to pack the package.
    assert start9_length("a" * 2000) == 2000
    assert start9_length("ł" * 1000) == 2000
    assert start9_length("’") == 3


def test_license_is_upstreams_license_alone():
    # project-structure.md: "It carries upstream's license text alone"; with a
    # pre-built image, "copy the license text directly from the upstream
    # repository" (this repository's own LICENSE).
    assert read("LICENSE") == (ROOT / "LICENSE").read_text()


# A package version: X.Y.Z:N, or a 2.0 pre-release's X.Y.Z-alpha.N:0 or
# X.Y.Z-beta.N:0 (Start9's ExVer for an upstream alpha or beta, versions.md;
# on the 2.0 branch only, 2.0 plan 7.4, B10a: a pre-release never reaches the
# mirror)
PACKAGE_VERSION = re.compile(r"\d+\.\d+\.\d+:\d+|\d+\.\d+\.\d+-(alpha|beta)\.[1-9]\d*:0")


@pytest.mark.parametrize("version, ok", [
    ("1.2.10:0", True), ("1.2.4:1", True), ("2.0.0-beta.1:0", True), ("2.0.0-beta.12:0", True),
    ("2.0.0-alpha.1:0", True), ("2.0.0-alpha.1:1", False), ("2.0.0-alpha.0:0", False),
    ("2.0.0-beta.1:1", False), ("2.0.0-beta.0:0", False), ("2.0.0-rc.1:0", False), ("2.0.0", False),
])
def test_a_package_version_is_a_release_or_a_pre_release(version, ok):
    assert bool(PACKAGE_VERSION.fullmatch(version)) is ok


def test_start9s_release_workflow_reads_one_id_and_one_version():
    # Start9's Tag and Release greps these from the text (its extract-version
    # action), so versions.md: "Write version as a quoted string literal".
    manifest = read("startos/manifest/index.ts")
    current = read("startos/versions/current.ts")
    assert re.findall(r"id:\s*['\"]([^'\"]*)", manifest) == ["btctx"]
    versions = re.findall(r"version:\s*['\"]([^'\"]*)", current)
    assert len(versions) == 1 and PACKAGE_VERSION.fullmatch(versions[0]), versions


def test_one_exact_sdk_and_siblings_at_next():
    # maintaining-a-package.md: the SDK pinned to an exact version, one copy of
    # it in the lockfile (the overrides entry), sibling packages at #next (or
    # #next/<base> for a package with parallel lines).
    package = json.loads(read("package.json"))
    deps = package["dependencies"]
    assert re.fullmatch(r"\d+\.\d+\.\d+", deps.pop("@start9labs/start-sdk"))
    assert package["overrides"] == {"@start9labs/start-sdk": "$@start9labs/start-sdk"}
    assert all(re.search(r"#next(/[\w.-]+)?$", spec) for spec in deps.values()), deps
    lock = json.loads(read("package-lock.json"))["packages"]
    sdks = [path for path in lock if path.endswith("node_modules/@start9labs/start-sdk")]
    assert sdks == ["node_modules/@start9labs/start-sdk"]


# The pinned SDK and the oldest StartOS a package it builds installs on, from
# its release notes: SDK 5.0.1 requires StartOS 0.4.3 or later (4.1.0 needed
# 0.4.2, #965; 4.0.0 needed 0.4.1, #913). An SDK bump moves both, after reading
# its notes (docs/STARTOS-PACKAGE.md, "Bumping the SDK", step 1), and the docs
# that tell users follow.
SDK, MIN_STARTOS = "5.0.1", "0.4.3"
# Where the docs name them: the README's StartOS section tells users, the other
# two tell us. A version is digits and dots, never ending in one.
SDK_DOCS = {
    "README.md": re.compile(r"needs StartOS (\d[\d.]*\d) or later"),
    "docs/STARTOS_COMPATIBILITY.md": re.compile(
        r"start-sdk (\d[\d.]*\d), StartOS (\d[\d.]*\d) or later"
    ),
    "docs/ARCHITECTURE.md": re.compile(r"start-sdk (\d[\d.]*\d) \(StartOS (\d[\d.]*\d) or later\)"),
}


def test_the_package_pins_the_sdk_named_here():
    assert json.loads(read("package.json"))["dependencies"]["@start9labs/start-sdk"] == SDK


def test_min_startos_is_the_sdks_own():
    """MIN_STARTOS is typed in above, so a later SDK that raises its minimum,
    with only SDK moved, would leave the docs stale. The SDK states its own
    minimum (its OSVersion, the manifest's osVersion): where startos/ has it
    installed, as the pre-push hook's package checks need, it's read from
    there. CI's Python jobs have no node_modules and skip this."""
    sdk = PKG / "node_modules" / "@start9labs" / "start-sdk"
    if not (sdk / "package.json").is_file():
        pytest.skip("startos/node_modules isn't installed (npm ci in startos/)")
    if json.loads((sdk / "package.json").read_text())["version"] != SDK:
        pytest.skip("startos/node_modules holds another SDK than the pinned one (npm ci in startos/)")
    declared = re.findall(r'OSVersion: "([^"]+)"', (sdk / "lib" / "StartSdk.d.ts").read_text())
    assert declared == [MIN_STARTOS], f"start-sdk {SDK} needs StartOS {declared}"


@pytest.mark.parametrize("name", SDK_DOCS)
def test_the_docs_name_the_pinned_sdk_and_its_oldest_startos(name):
    found = SDK_DOCS[name].findall((ROOT / name).read_text())
    assert found, f"{name} no longer names the SDK's oldest StartOS where this test looks"
    want = MIN_STARTOS if SDK_DOCS[name].groups == 1 else (SDK, MIN_STARTOS)
    assert set(found) == {want}, f"{name}: {found}"


def test_no_work_record_files():
    # The package template: "no TODO.md, no NOTES.md, no PLAN.md"; pending
    # work is a GitHub issue (labelled start9 in BTCTX-MCP).
    stray = [n for n in ("TODO.md", "NOTES.md", "PLAN.md") if (PKG / n).exists()]
    assert stray == [], f"Start9's template keeps no work records in the package: {stray}"


# Raising a task's replay key again doesn't duplicate an open task (tasks.md,
# "Idempotency and replayId"), but once the user has dismissed it the next
# raise brings it back (StartOS 0.4.0.2, #365). A container rebuild (every
# server restart) runs init, so a task raised after an update asks once: its
# handler skips a rebuild and records that it asked, after raising it.
@pytest.mark.parametrize(
    "name, key",
    [("priceSourceTask.ts", "priceSourceAsked"), ("recalculateTask.ts", "recalculateAsked")],
)
def test_a_task_raised_after_an_update_asks_once(name, key):
    code = read(f"startos/init/{name}")
    assert "if (kind === null) return" in code
    raised = code.rindex("createOwnTask")
    before, after = code[:raised], code[raised:]
    assert f"asked: s.{key}" in before  # reads whether it asked
    assert re.search(r"if \([^)]*\bstore\??\.asked\b", before)  # and skips if it did
    assert f"{key}: true" in after  # records it after raising


def test_updating_md_has_start9s_two_sections():
    headings = h2(read("UPDATING.md"))
    wanted = ["Determining the upstream version", "Applying the bump"]
    assert [h for h in headings if h in wanted] == wanted


def test_updating_md_leaves_the_version_rules_to_start9s_guide():
    # Start9's maintaining-a-package.md, "Chasing upstream" (2026-10-30,
    # #883): how a package version is bumped, migrated and given release
    # notes belongs to its Versions page, never copied into UPDATING.md.
    text = read("UPDATING.md")
    assert "https://docs.start9.com/packaging/versions.html" in text
    assert "`other`" not in text  # the spin-off of a version file
    assert "only home" not in text  # what an update asks of the user
    assert "registry package get" not in text  # which version it serves
    assert "cover everything since" not in text  # what the notes cover


def test_the_format_check_runs_before_the_sdks_make():
    """From start-sdk 3.1.0 the SDK's make formats startos/ instead of
    rejecting unformatted source (its s9pk.mk), so CI and the pre-push hook
    run the format check themselves, before make: unformatted source must
    fail there, not be rewritten and pass (#617's review). Start9's review
    runs a format check."""
    ci = (ROOT / ".github" / "workflows" / "ci.yml").read_text()
    job = ci.split("\n  startos:\n", 1)[1].split("\n  startos-pack:\n", 1)[0]
    assert "run: npm run format:check" in job
    assert job.index("npm run format:check") < job.index("make javascript/index.js")
    hook = (ROOT / ".githooks" / "pre-push").read_text()
    assert "npm run -s format:check && rm -rf javascript && make" in hook


def test_set_login_credentials_says_what_a_reset_leaves_valid():
    """Start9's recipe-reset-password.md (2026-11-24): a new password doesn't
    by itself sign anyone out, so the action revokes what it can and its
    warning says what survives. The app's set-password ends every browser's
    session and leaves the AI key (which Settings > Connect an AI Assistant
    revokes), so the warning says both."""
    cli = (ROOT / "backend" / "cli.py").read_text()
    reset = cli.split("def cmd_set_password", 1)[1].split("\ndef ", 1)[0]
    assert "end_all_sessions(db)" in reset
    for name in ("ai_key", "mcp_key", "HASH_KEY"):  # the key's setting (services/ai_key.py)
        assert name not in reset, name
    action = " ".join(read("startos/actions/setCredentials.ts").split())
    found = re.search(r"\? i18n\( (['\"])(.+?)\1, \)", action)
    assert found, "setCredentials.ts: no warning where this test looks"
    warning = found.group(2)
    assert "signs out every browser" in warning
    assert "An AI key you created keeps working" in warning
    assert "Settings > Connect an AI Assistant" in warning


def test_every_pull_request_to_start9_names_its_agents():
    """Start9's publishing.md, "The Pipeline" (2026-12-02): a pull request
    to the fork gives three lines, `harness:`, `model:` and `effort:`, for
    each AI agent that wrote any of it. Every step of ours that opens or
    adds to one says so, and no doc still speaks of the one `model:` line."""
    # How the steps behave is test_start9_models.py's; here, that each says it.
    for doc in ("docs/STARTOS-PACKAGE.md", "docs/RELEASING.md"):
        text = " ".join((ROOT / doc).read_text().split())
        assert "gh pr create -R <fork>" in text, doc
        assert "`harness: claude-code`, `model: claude-opus-5-5`, `effort: high`" in text, doc
        assert "scripts/start9-models.sh" in text, doc
    flow = " ".join((ROOT / "docs" / "HOW-CHANGES-FLOW.md").read_text().split())
    assert "Send vX.Y.Z to Start9" in flow and "`harness: …`, `model: …` and `effort: …`" in flow
    # A commit's own lines, which the script reads: named where commits are described
    assert "`Agent-Harness`, `Agent-Model` and `Agent-Effort`" in flow
    for doc in ("docs/STARTOS-PACKAGE.md", "docs/RELEASING.md", "docs/HOW-CHANGES-FLOW.md", "docs/MAINTENANCE-LEAD.md"):
        text = " ".join((ROOT / doc).read_text().split())
        assert "`model:` line doesn't" not in text and "the `model:` line" not in text, doc
    mirror = (ROOT / ".github" / "workflows" / "release.yml").read_text().split("\n  mirror:\n", 1)[1]
    assert "scripts/start9-models.sh --fork \"$TAG\"" in mirror


def test_security_md_reports_privately_to_upstream_repo():
    """Start9's project-structure.md § SECURITY.md: private reporting names a
    dedicated security-report email beside GitHub's private form on the
    maintainer's own repository (not Start9's fork), links upstream's policy,
    and carries no template TODO comments or placeholders."""
    text = read("SECURITY.md")
    assert "## Reporting a vulnerability" in text
    assert "todo" not in text.lower()
    assert "<!--" not in text and "{{name}}" not in text
    email_line = "- Email: `DigiMonk73@proton.me`"
    form_url = "https://github.com/DigiMonk73/BTCTX-MCP/security/advisories/new"
    assert email_line in text
    assert re.findall(r"[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+", text) == ["DigiMonk73@proton.me"]
    assert form_url in text
    assert text.index("## Reporting a vulnerability") < text.index(email_line) < text.index(form_url)
    assert "never in a public issue, pull request or discussion" in " ".join(text.split())
    assert "https://github.com/DigiMonk73/BTCTX-MCP/blob/main/SECURITY.md" in text
    assert "Start9-Community/BTCTX-StartOS/security" not in text


def test_dockerignore_keeps_build_artifacts_and_keys_out():
    """Start9's SDK 5 package template excludes .startos, node_modules,
    javascript, ncc-cache, docker-images and *.s9pk from Docker contexts."""
    lines = {line.strip() for line in read(".dockerignore").splitlines() if line.strip()}
    expected = {".git", ".gitmodules", ".startos", "node_modules", "javascript", "ncc-cache", "docker-images", "*.s9pk"}
    assert expected <= lines


def _yaml_without_comments(name: str) -> str:
    return re.sub(r"^[ \t]*#.*\n?", "", read(name), flags=re.M)


def test_startos_workflows_keep_main_branch_and_template_shape():
    """Start9's current package template builds draft pull requests and lets
    reusable release workflows read vars directly while passing Start9's four
    declared secrets; our mirror and fork keep 'main' as their default branch."""
    build = _yaml_without_comments(".github/workflows/build.yml")
    retarget = _yaml_without_comments(".github/workflows/pr-retarget.yml")
    release = _yaml_without_comments(".github/workflows/release.yml")
    tag_release = _yaml_without_comments(".github/workflows/tagAndRelease.yml")
    sync_next = _yaml_without_comments(".github/workflows/syncNext.yml")

    expected_uses = {
        "build.yml": (build, "Start9Labs/start-technologies/.github/workflows/build.yml@master"),
        "pr-retarget.yml": (retarget, "Start9Labs/start-technologies/.github/workflows/build.yml@master"),
        "release.yml": (release, "Start9Labs/start-technologies/.github/workflows/release.yml@master"),
        "tagAndRelease.yml": (tag_release, "Start9Labs/start-technologies/.github/workflows/tagAndRelease.yml@master"),
        "syncNext.yml": (sync_next, "Start9Labs/start-technologies/.github/workflows/syncNext.yml@master"),
    }
    for name, (wf, target) in expected_uses.items():
        uses = re.findall(r"^\s*(?:-\s*)?uses\s*:\s*(\S+)\s*$", wf, re.M)
        assert uses == [target], f"{name}: unexpected uses target {uses!r}"
        assert re.search(r"^\s*(?:-\s*)?run\s*:", wf, re.M) is None, f"{name}: unexpected run step"
        assert re.search(r"^\s*steps\s*:", wf, re.M) is None, f"{name}: unexpected steps block"
        assert re.search(r"^\s*with\s*:", wf, re.M) is None, f"{name}: unexpected with block"
        jobs_part = wf.split("\njobs:\n", 1)[1]
        job_keys = re.findall(r"^  [A-Za-z0-9_-]+:(?:\s*(?:#.*)?)?$", jobs_part, re.M)
        assert len(job_keys) == 1, f"{name}: expected 1 job, got {job_keys!r}"

    assert "draft" not in build and "ready_for_review" not in build
    assert re.search(r"^\s*if:\s*github\.event\.changes\.base\s*$", retarget, re.M)
    for name, wf in (("build.yml", build), ("pr-retarget.yml", retarget), ("syncNext.yml", sync_next)):
        assert "DEV_KEY" not in wf, f"{name}: must not mention DEV_KEY"
        assert "secrets." not in wf, f"{name}: must not reference secrets"
        assert re.search(r"^\s*secrets\s*:", wf, re.M) is None, f"{name}: must not pass secrets"
    for wf in (build, tag_release, sync_next):
        assert re.search(r"""branches:\s*\[\s*['"]main['"]\s*\]""", wf)

    expected_secrets = {"DEV_KEY", "S3_ACCESS_KEY", "S3_SECRET_KEY", "PACKAGES_TOKEN"}
    for name, wf in (("release.yml", release), ("tagAndRelease.yml", tag_release)):
        compact = "\n".join(line for line in wf.splitlines() if line.strip())
        match = re.search(r"^([ \t]*)secrets:\s*\n((?:\1[ \t]+\S.*\n?)+)", compact, re.M)
        assert match, f"{name}: missing secrets block"
        pairs = re.findall(r"^\s*([A-Z0-9_]+):\s*\$\{\{\s*secrets\.([A-Z0-9_]+)\s*\}\}\s*$", match.group(2), re.M)
        non_empty = [line for line in match.group(2).splitlines() if line.strip()]
        assert len(pairs) == len(non_empty), f"{name}: unexpected secret line in {match.group(2)!r}"
        assert all(key == ref for key, ref in pairs), f"{name}: mismatched secret mapping {pairs!r}"
        assert len(pairs) == len(expected_secrets) and {key for key, _ in pairs} == expected_secrets, (
            f"{name}: unexpected secret set {pairs!r}"
        )
        all_secret_refs = re.findall(r"secrets\.([A-Z0-9_]+)", compact)
        assert len(all_secret_refs) == len(expected_secrets) and set(all_secret_refs) == expected_secrets, (
            f"{name}: unexpected secret references {all_secret_refs!r}"
        )
