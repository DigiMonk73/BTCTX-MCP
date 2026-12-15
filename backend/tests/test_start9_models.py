"""
scripts/start9-models.sh, run against a local repository (no network).
Start9's publishing.md, "The Pipeline" (2026-12-02): a pull request to the
fork gives, for each AI agent that wrote any of it, three lines of their
own, `harness:`, `model:` and `effort:`. The mirror's commits carry no
co-authors, so the script reads our commits that changed startos/: each
one's Co-Authored-By line, and its Agent-Harness, Agent-Model and
Agent-Effort lines when it has them (#1099).
"""

import os
import re
import shutil
import subprocess
from pathlib import Path

import pytest

SCRIPTS = Path(__file__).resolve().parents[2] / "scripts"
READER = SCRIPTS / "start9_agent_lines.py"
OPUS = "Claude Opus 5.5 <noreply@anthropic.com>"
SONNET = "Claude Sonnet 5.5 <noreply@anthropic.com>"


def git(cwd, *args):
    return subprocess.run(["git", *args], cwd=cwd, check=True, capture_output=True, text=True).stdout


def block(model, harness="claude-code", effort="high"):
    """One agent's three lines, as Start9's guide writes them."""
    return f"harness: {harness}\nmodel: {model}\neffort: {effort}\n"


def blocks(*agents):
    """What the script prints: each agent's three lines, a blank line between."""
    return "\n".join(agents)


@pytest.fixture
def proj(tmp_path, monkeypatch):
    for key, value in {
        "GIT_CONFIG_GLOBAL": os.devnull, "GIT_CONFIG_NOSYSTEM": "1",
        "GIT_AUTHOR_NAME": "t", "GIT_AUTHOR_EMAIL": "t@example.com",
        "GIT_COMMITTER_NAME": "t", "GIT_COMMITTER_EMAIL": "t@example.com",
    }.items():
        monkeypatch.setenv(key, value)
    proj = tmp_path / "proj"
    (proj / "scripts").mkdir(parents=True)
    (proj / "startos").mkdir()
    for name in ("start9-models.sh", "start9_agent_lines.py"):
        shutil.copy(SCRIPTS / name, proj / "scripts" / name)
    git(tmp_path, "init", "-q", "-b", "develop", str(proj))
    commit(proj, "startos/a.ts", "the last release Start9 merged", "Claude Opus 4.6 <noreply@anthropic.com>")
    git(proj, "tag", "v1")
    return proj


def commit(proj, path, subject, *trailers):
    """A commit with these lines at its end: a co-author ("Name <address>")
    or a whole line ("Agent-Effort: xhigh")."""
    file = proj / path
    file.parent.mkdir(parents=True, exist_ok=True)
    file.write_text(file.read_text() + subject + "\n" if file.exists() else subject + "\n")
    git(proj, "add", "-A")
    lines = "".join("\n" + (line if line.startswith("Agent-") else f"Co-authored-by: {line}") for line in trailers)
    git(proj, "commit", "-qm", subject + ("\n" + lines if lines else ""))


def squash(proj, message):
    """A commit to startos/ with exactly this message, as GitHub's squash
    writes one: no newline at its end, where `git commit -m` adds one."""
    file = proj / "startos" / "a.ts"
    file.write_text(file.read_text() + "squashed\n")
    git(proj, "add", "-A")
    (proj.parent / "message").write_bytes(message.encode())
    git(proj, "commit", "-q", "--cleanup=verbatim", "-F", str(proj.parent / "message"))
    raw = subprocess.run(["git", "cat-file", "commit", "HEAD"], cwd=proj, check=True, capture_output=True).stdout
    assert raw.endswith(message.encode()[-20:])


def run(proj, *args):
    return subprocess.run(["bash", str(proj / "scripts" / "start9-models.sh"), *args],
                          cwd=proj, capture_output=True, text=True)


def read_text(text):
    """The agent lines a text holds (a pull request's description)."""
    r = subprocess.run(["python3", str(READER), "--text"], input=text, capture_output=True, text=True)
    assert r.returncode == 0, r.stderr
    return r.stdout


def test_one_agent_gets_its_three_lines(proj):
    commit(proj, "startos/a.ts", "one", OPUS)
    r = run(proj, "v1")
    assert (r.returncode, r.stderr) == (0, "")
    assert r.stdout == "harness: claude-code\nmodel: claude-opus-5-5\neffort: high\n"


def test_each_agent_once_a_blank_line_between(proj):
    commit(proj, "startos/a.ts", "one", OPUS)
    commit(proj, "startos/b.ts", "two", SONNET)
    commit(proj, "startos/a.ts", "three", OPUS)
    r = run(proj, "v1")
    assert r.returncode == 0, r.stderr
    assert r.stdout == blocks(block("claude-opus-5-5"), block("claude-sonnet-5-5"))


def test_one_model_at_two_efforts_is_two_agents(proj):
    commit(proj, "startos/a.ts", "the usual", OPUS)
    commit(proj, "startos/a.ts", "harder", OPUS, "Agent-Effort: xhigh")
    assert run(proj, "v1").stdout == blocks(block("claude-opus-5-5"), block("claude-opus-5-5", effort="xhigh"))


