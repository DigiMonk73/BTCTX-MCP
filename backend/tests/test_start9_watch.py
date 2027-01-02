"""
The Start9 watch (docs/STARTOS-PACKAGE.md, "Watching Start9"; the owner,
2026-10-23): looking at everything the StartOS package must follow, not only
the SDK and start-cli as the weekly check it replaces did. Written to run
daily; weekly, on Mondays, since 2026-10-31, hours before the Monday report
(test_monday_report.py) lists the issues it opened.
These read the files and run the script against a local git repo and stand-in
gh/npm fixtures, never contacting GitHub or npm.
"""

import json
import os
import re
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
WORKFLOW = (ROOT / ".github" / "workflows" / "start9-watch.yml").read_text()
SCRIPT = ROOT / "scripts" / "start9-watch.sh"
needs_jq = pytest.mark.skipif(shutil.which("jq") is None, reason="the script needs jq")


FAKE_GH = """#!{python}
import json, os, subprocess, sys
args = sys.argv[1:]
cmd = " ".join(args[:2])
fixtures = json.load(open(os.environ["WATCH_FIXTURES"]))

def _run_jq(data):
    if "--jq" in args:
        jq_expr = args[args.index("--jq") + 1]
        r = subprocess.run(["jq", "-r", jq_expr], input=json.dumps(data), text=True, capture_output=True)
        sys.stdout.write(r.stdout)
        sys.stderr.write(r.stderr)
        sys.exit(r.returncode)
    print(json.dumps(data))
    sys.exit(0)

if cmd == "release list":
    _run_jq(fixtures.get("releases", []))
if cmd == "issue list":
    if "--search" in args and os.environ.get("WATCH_SEARCHES"):
        with open(os.environ["WATCH_SEARCHES"], "a") as f:
            f.write(args[args.index("--search") + 1] + "\\n")
    print("")
    sys.exit(0)
if cmd == "run list":
    repo = args[args.index("-R") + 1] if "-R" in args else ""
    _run_jq(fixtures.get("runs", {{}}).get(repo, []))
if args[:1] == ["api"]:
    path = args[1]
    data = fixtures.get("live-docs", []) if "sha=live-docs&" in path else fixtures.get("master", []) if "sha=master&" in path else []
    _run_jq(data)
if cmd == "issue create":
    out = os.environ["WATCH_ISSUES"]
    n = len([p for p in os.listdir(out) if p.endswith(".args")])
    with open(os.path.join(out, f"{{n}}.args"), "w") as f:
        f.write("\\n".join(args) + "\\n")
    body = args[args.index("--body") + 1]
    with open(os.path.join(out, f"{{n}}.md"), "w") as f:
        f.write(body)
    print(f"https://github.com/DigiMonk73/BTCTX-MCP/issues/{{n + 1}}")
    sys.exit(0)
print("unexpected: gh " + " ".join(args), file=sys.stderr)
sys.exit(2)
"""


def _init_watch_repo(tmp_path: Path) -> Path:
    """Create a local bare origin/develop repo holding scripts/start9-watch.sh."""
    origin = tmp_path / "origin.git"
    repo = tmp_path / "repo"
    git_env = {
        **os.environ,
        "GIT_CONFIG_GLOBAL": os.devnull,
        "GIT_CONFIG_NOSYSTEM": "1",
        "GIT_AUTHOR_NAME": "Test",
        "GIT_AUTHOR_EMAIL": "test@example.com",
        "GIT_COMMITTER_NAME": "Test",
        "GIT_COMMITTER_EMAIL": "test@example.com",
    }
    subprocess.run(["git", "init", "-q", "--bare", str(origin)], check=True, env=git_env)
    subprocess.run(["git", "init", "-q", "-b", "develop", str(repo)], check=True, env=git_env)
    (repo / "startos").mkdir()
    (repo / "startos" / "package.json").write_text('{"dependencies":{"@start9labs/start-sdk":"5.0.1"}}\n')
    (repo / ".github" / "workflows").mkdir(parents=True)
    (repo / ".github" / "workflows" / "ci.yml").write_text("env:\n  START_CLI_VERSION: v3.0.0\n")
    (repo / "scripts").mkdir()
    shutil.copy2(SCRIPT, repo / "scripts" / "start9-watch.sh")
    pull = repo / "scripts" / "start9-pull.sh"
    pull.write_text("#!/bin/sh\nexit 0\n")
    pull.chmod(0o755)
    subprocess.run(["git", "-C", str(repo), "add", "."], check=True, env=git_env)
    subprocess.run(["git", "-C", str(repo), "commit", "-q", "-m", "init"], check=True, env=git_env)
    subprocess.run(["git", "-C", str(repo), "remote", "add", "origin", str(origin)], check=True, env=git_env)
    subprocess.run(["git", "-C", str(repo), "push", "-q", "origin", "develop"], check=True, env=git_env)
    return repo


