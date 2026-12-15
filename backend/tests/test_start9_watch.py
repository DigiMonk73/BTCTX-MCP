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
import json, os, sys
args = sys.argv[1:]
cmd = " ".join(args[:2])
if cmd == "release list":
    print("")
    sys.exit(0)
if cmd == "issue list":
    print("")
    sys.exit(0)
if cmd == "run list":
    print("")
    sys.exit(0)
if args[:1] == ["api"]:
    path = args[1]
    jq_expr = args[args.index("--jq") + 1] if "--jq" in args else None
    fixtures = json.load(open(os.environ["WATCH_FIXTURES"]))
    data = fixtures.get("live-docs", []) if "sha=live-docs&" in path else fixtures.get("master", []) if "sha=master&" in path else []
    if jq_expr:
        import subprocess
        r = subprocess.run(["jq", "-r", jq_expr], input=json.dumps(data), text=True, capture_output=True)
        sys.stdout.write(r.stdout)
        sys.stderr.write(r.stderr)
        sys.exit(r.returncode)
    print(json.dumps(data))
    sys.exit(0)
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


def _run_watch(tmp_path: Path, commits: list[dict], *, master_commits: list[dict] | None = None, bash_bin: str = "bash"):
    """Run scripts/start9-watch.sh against stand-in gh/npm fixtures."""
    repo = _init_watch_repo(tmp_path)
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

    fixtures_file.write_text(json.dumps({"live-docs": commits, "master": master_commits or []}))
    env = {
        "PATH": f"{bin_dir}{os.pathsep}{os.environ['PATH']}",
        "HOME": str(tmp_path),
        "GITHUB_REPOSITORY": "DigiMonk73/BTCTX-MCP",
        "WATCH_FIXTURES": str(fixtures_file),
        "WATCH_ISSUES": str(issues_dir),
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