def test_only_what_changed_startos_since_the_release(proj):
    commit(proj, "backend/x.py", "app only", SONNET)
    commit(proj, "startos/a.ts", "package", OPUS)
    assert run(proj, "v1").stdout == block("claude-opus-5-5")  # not v1's claude-opus-4-6


def test_nothing_when_no_agent_wrote_it(proj):
    commit(proj, "startos/a.ts", "by hand")
    r = run(proj, "v1")
    assert (r.returncode, r.stdout, r.stderr) == (0, "", "")


def test_another_co_author_is_named_for_a_person_and_left_out(proj):
    commit(proj, "startos/a.ts", "pair", "A Person <someone@example.com>", OPUS)
    r = run(proj, "v1")
    assert r.stdout == block("claude-opus-5-5")
    assert "A Person <someone@example.com>" in r.stderr


def test_until_a_commit(proj):
    commit(proj, "startos/a.ts", "sent", OPUS)
    git(proj, "tag", "v2")
    commit(proj, "startos/a.ts", "after", SONNET)
    assert run(proj, "v1", "v2").stdout == block("claude-opus-5-5")


@pytest.mark.parametrize("args", [("v0",), ("", "v1"), ("v1", "")])
def test_a_range_that_isnt_one_is_refused(proj, args):
    # Never "no agents": that would leave the lines off without a word.
    r = run(proj, *args)
    assert r.returncode == 2 and r.stdout == ""
    assert "not a commit here" in r.stderr


@pytest.mark.parametrize("co_author", ["Claude <noreply@anthropic.com>", "Claude Code <noreply@anthropic.com>"])
def test_a_claude_name_with_no_model_id_is_named_not_guessed(proj, co_author):
    commit(proj, "startos/a.ts", "bare", co_author)
    r = run(proj, "v1")
    assert (r.returncode, r.stdout) == (0, "")
    assert co_author in r.stderr


def test_a_note_after_the_name_is_not_part_of_the_id(proj):
    commit(proj, "startos/a.ts", "long", "Claude Opus 4.7 (1M context) <noreply@anthropic.com>")
    assert run(proj, "v1").stdout == block("claude-opus-4-7")


def test_a_bot_is_no_agent_and_no_question(proj):
    commit(proj, "startos/a.ts", "bumped", "dependabot[bot] <49699333+dependabot[bot]@users.noreply.github.com>")
    r = run(proj, "v1")
    assert (r.returncode, r.stdout, r.stderr) == (0, "", "")


# A commit's own Agent- lines (#1099)

def test_a_commit_with_all_three_lines_needs_no_co_author(proj):
    commit(proj, "startos/a.ts", "another agent", "Agent-Harness: neon-cli", "Agent-Model: neon-1", "Agent-Effort: medium")
    r = run(proj, "v1")
    assert (r.returncode, r.stderr) == (0, "")
    assert r.stdout == block("neon-1", harness="neon-cli", effort="medium")


def test_the_agents_own_co_author_line_is_no_second_agent(proj):
    commit(proj, "startos/a.ts", "another agent", "Neon <neon@example.com>",
           "Agent-Harness: neon-cli", "Agent-Model: neon-1", "Agent-Effort: medium")
    r = run(proj, "v1")
    assert (r.returncode, r.stderr) == (0, "")
    assert r.stdout == block("neon-1", harness="neon-cli", effort="medium")


def test_agent_model_wins_over_the_co_authors_name(proj):
    commit(proj, "startos/a.ts", "exact id", OPUS, "Agent-Model: claude-opus-5-5-20261101")
    r = run(proj, "v1")
    assert (r.returncode, r.stderr) == (0, "")
    assert r.stdout == block("claude-opus-5-5-20261101")


def test_a_claude_code_commit_may_leave_the_usual_two_out(proj):
    # The usual harness and effort, claude-code and high: only what differs is written.
    commit(proj, "startos/a.ts", "harder", OPUS, "Agent-Effort: max")
    assert run(proj, "v1").stdout == block("claude-opus-5-5", effort="max")


def test_the_lines_are_read_whatever_their_case_and_line_ends(proj):
    squash(proj, "Windows\r\n\r\nco-authored-by: " + OPUS + "\r\nAGENT-EFFORT:   low  \r\n")
    r = run(proj, "v1")
    assert (r.stdout, r.stderr) == (block("claude-opus-5-5", effort="low"), "")


def test_claude_in_another_harness_gets_no_effort_guessed(proj):
    # "high" is Claude Code's usual; another harness names its own levels.
    commit(proj, "startos/a.ts", "elsewhere", OPUS, "Agent-Harness: cursor")
    r = run(proj, "v1")
    assert (r.returncode, r.stdout) == (0, "")
    assert "claude-opus-5-5" in r.stderr and "effort" in r.stderr