def _run_watch(
    tmp_path: Path,
    commits: list[dict],
    *,
    master_commits: list[dict] | None = None,
    releases: list[dict] | None = None,
    runs: dict[str, list[dict]] | None = None,
    fork: str = "",
    bash_bin: str = "bash",
):
    """Run scripts/start9-watch.sh against stand-in gh/npm fixtures.

    Note (#1183): FAKE_GH evaluates --jq filters through C `jq`, whereas
    production runs them through `gh`'s built-in `gojq` (where `[[:cntrl:]]`
    omits C1 controls U+0080-U+009F, and `gh api` rewrites C0 controls as
    caret escapes). That is why `start9-watch.sh` and `monday-report.sh`
    spell out `\\u0000-\\u001f\\u007f-\\u009f` explicitly instead of `[[:cntrl:]]`.
    """
    repo = _init_watch_repo(tmp_path)
    if fork:
        pull = repo / "scripts" / "start9-pull.sh"
        pull.write_text(f"#!/bin/sh\nif [ \"$1\" = \"--fork\" ]; then echo '{fork}'; fi\nexit 0\n")
        pull.chmod(0o755)
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    fake_gh = bin_dir / "gh"
    fake_gh.write_text(FAKE_GH.format(python=sys.executable))
    fake_gh.chmod(0o755)
    fake_npm = bin_dir / "npm"
    fake_npm.write_text("#!/bin/sh\necho 5.0.1\n")
    fake_npm.chmod(0o755)
    issues_dir = tmp_path / "issues"
    issues_dir.mkdir()
    fixtures_file = tmp_path / "fixtures.json"

    fixtures_file.write_text(json.dumps({
        "live-docs": commits,
        "master": master_commits or [],
        "releases": releases or [],
        "runs": runs or {},
    }))
    env = {
        "PATH": f"{bin_dir}{os.pathsep}{os.environ['PATH']}",
        "HOME": str(tmp_path),
        "GITHUB_REPOSITORY": "DigiMonk73/BTCTX-MCP",
        "WATCH_FIXTURES": str(fixtures_file),
        "WATCH_ISSUES": str(issues_dir),
        "WATCH_SEARCHES": str(tmp_path / "searches.log"),
    }
    res = subprocess.run([bash_bin, str(repo / "scripts" / "start9-watch.sh")],
                         capture_output=True, text=True, env=env)
    bodies = [p.read_text() for p in sorted(issues_dir.glob("*.md"))]
    args_list = [p.read_text() for p in sorted(issues_dir.glob("*.args"))]
    return res, bodies, args_list


def test_it_runs_weekly_and_runs_the_script():
    assert "cron: '23 8 * * 1'" in WORKFLOW
    assert "cron: '23 8 * * *'" not in WORKFLOW
    assert "run: scripts/start9-watch.sh" in WORKFLOW
    assert not (ROOT / ".github" / "workflows" / "startos-sdk-check.yml").exists()


def test_it_watches_each_thing_start9_changes():
    calls = [line for line in SCRIPT.read_text().splitlines() if line and not line.startswith((" ", "#", "\t"))]
    for check in ("check_sdk", "check_start_cli", "check_startos", "check_registry", "check_fork"):
        assert check in calls, f"{check} isn't run"
    assert any(c.startswith("check_commits live-docs") for c in calls), "Start9's packaging guide"
    assert any(c.startswith("check_commits master") for c in calls), "Start9's shared package workflows"
    assert 'check_builds "$MIRROR"' in calls