def test_another_agent_without_harness_or_effort_is_named_not_guessed(proj):
    commit(proj, "startos/a.ts", "half said", "Agent-Model: neon-1")
    r = run(proj, "v1")
    assert (r.returncode, r.stdout) == (0, "")
    assert "neon-1" in r.stderr and "harness" in r.stderr and "effort" in r.stderr
    assert git(proj, "rev-parse", "--short", "HEAD").strip() in r.stderr  # where a person looks


def test_lines_with_no_one_model_to_belong_to_are_named(proj):
    commit(proj, "startos/a.ts", "two models, one effort", OPUS, SONNET, "Agent-Effort: xhigh")
    r = run(proj, "v1")
    assert (r.returncode, r.stdout) == (0, "")
    assert "Agent-Effort" in r.stderr and git(proj, "rev-parse", "--short", "HEAD").strip() in r.stderr


@pytest.mark.parametrize("message", [
    "Apart\n\nCo-Authored-By: " + OPUS + "\n\nAgent-Effort: xhigh\n",
    "Apart\n\nCo-Authored-By: " + OPUS + "\n\t\nAgent-Effort: xhigh",
    "Apart\n\nAgent-Effort: xhigh\n\nCo-Authored-By: " + OPUS,
    "Apart\n\nCo-Authored-By: " + OPUS + "\n\nAgent-Effort: quite high",
    "Apart\n\nCo-Authored-By: " + OPUS + "\n\nAgent-Effort: low\nAgent-Effort: xhigh",
])
def test_lines_set_apart_from_their_co_author_name_neither(proj, message):
    # They belong with the co-author's line, no blank line between. Apart,
    # nothing says whose they are; and the co-author's usual "high" beside
    # them would be a guess the lines themselves contradict.
    squash(proj, message)
    r = run(proj, "v1")
    assert (r.returncode, r.stdout) == (0, "")
    assert "Agent-Effort" in r.stderr and "claude-opus-5-5" in r.stderr


def test_all_three_lines_set_apart_leave_their_co_author_no_usual(proj):
    # As `git commit -m … -m … -m …` writes it: the agent's own three lines
    # stand; the co-author's line beside them is no second agent at "high".
    squash(proj, "Apart\n\nCo-Authored-By: A Person <someone@example.com>\nCo-Authored-By: " + OPUS + "\n\n"
           "Agent-Harness: claude-code\nAgent-Model: claude-opus-5-5\nAgent-Effort: xhigh")
    r = run(proj, "v1")
    assert r.stdout == block("claude-opus-5-5", effort="xhigh")
    assert "claude-opus-5-5" in r.stderr and "usual" in r.stderr
    assert "A Person <someone@example.com>" in r.stderr  # what the co-author's paragraph said is still said


def test_lines_set_apart_leave_an_agent_with_its_own_lines_alone(proj):
    squash(proj, "Apart\n\nCo-Authored-By: " + OPUS + "\nAgent-Effort: xhigh\n\nAgent-Effort: low")
    r = run(proj, "v1")
    assert r.stdout == block("claude-opus-5-5", effort="xhigh")
    assert "Agent-Effort" in r.stderr


def test_a_claude_model_named_by_agent_model_alone_gets_no_usual(proj):
    # The usual stands for Claude Code's own co-author line, never for a model's name
    commit(proj, "startos/a.ts", "no co-author", "Agent-Model: claude-opus-5-5")
    r = run(proj, "v1")
    assert (r.returncode, r.stdout) == (0, "")
    assert "claude-opus-5-5" in r.stderr and "harness" in r.stderr


def test_lines_set_apart_put_no_other_commits_agent_in_doubt(proj):
    squash(proj, "Squash (#5)\n\n* one\n\nCo-Authored-By: " + OPUS + "\n\n* two\n\nAgent-Effort: xhigh\n\n"
           "* three\n\nCo-Authored-By: " + SONNET)
    r = run(proj, "v1")
    assert r.stdout == blocks(block("claude-opus-5-5"), block("claude-sonnet-5-5"))
    assert "Agent-Effort" in r.stderr


def test_another_model_beside_a_claude_co_author_gets_no_usual(proj):
    commit(proj, "startos/a.ts", "whose", OPUS, "Agent-Model: gpt-5.1")
    r = run(proj, "v1")
    assert (r.returncode, r.stdout) == (0, "")
    assert "gpt-5.1" in r.stderr and "harness" in r.stderr


def test_an_example_in_a_messages_text_is_no_line_of_the_commit(proj):
    squash(proj, "Explain\n\nA commit made otherwise ends:\n\n    Co-Authored-By: " + SONNET + "\n    Agent-Effort: xhigh\n\n"
           "Co-Authored-By: " + OPUS)
    r = run(proj, "v1")
    assert (r.stdout, r.stderr) == (block("claude-opus-5-5"), "")


def test_paragraphs_are_told_apart_with_windows_line_ends(proj):
    # A squash's message edited in GitHub's web form
    squash(proj, "Squash (#6)\r\n\r\n* one\r\n\r\nCo-Authored-By: " + OPUS + "\r\nAgent-Effort: xhigh\r\n\r\n"
           "* two\r\n\r\nCo-Authored-By: " + SONNET + "\r\n\r\n---------\r\n\r\n"
           "Co-authored-by: " + OPUS + "\r\nCo-authored-by: " + SONNET)
    r = run(proj, "v1")
    assert r.stdout == blocks(block("claude-opus-5-5", effort="xhigh"), block("claude-sonnet-5-5"))
    assert r.stderr == ""


def test_a_line_given_twice_with_two_values_is_named(proj):
    commit(proj, "startos/a.ts", "which one", OPUS, "Agent-Effort: low", "Agent-Effort: high")
    r = run(proj, "v1")
    assert (r.returncode, r.stdout) == (0, "")
    assert "Agent-Effort" in r.stderr


def test_a_value_that_is_no_single_word_is_named(proj):
    commit(proj, "startos/a.ts", "a sentence", OPUS, "Agent-Effort: quite high")
    r = run(proj, "v1")
    assert (r.returncode, r.stdout) == (0, "")
    assert "Agent-Effort" in r.stderr


def test_a_second_co_author_beside_another_agents_lines_is_named(proj):
    commit(proj, "startos/a.ts", "two of them", "Neon <neon@example.com>", "Cursor <cursoragent@cursor.com>",
           "Agent-Harness: neon-cli", "Agent-Model: neon-1", "Agent-Effort: medium")
    r = run(proj, "v1")
    assert r.stdout == block("neon-1", harness="neon-cli", effort="medium")
    assert "Cursor <cursoragent@cursor.com>" in r.stderr


# GitHub's squash: each commit's message in its middle, then its own list of co-authors

def test_a_squash_carries_its_commits_lines_in_its_middle(proj):
    squash(proj, "Squash (#1)\n\n* one\n\nCo-Authored-By: " + OPUS + "\n\n"
           "* two\n\n---------\n\nCo-authored-by: " + SONNET)
    assert run(proj, "v1").stdout == blocks(block("claude-opus-5-5"), block("claude-sonnet-5-5"))


def test_githubs_list_at_a_squashs_end_repeats_no_agent(proj):
    # GitHub ends a squash with every co-author again, without the Agent-
    # lines: read as a commit's own, it would add the same model at "high".
    squash(proj, "Squash (#2)\n\n* one\n\nCo-Authored-By: " + OPUS + "\nAgent-Effort: xhigh\n\n"
           "---------\n\nCo-authored-by: " + OPUS)
    r = run(proj, "v1")
    assert (r.stdout, r.stderr) == (block("claude-opus-5-5", effort="xhigh"), "")


def test_a_squash_of_two_efforts_keeps_both(proj):
    squash(proj, "Squash (#3)\n\n* harder\n\nCo-Authored-By: " + OPUS + "\nAgent-Effort: xhigh\n\n"
           "* the usual\n\nCo-Authored-By: " + OPUS + "\n\n---------\n\nCo-authored-by: " + OPUS)
    assert run(proj, "v1").stdout == blocks(block("claude-opus-5-5"), block("claude-opus-5-5", effort="xhigh"))


def test_githubs_list_repeats_no_agent_however_it_spells_the_co_author(proj):
    squash(proj, "Squash (#7)\n\n* one\n\nCo-Authored-By: Cursor <cursoragent@cursor.com>\n"
           "Co-Authored-By: " + OPUS + "\nAgent-Effort: xhigh\n\n---------\n\n"
           "Co-authored-by: Cursor   <cursoragent@cursor.com>\nCo-authored-by: claude opus 5.5 <noreply@anthropic.com>")
    r = run(proj, "v1")
    assert r.stdout == block("claude-opus-5-5", effort="xhigh")
    assert r.stderr.count("Cursor") == 1  # asked of a person once, not again for the list's spelling


def test_a_commits_own_line_at_a_messages_end_is_no_list_of_githubs(proj):
    # No rule above it: the second commit's own co-author, at the usual effort
    squash(proj, "Squash (#10)\n\n* harder\n\nCo-Authored-By: " + OPUS + "\nAgent-Effort: xhigh\n\n"
           "* the usual\n\nCo-Authored-By: " + OPUS)
    assert run(proj, "v1").stdout == blocks(block("claude-opus-5-5"), block("claude-opus-5-5", effort="xhigh"))


def test_githubs_bare_claude_for_a_model_a_commit_named_is_no_question(proj):
    # GitHub keeps one name for an address, at times the bare "Claude" for
    # the address every Claude model shares.
    squash(proj, "Squash (#8)\n\n* one\n\nCo-Authored-By: " + OPUS + "\nAgent-Effort: xhigh\n\n"
           "---------\n\nCo-authored-by: Claude <noreply@anthropic.com>")
    r = run(proj, "v1")
    assert (r.stdout, r.stderr) == (block("claude-opus-5-5", effort="xhigh"), "")