def test_it_reads_develops_pins_and_never_switches_a_checkout():
    text = SCRIPT.read_text()
    assert 'REF="${WATCH_REF:-origin/develop}"' in text
    assert "git checkout" not in text and "git switch" not in text


def test_the_script_parses():
    # /bin/bash is 3.2 on a Mac, where a here-document inside $( ) with an
    # apostrophe in it doesn't parse; CI's bash is 5
    bashes = {"bash"} | ({"/bin/bash"} if Path("/bin/bash").exists() else set())
    for bash in sorted(bashes):
        subprocess.run([bash, "-n", str(SCRIPT)], check=True)


def test_it_refuses_an_argument_it_doesnt_know():
    # A typo such as --dryrun must not open public issues
    run = subprocess.run(["bash", str(SCRIPT), "--dryrun"], capture_output=True, text=True)
    assert run.returncode == 2 and "usage" in run.stderr


def test_start9_watch_script_does_not_rewrite_hashes_into_cross_repo_links():
    # #1177: rewriting #N to Start9Labs/start-technologies#N leaves "mentioned this"
    # backlinks on Start9's threads every week.
    assert "Start9Labs/start-technologies#" not in SCRIPT.read_text()


@needs_jq
def test_commit_watch_leaves_no_cross_repo_backlinks_or_mentions(tmp_path):
    bidi = "\u202e"
    commits = [
        {
            "sha": "11111111aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa",
            "html_url": "https://github.com/Start9Labs/start-technologies/commit/11111111aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa",
            "commit": {"committer": {"date": "2026-12-14T10:00:00Z"}, "message": "Fix packaging docs (#4210) with @alice"},
        },
        {
            "sha": "22222222bbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbb",
            "html_url": "https://github.com/Start9Labs/start-technologies/commit/22222222bbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbb",
            "commit": {"committer": {"date": "2026-12-14T11:00:00Z"},
                       "message": "Align Start9Labs/start-technologies#4211 and GH-4212"},
        },
        {
            "sha": "33333333cccccccccccccccccccccccccccccccc",
            "html_url": "https://github.com/Start9Labs/start-technologies/commit/33333333cccccccccccccccccccccccccccccccc",
            "commit": {"committer": {"date": "2026-12-14T12:00:00Z"},
                       "message": "Merge https://github.com/Start9Labs/start-technologies/pull/4213"},
        },
        {
            "sha": "44444444dddddddddddddddddddddddddddddddd",
            "html_url": "https://github.com/Start9Labs/start-technologies/commit/44444444dddddddddddddddddddddddddddddddd",
            "commit": {"committer": {"date": "2026-12-14T13:00:00Z"},
                       "message": f"Drop `old` [x](https://github.com/Start9Labs/start-technologies/issues/4214) {bidi}\nsecond line #9999"},
        },
    ]
    res, bodies, args_list = _run_watch(tmp_path, commits)
    assert res.returncode == 0, res.stderr
    assert len(bodies) == 1
    body = bodies[0]
    args = args_list[0].splitlines()
    assert args[args.index("-R") + 1] == "DigiMonk73/BTCTX-MCP"
    assert args[args.index("--label") + 1] == "start9"

    # Never synthesize a cross-repo link, keep invisible/second-line text out
    assert "Start9Labs/start-technologies#4210" not in body
    assert bidi not in body
    assert "second line" not in body and "#9999" not in body

    # Outside inline code spans, nothing can autolink, backlink or mention anyone
    prose = re.sub(r"`[^`\n]*`", "", body)
    assert not re.search(r"(?:#|\bGH-)\d+", prose, re.I), prose
    assert not re.search(r"/(?:pull|issues)/\d+", prose), prose
    assert not re.search(r"https?://github\.com/Start9", prose, re.I), prose
    assert not re.search(r"@[A-Za-z0-9_-]+", prose), prose

    commit_lines = [line for line in body.splitlines() if line.startswith("- [`")]
    assert len(commit_lines) == 4, commit_lines
    for line in commit_lines:
        assert re.fullmatch(
            r"- \[`[0-9a-f]{8}`\]\(https://redirect\.github\.com/Start9Labs/start-technologies/commit/[0-9a-f]{40}\) "
            r"2026-12-14 `[^`\n]+`",
            line,
        ), line
    assert "`Fix packaging docs (#4210) with @alice`" in commit_lines[0]
    assert "`Drop  old  [x](https://github.com/Start9Labs/start-technologies/issues/4214)  `" in commit_lines[3]