@pytest.mark.parametrize("named", ["", "Co-Authored-By: Cursor <cursoragent@cursor.com>\n\n"])
def test_githubs_bare_claude_no_commit_named_is_still_a_question(proj, named):
    squash(proj, "Squash (#9)\n\n* one\n\n" + named + "---------\n\nCo-authored-by: Claude <noreply@anthropic.com>")
    r = run(proj, "v1")
    assert r.stdout == "" and "Claude <noreply@anthropic.com>" in r.stderr


def test_githubs_list_still_names_a_co_author_no_commit_named(proj):
    squash(proj, "Squash (#4)\n\n* one\n\nCo-Authored-By: " + OPUS + "\n\n---------\n\n"
           "Co-authored-by: " + OPUS + "\nCo-authored-by: Cursor <cursoragent@cursor.com>")
    r = run(proj, "v1")
    assert r.stdout == block("claude-opus-5-5")
    assert "Cursor <cursoragent@cursor.com>" in r.stderr


# The lines a text holds: what the release workflow reads from a pull request's description

def test_a_description_is_read_however_its_lines_are_written():
    text = "Notes\r\n\r\n  `harness: claude-code`\r\n  `model:claude-opus-5-5`\r\n  `effort: high`\r\n\r\n> Harness: neon-cli\n> Model: neon-1 (the second)\n> Effort: medium\n"
    assert read_text(text) == blocks(block("claude-opus-5-5"), block("neon-1", harness="neon-cli", effort="medium"))


def test_a_description_is_read_around_its_comments():
    text = "<!-- how -->\n" + block("claude-opus-5-5") + "<!-- more -->\nNotes\n\n<!-- left open\n" + block("claude-sonnet-5-5")
    assert read_text(text) == block("claude-opus-5-5")  # a comment left open hides the rest of the page


def test_a_description_names_each_agent_once_in_its_own_order():
    text = block("claude-sonnet-5-5") + "\n" + block("claude-opus-5-5") + "\n" + block("claude-sonnet-5-5")
    assert read_text(text) == blocks(block("claude-sonnet-5-5"), block("claude-opus-5-5"))


@pytest.mark.parametrize("text", [
    "Notes\n\nmodel: claude-opus-5-5, claude-sonnet-5-5\n",    # the one line Start9 asked for until 2026-12-02
    "harness: claude-code\nmodel: claude-opus-5-5\n",            # no effort
    "harness: claude-code\n\nmodel: claude-opus-5-5\neffort: high\n",  # not one agent's three lines together
    "The model: it is new. The effort: high.\n",
    "harness: claude-code\nmodel: claude-opus-4-6\nmodel: claude-opus-5-5\neffort: high\n",  # which model?
    "<!-- the lines Start9 asks for:\n" + block("claude-opus-5-5") + "-->\n",  # shown on no page
    "",
])
def test_a_description_without_an_agents_three_lines_holds_none(text):
    assert read_text(text) == ""


# --- what the fork holds, and the release workflow's own steps ---

def fork_holding(tmp_path, proj, *revs):
    """Start9's fork: our syncs of `revs`, oldest first, with their own
    commits between; the last inside a squash of our pull request."""
    fork = tmp_path / "fork"
    git(tmp_path, "init", "-q", "-b", "main", str(fork))
    *older, newest = [git(proj, "rev-parse", "--short", rev).strip() for rev in revs]
    for sha in older:
        git(fork, "commit", "-q", "--allow-empty", "-m", f"Sync from DigiMonk73/BTCTX-MCP@{sha} (0.1)")
    git(fork, "commit", "-q", "--allow-empty", "-m", "Their template update")
    git(fork, "commit", "-q", "--allow-empty", "-m", f"BitcoinTX v1 (#4)\n\n* Sync from DigiMonk73/BTCTX-MCP@{newest} (1)")
    return fork


def test_since_what_the_fork_holds(tmp_path, proj, monkeypatch):
    commit(proj, "startos/a.ts", "sent", OPUS)
    monkeypatch.setenv("START9_FORK", "Start9-Community/BTCTX-StartOS")
    monkeypatch.setenv("START9_BRANCH", "main")
    monkeypatch.setenv("FORK_URL", str(fork_holding(tmp_path, proj, "v1")))
    assert run(proj).stdout == block("claude-opus-5-5")  # not v1's claude-opus-4-6
    assert run(proj, "--fork").stdout == block("claude-opus-5-5")


def test_since_the_newest_sync_the_fork_holds_not_the_last_tag(tmp_path, proj, monkeypatch):
    # A docs-only sync after v1, by hand, which Start9 merged: its agent is
    # theirs already. Counting from v1, the last tag, or from the oldest sync
    # they hold, would name it again.
    commit(proj, "startos/README.md", "docs only", SONNET)
    docs_sync = git(proj, "rev-parse", "HEAD").strip()
    commit(proj, "startos/a.ts", "sent", OPUS)
    monkeypatch.setenv("START9_FORK", "Start9-Community/BTCTX-StartOS")
    monkeypatch.setenv("START9_BRANCH", "main")
    monkeypatch.setenv("FORK_URL", str(fork_holding(tmp_path, proj, "v1", docs_sync)))
    assert run(proj).stdout == block("claude-opus-5-5")
    other = tmp_path / "other"
    other.mkdir()
    monkeypatch.setenv("FORK_URL", str(fork_holding(other, proj, docs_sync, "v1")))
    assert run(proj).stdout == block("claude-opus-5-5")  # the newest, whatever order they hold them in