@needs_jq
def test_commit_watch_handles_empty_null_long_and_duplicate_commits(tmp_path):
    long_msg = "A" * 240 + " #8888"
    commits = [
        {
            "sha": "aaaa111100000000000000000000000000000000",
            "html_url": "https://github.com/Start9Labs/start-technologies/commit/aaaa111100000000000000000000000000000000",
            "commit": {"committer": {"date": "2026-12-14T10:00:00Z"}, "message": ""},
        },
        {
            "sha": "bbbb222200000000000000000000000000000000",
            "html_url": "https://github.com/Start9Labs/start-technologies/commit/bbbb222200000000000000000000000000000000",
            "commit": {"committer": {"date": "2026-12-14T11:00:00Z"}, "message": None},
        },
        {
            "sha": "cccc333300000000000000000000000000000000",
            "html_url": "https://github.com/Start9Labs/start-technologies/commit/cccc333300000000000000000000000000000000",
            "commit": {"committer": {"date": "2026-12-14T12:00:00Z"}, "message": "\nsecond line #9999"},
        },
        {
            "sha": "dddd444400000000000000000000000000000000",
            "html_url": "https://github.com/Start9Labs/start-technologies/commit/dddd444400000000000000000000000000000000",
            "commit": {"committer": {"date": "2026-12-14T13:00:00Z"}, "message": "  \t```  "},
        },
        {
            "sha": "eeee555500000000000000000000000000000000",
            "html_url": "https://github.com/Start9Labs/start-technologies/commit/eeee555500000000000000000000000000000000",
            "commit": {"committer": {"date": "2026-12-14T14:00:00Z"}, "message": long_msg},
        },
    ]
    # Returned for every master workflow path; deduplication must keep it once
    master_dup = [
        {
            "sha": "ffff666600000000000000000000000000000000",
            "html_url": "https://github.com/Start9Labs/start-technologies/commit/ffff666600000000000000000000000000000000",
            "commit": {"committer": {"date": "2026-12-14T15:00:00Z"}, "message": "Workflow touch (#5000)"},
        },
    ]
    res, bodies, _ = _run_watch(tmp_path, commits, master_commits=master_dup)
    assert res.returncode == 0, res.stderr
    assert res.stderr == ""
    assert len(bodies) == 2

    live_lines = [line for line in bodies[0].splitlines() if line.startswith("- [`")]
    assert len(live_lines) == 5, live_lines
    for empty_line in live_lines[:4]:
        assert not empty_line.endswith("``") and empty_line.endswith(" 2026-12-14"), empty_line
    assert f" `{'A' * 200}`" in live_lines[4]
    assert "#8888" not in bodies[0] and "#9999" not in bodies[0]

    master_lines = [line for line in bodies[1].splitlines() if line.startswith("- [`")]
    assert len(master_lines) == 1, master_lines
    assert "`Workflow touch (#5000)`" in master_lines[0]


def test_watch_fixture_ignores_broken_global_git_config(tmp_path, monkeypatch):
    # #1183: developer git signing/hook settings in HOME/.gitconfig must not
    # interfere with _init_watch_repo's local fixture commits.
    bad_home = tmp_path / "bad-home"
    bad_home.mkdir()
    (bad_home / ".gitconfig").write_text("[commit]\n\tgpgsign = true\n[gpg]\n\tprogram = /nonexistent-gpg\n")
    monkeypatch.setenv("HOME", str(bad_home))
    monkeypatch.delenv("GIT_CONFIG_GLOBAL", raising=False)
    repo = _init_watch_repo(tmp_path / "work")
    assert (repo / ".git").is_dir()


@needs_jq
@pytest.mark.parametrize(
    "invisible",
    [
        "\x01", "\r", "\x1b", "\x7f",
        "\x80", "\x85", "\x9b", "\x9f",
        "\u061c", "\u200b", "\u200f",
        "\u2028", "\u202e", "\u2060",
        "\u2066", "\u2069", "\ufeff",
    ],
)
def test_commit_watch_takes_each_invisible_character_out(tmp_path, invisible):
    # #1183: one character from each stripped control/invisible range so
    # dropping any range fails here (and C1 controls stay aligned with gojq).
    sha = "9999000000000000000000000000000000000000"
    commits = [{
        "sha": sha,
        "html_url": f"https://github.com/Start9Labs/start-technologies/commit/{sha}",
        "commit": {
            "committer": {"date": "2026-12-14T10:00:00Z"},
            "message": f"Guide #{invisible}12 for @{invisible}alice",
        },
    }]
    res, bodies, _ = _run_watch(tmp_path, commits)
    assert res.returncode == 0, res.stderr
    assert invisible not in bodies[0]
    assert "`Guide # 12 for @ alice`" in bodies[0]


def test_start9_watch_and_monday_report_share_exact_strip_class():
    # #1183: both scripts spell out C0/DEL/C1 controls + backtick + invisible
    # format marks (never [[:cntrl:]], which omits C1 in gh's gojq).
    expected = r'[\u0000-\u001f\u007f-\u009f`\u061c\u200b-\u200f\u2028-\u202e\u2060\u2066-\u2069\ufeff]'
    for path in (SCRIPT, ROOT / "scripts" / "monday-report.sh"):
        code = "\n".join(line for line in path.read_text().splitlines() if not line.lstrip().startswith("#"))
        assert expected in code, path.name
        assert "[[:cntrl:]]" not in code, path.name


def _issue_title(args_text: str) -> str:
    args = args_text.splitlines()
    return args[args.index("--title") + 1]


def _prose_outside_code(text: str) -> str:
    return re.sub(r"`[^`\n]*`", "", text)


RELEASE_URL_RE = re.compile(
    r"\(https://github\.com/Start9Labs/start-technologies/releases/tag/"
    r"(?:start-cli|start-os|start-registry)/[A-Za-z0-9._~%-]+\)"
)


@needs_jq
def test_failed_workflow_names_are_sanitized_in_title_and_body(tmp_path):
    # #1183: failed fork workflow names cannot break out of code spans, split
    # tab fields, leave invisible chars, or put raw #N / @mentions in titles.
    fork = "Start9-Community/BTCTX-StartOS"
    hostile_name = 'Build `#42` @alice GH-99 "x"\t\x1b\u202e'
    runs = {
        fork: [
            {
                "databaseId": 1,
                "workflowName": hostile_name,
                "status": "completed",
                "conclusion": "failure",
                "url": f"https://github.com/{fork}/actions/runs/1",
                "createdAt": "2026-12-14T10:00:00Z",
            },
            {
                "databaseId": 2,
                "workflowName": "\u200b",
                "status": "completed",
                "conclusion": "failure",
                "url": f"https://github.com/{fork}/actions/runs/2",
                "createdAt": "2026-12-14T10:05:00Z",
            },
            {
                "databaseId": 3,
                "workflowName": "Green build",
                "status": "completed",
                "conclusion": "success",
                "url": f"https://github.com/{fork}/actions/runs/3",
                "createdAt": "2026-12-14T10:10:00Z",
            },
        ],
    }
    res, bodies, args_list = _run_watch(tmp_path, [], runs=runs, fork=fork)
    assert res.returncode == 0, res.stderr
    assert len(bodies) == 2
    by_title = {_issue_title(a): b for a, b in zip(args_list, bodies, strict=True)}
    hostile_title = f'Start9 build failing: {fork}, `Build  #42  @alice GH-99 "x"   `'
    assert hostile_title in by_title
    assert f"Start9 build failing: {fork}, `(unnamed)`" in by_title
    body = by_title[hostile_title]

    for ch in ("\t", "\x1b", "\u202e"):
        assert ch not in hostile_title and ch not in body
    assert '`Build  #42  @alice GH-99 "x"   `' in body
    for text in (hostile_title, body):
        prose = _prose_outside_code(text)
        assert not re.search(r"(?:#|\bGH-)\d+", prose, re.I), prose
        assert not re.search(r"@[A-Za-z0-9_-]+", prose), prose
    # open_once strips embedded double quotes from the title search query
    searches = (tmp_path / "searches.log").read_text().splitlines()
    assert searches and all(s.count('"') == 2 for s in searches), searches