def test_the_fork_alone_is_not_enough(proj, monkeypatch):
    monkeypatch.setenv("START9_FORK", "Start9-Community/BTCTX-StartOS")
    monkeypatch.delenv("START9_BRANCH", raising=False)
    r = run(proj, "--fork")
    assert r.returncode != 0 and r.stdout == ""


RELEASE = Path(__file__).resolve().parents[2] / ".github" / "workflows" / "release.yml"
FAKE_GH = """#!/bin/sh
case "$1 $2" in
  "pr list") [ -z "$FAKE_LIST_FAILS" ] || { echo "gh: HTTP 502" >&2; exit 1; }; printf '%s' "$FAKE_OPEN" ;;
  "pr view") printf '%s' "$FAKE_BODY" ;;
  "issue create")
    n=$(ls "$ISSUES"/*.md 2>/dev/null | wc -l | tr -d ' ')
    cp body.md "$ISSUES/$n.md"
    printf '%s\n' "$@" > "$ISSUES/$n.args"
    echo "https://github.com/DigiMonk73/BTCTX-MCP/issues/$((n + 1))"
    ;;
  *) echo "unexpected: gh $*" >&2; exit 2 ;;
esac
"""


def mirror_step():
    """release.yml's mirror step, from finding the fork to the issue."""
    text = RELEASE.read_text()
    start = text.index('          FORK_INFO="$(scripts/start9-pull.sh --fork)"')
    end = text.index("\n", text.index('echo "::warning::Open the pull request to $FORK'))
    return "\n".join(line[10:] for line in text[start:end].split("\n"))


@pytest.fixture
def release(tmp_path, proj, monkeypatch):
    """Run the step on proj's tag v2, Start9's fork holding v1."""
    commit(proj, "startos/a.ts", "in v2", OPUS)
    git(proj, "tag", "v2")
    (proj / "scripts" / "start9-pull.sh").write_text('#!/bin/sh\necho "Start9-Community/BTCTX-StartOS main"\n')
    (proj / "scripts" / "start9-pull.sh").chmod(0o755)
    (proj / "step.sh").write_text(mirror_step())
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    (bin_dir / "gh").write_text(FAKE_GH)
    (bin_dir / "gh").chmod(0o755)
    issues = tmp_path / "issues"
    issues.mkdir()
    for var in ("START9_FORK", "START9_BRANCH", "FAKE_OPEN", "FAKE_BODY", "FAKE_LIST_FAILS"):
        monkeypatch.delenv(var, raising=False)
    monkeypatch.setenv("PATH", f"{bin_dir}{os.pathsep}{os.environ['PATH']}")
    monkeypatch.setenv("ISSUES", str(issues))
    monkeypatch.setenv("FORK_URL", str(fork_holding(tmp_path, proj, "v1")))
    monkeypatch.setenv("TAG", "v2")
    monkeypatch.setenv("GITHUB_REPOSITORY", "DigiMonk73/BTCTX-MCP")

    def step():
        r = subprocess.run(["bash", "-e", "step.sh"], cwd=proj, capture_output=True, text=True)
        return r, [path.read_text() for path in sorted(issues.glob("*.md"))]

    step.args = lambda: [path.read_text() for path in sorted(issues.glob("*.args"))]
    return step


def fenced(*agents):
    """The agent lines as an issue gives them: one block to copy."""
    return "```\n" + blocks(*agents) + "```"


def test_the_send_issue_gives_the_agent_lines(release):
    r, issues = release()
    assert r.returncode == 0, r.stderr
    assert len(issues) == 1 and "Click **Create pull request**" in issues[0]
    assert fenced(block("claude-opus-5-5")) in issues[0]
    assert "then the agent lines below, each on a line of its own" in issues[0]
    assert "by hand" not in issues[0]


def test_the_send_issue_gives_every_agents_lines(release, proj):
    commit(proj, "startos/a.ts", "harder", SONNET, "Agent-Effort: xhigh")
    git(proj, "tag", "-f", "v2")
    r, issues = release()
    assert r.returncode == 0, r.stderr
    assert fenced(block("claude-opus-5-5"), block("claude-sonnet-5-5", effort="xhigh")) in issues[0]


def test_a_release_no_agent_wrote_asks_for_no_lines(release, tmp_path, proj, monkeypatch):
    other = tmp_path / "other"
    other.mkdir()
    monkeypatch.setenv("FORK_URL", str(fork_holding(other, proj, "v2")))  # Start9 has the agent's commit already
    commit(proj, "startos/a.ts", "by hand")
    git(proj, "tag", "-f", "v2")
    r, issues = release()
    assert r.returncode == 0, r.stderr
    assert len(issues) == 1 and "```" not in issues[0] and "agent lines" not in issues[0]


def _assert_no_start9_pr_backlink(text: str) -> None:
    """Nothing in text may trigger a GitHub backlink on Start9's PR (#1129, #1177):
    no owner/repo#N, no #N or GH-N autolink, no /pull/N or /issues/N, and no URL.
    Forbidding every URL and hash/GH- number here is deliberate so the open-PR
    notice, issue body and gh issue create arguments stay plain text (note: if
    scripts/start9-models.sh fails to fetch an HTTPS FORK_URL, git's fetch error
    in $CHECK would echo that .git repo URL rather than a PR/issue link)."""
    assert not re.search(r"(?:#|\bGH-)\d+", text, re.I), text
    assert not re.search(r"/(?:pull|issues)/\d+", text), text
    assert not re.search(r"https?://", text, re.I), text
    assert "github.com" not in text.lower(), text


def _assert_open_pr_plain_text(r, issues, release) -> None:
    """Every output of the open-PR branch (workflow :: annotations, issue body,
    and expanded gh issue create argv/target/title) stays plain text with no
    Start9 PR backlink; non-annotation stdout is only gh issue create's URL."""
    annotations = [line for line in r.stdout.splitlines() if line.startswith("::")]
    other_stdout = [line for line in r.stdout.splitlines() if line and not line.startswith("::")]
    assert any(line.startswith("::notice::") for line in annotations), annotations
    for line in annotations:
        _assert_no_start9_pr_backlink(line)
    assert len(other_stdout) == len(issues), other_stdout
    for line in other_stdout:
        assert re.fullmatch(r"https://github\.com/DigiMonk73/BTCTX-MCP/issues/\d+", line), line
    for body in issues:
        _assert_no_start9_pr_backlink(body)
    args_list = release.args()
    assert len(args_list) == len(issues)
    for args_text in args_list:
        _assert_no_start9_pr_backlink(args_text)
        lines = args_text.splitlines()
        assert "-R" in lines and lines[lines.index("-R") + 1] == "DigiMonk73/BTCTX-MCP", lines
        assert "--title" in lines
        assert lines[lines.index("--title") + 1] == "v2 to Start9: the agent lines on the pull request"


def test_an_open_pull_request_gets_every_agents_lines(release, monkeypatch):
    monkeypatch.setenv("FAKE_OPEN", "12")
    monkeypatch.setenv("FAKE_BODY", "Notes\r\n\r\n" + block("claude-opus-4-6").replace("\n", "\r\n"))
    r, issues = release()
    assert r.returncode == 0, r.stderr
    assert len(issues) == 1
    assert fenced(block("claude-opus-4-6"), block("claude-opus-5-5")) in issues[0]  # its own first, then the new
    assert "pull request 12 on Start9's fork (Start9-Community/BTCTX-StartOS)" in issues[0]
    _assert_open_pr_plain_text(r, issues, release)


def test_an_open_pull_request_issue_and_notice_are_plain_text_with_no_backlink(release, monkeypatch):
    """#1129: an open PR on Start9's fork is named in plain text only, with no
    owner/repo#N, #N, or PR URL (a bare URL also leaves a GitHub backlink)."""
    monkeypatch.setenv("FAKE_OPEN", "12")
    monkeypatch.setenv("FAKE_BODY", "Notes\n")
    r, issues = release()
    assert r.returncode == 0, r.stderr
    assert len(issues) == 1
    assert "Our pull request 12 on Start9's fork (Start9-Community/BTCTX-StartOS) now carries v2 too." in issues[0]
    assert (
        "1. Open pull request 12 on Start9's fork (Start9-Community/BTCTX-StartOS, under its **Pull requests** tab), "
        "signed in to GitHub, and edit its description"
    ) in issues[0]
    assert (
        "::notice::Our pull request 12 on Start9's fork (Start9-Community/BTCTX-StartOS) "
        "is still open; it now carries v2 too."
    ) in r.stdout
    _assert_open_pr_plain_text(r, issues, release)


def test_an_open_pull_request_notice_leaves_no_backlink_even_when_no_issue_opens(release, monkeypatch):
    monkeypatch.setenv("FAKE_OPEN", "12")
    monkeypatch.setenv("FAKE_BODY", "Notes\n\n" + block("claude-opus-5-5"))
    r, issues = release()
    assert r.returncode == 0, r.stderr
    assert issues == []
    assert (
        "::notice::Our pull request 12 on Start9's fork (Start9-Community/BTCTX-StartOS) "
        "is still open; it now carries v2 too."
    ) in r.stdout
    _assert_open_pr_plain_text(r, issues, release)


def test_an_open_pull_request_with_only_the_old_model_line_gets_the_three(release, monkeypatch):
    # Until 2026-12-02 Start9 asked for one line, `model: <id>`.
    monkeypatch.setenv("FAKE_OPEN", "12")
    monkeypatch.setenv("FAKE_BODY", "Notes\n\nmodel: claude-opus-5-5\n")
    r, issues = release()
    assert r.returncode == 0, r.stderr
    assert len(issues) == 1 and fenced(block("claude-opus-5-5")) in issues[0]
    assert "in place of the ones it has for these agents" in issues[0]
    assert "An agent you added there by hand that isn't below stays." in issues[0]
    _assert_open_pr_plain_text(r, issues, release)