@needs_jq
def test_release_tags_are_sanitized_and_normal_tags_keep_existing_titles(tmp_path):
    # #1183: normal numeric tags preserve existing deduplication titles while
    # code-spanning the version in bodies; hostile tags are stripped, wrapped
    # in code spans in both title and body, and URI-encoded in release URLs.
    normal_releases = [
        {"tagName": "start-os/v0.4.3"},
        {"tagName": "start-registry/v1.7.0"},
        {"tagName": "start-cli/v3.1.0"},
    ]
    hostile_releases = [
        {"tagName": "start-os/v0.4.4 `#42` @alice )\u202e"},
        {"tagName": "start-registry/v1.8.0-GH-99"},
        {"tagName": "start-cli/v3.2.0 `#43` @bob"},
    ]
    bashes = sorted({"bash"} | ({"/bin/bash"} if Path("/bin/bash").exists() else set()))
    for idx, bash_bin in enumerate(bashes):
        res, bodies, args_list = _run_watch(
            tmp_path / f"normal-{idx}", [], releases=normal_releases, bash_bin=bash_bin,
        )
        assert res.returncode == 0, res.stderr
        titles = [_issue_title(a) for a in args_list]
        assert titles == [
            "start-cli 3.1.0 is available",
            "StartOS 0.4.3 is out: test BitcoinTX on it",
            "start-registry 1.7.0 is out: check that we can still read the community registries",
        ]
        assert "`3.1.0`" in bodies[0] and "/releases/tag/start-cli/v3.1.0)" in bodies[0]
        assert "`0.4.3`" in bodies[1] and "/releases/tag/start-os/v0.4.3)" in bodies[1]
        assert "`1.7.0`" in bodies[2] and "/releases/tag/start-registry/v1.7.0)" in bodies[2]

        res2, bodies2, args_list2 = _run_watch(
            tmp_path / f"hostile-{idx}", [], releases=hostile_releases, bash_bin=bash_bin,
        )
        assert res2.returncode == 0, res2.stderr
        assert len(bodies2) == 3
        titles2 = [_issue_title(a) for a in args_list2]
        assert titles2 == [
            "start-cli `3.2.0  #43  @bob` is available",
            "StartOS `0.4.4  #42  @alice ) ` is out: test BitcoinTX on it",
            "start-registry `1.8.0-GH-99` is out: check that we can still read the community registries",
        ]
        for title, body in zip(titles2, bodies2, strict=True):
            assert "\u202e" not in title and "\u202e" not in body
            assert RELEASE_URL_RE.search(body), body
            assert not re.search(r"/(?:pull|issues)/\d+", body), body
            title_prose = _prose_outside_code(title)
            body_prose = RELEASE_URL_RE.sub("", _prose_outside_code(body))
            for prose in (title_prose, body_prose):
                assert not re.search(r"(?:#|\bGH-)\d+", prose, re.I), (title, prose)
                assert not re.search(r"@[A-Za-z0-9_-]+", prose), (title, prose)
        assert "%2343" in bodies2[0] and "%40bob" in bodies2[0]
        assert "%2342" in bodies2[1] and "%40alice" in bodies2[1] and "%29" in bodies2[1]
        assert "`1.8.0-GH-99`" in bodies2[2]