@pytest.mark.parametrize("lines", [
    block("claude-opus-5-5"),
    "  `harness: claude-code`\n  `model:claude-opus-5-5`\n  `effort: high`\n",
    block("claude-opus-4-6") + "\n" + block("claude-opus-5-5"),
])
def test_an_open_pull_request_that_names_them_gets_no_issue(release, monkeypatch, lines):
    monkeypatch.setenv("FAKE_OPEN", "12")
    monkeypatch.setenv("FAKE_BODY", f"Notes\n\n{lines}")
    r, issues = release()
    assert r.returncode == 0, r.stderr
    assert issues == []


def test_a_failed_lookup_stops_rather_than_send_a_second_pull_request(release, monkeypatch):
    monkeypatch.setenv("FAKE_LIST_FAILS", "1")
    r, issues = release()
    assert r.returncode != 0
    assert issues == []


def test_a_co_author_left_out_reaches_the_owner(release, proj):
    commit(proj, "startos/a.ts", "paired", "Cursor <cursoragent@cursor.com>")
    git(proj, "tag", "-f", "v2")
    r, issues = release()
    assert r.returncode == 0, r.stderr
    assert "by hand" in issues[0] and "Cursor <cursoragent@cursor.com>" in issues[0]
    assert "::warning::" in r.stdout


def test_a_co_author_left_out_reaches_the_owner_of_an_open_pull_request_too(release, proj, monkeypatch):
    commit(proj, "startos/a.ts", "paired", "Cursor <cursoragent@cursor.com>")
    git(proj, "tag", "-f", "v2")
    monkeypatch.setenv("FAKE_OPEN", "12")
    monkeypatch.setenv("FAKE_BODY", "Notes\n\n" + block("claude-opus-5-5"))
    r, issues = release()
    assert r.returncode == 0, r.stderr
    assert len(issues) == 1 and "by hand" in issues[0] and "Cursor <cursoragent@cursor.com>" in issues[0]
    _assert_open_pr_plain_text(r, issues, release)


def test_an_open_pull_request_naming_no_agent_is_told_what_lines_to_give(release, tmp_path, proj, monkeypatch):
    other = tmp_path / "other"
    other.mkdir()
    monkeypatch.setenv("FORK_URL", str(fork_holding(other, proj, "v2")))  # Start9 has the agent's commit already
    commit(proj, "startos/a.ts", "paired", "Cursor <cursoragent@cursor.com>")
    git(proj, "tag", "-f", "v2")
    monkeypatch.setenv("FAKE_OPEN", "12")
    monkeypatch.setenv("FAKE_BODY", "Notes\n")
    r, issues = release()
    assert r.returncode == 0, r.stderr
    assert len(issues) == 1 and "```" not in issues[0]
    assert "Give it three lines for each AI agent" in issues[0] and "Cursor <cursoragent@cursor.com>" in issues[0]
    _assert_open_pr_plain_text(r, issues, release)


@pytest.mark.parametrize("script, said", [
    (None, "can't fetch"),                                              # Start9's fork can't be fetched
    ("#!/bin/sh\nexit 3\n", ""),                                        # fails without a word
    ("#!/bin/sh\nprintf 'harness: a\\nmodel: b\\neffort: c\\n'\nprintf 'cut short' >&2\nexit 3\n", "cut short it stopped"),
])
def test_a_script_that_fails_still_opens_the_issue_and_says_so(release, proj, monkeypatch, script, said):
    # The mirror is pushed by then: the owner must still get the link, and
    # be told the lines are theirs to work out. Lines printed before it
    # failed are no answer.
    if script:
        (proj / "scripts" / "start9-models.sh").write_text(script)
    else:
        monkeypatch.setenv("FORK_URL", str(proj / "no-such-fork"))
    r, issues = release()
    assert r.returncode == 0, r.stderr
    assert len(issues) == 1 and "Click **Create pull request**" in issues[0]
    assert "by hand" in issues[0] and "```" not in issues[0]
    assert said in issues[0] and "it stopped before it could print the agent lines" in issues[0]


@pytest.mark.parametrize("bad", [
    "See Start9-Community/BTCTX-StartOS#12",
    "See #12",
    "See GH-12",
    "See gh-12",
    "https://github.com/Start9-Community/BTCTX-StartOS/pull/12",
    "https://redirect.github.com/Start9-Community/BTCTX-StartOS/issues/12",
])
def test_no_start9_pr_backlink_helper_catches_every_autolink_shape(bad):
    with pytest.raises(AssertionError):
        _assert_no_start9_pr_backlink(bad)
    _assert_no_start9_pr_backlink("pull request 12 on Start9's fork (Start9-Community/BTCTX-StartOS)")
