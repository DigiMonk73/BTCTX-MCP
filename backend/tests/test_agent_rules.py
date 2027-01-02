"""
One rules file for every AI (AGENTS.md, "Working through GitHub"): AGENTS.md at
the repository root, which other AI tools read, and CLAUDE.md only importing
it, so the two can never drift apart. startos/ has the same pair, checked by
test_startos_conformance.py.
"""

import re
import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]


def section(text: str, heading: str) -> str:
    """A `## heading`'s part of a doc, up to the next `## `."""
    return text.split(f"\n## {heading}\n", 1)[1].split("\n## ", 1)[0]


def test_claude_md_only_points_to_agents_md():
    assert (ROOT / "AGENTS.md").is_file()
    assert (ROOT / "CLAUDE.md").read_text().strip() == "@AGENTS.md"


# The short AGENTS.md (#903): every session loads it, so it stays small, and
# its map leads each section it used to hold to the file that holds it now.
# 12.5 KB since 2026-12-04: the rule that nobody quotes the owner has to be
# where every session loads it (the owner's decision that day).
AGENTS_LIMIT = 12 * 1024 + 512
MOVED = {
    "docs/ARCHITECTURE.md": ("What this is", "Data model", "Key files"),
    "docs/TAX-INVARIANTS.md": ("Tax invariants",),
    "docs/SECURITY-RULES.md": ("Security rules",),
    "docs/TESTING.md": ("Testing",),
    "docs/RELEASING.md": ("Releasing",),
    "docs/START9.md": ("Start9",),
    "docs/BIG-WORK.md": ("Big work",),
    "docs/HOW-CHANGES-FLOW.md": ("Who does what", "Branches", "Pull requests", "Working through GitHub",
                                 "Bugs and security", "Starting a session", "Ending a session"),
}
FIGURES_RULE = (
    "## Reviews",
    "**The figures rule.**",
    "- **No figure moves**",
    "- **A figure moves on purpose**",
    "- **A figure moves that nobody meant to move**",
    "the owner gets a plain-words before-and-after",
)


def agents_md() -> str:
    return (ROOT / "AGENTS.md").read_text()


def test_agents_md_stays_short():
    assert len(agents_md().encode()) < AGENTS_LIMIT, "move the new part to the docs/ file its map names"


def test_the_figures_rule_and_whats_at_stake_stay_in_agents_md():
    text = agents_md()
    for words in FIGURES_RULE + ("## What's at stake", "## Before you change…"):
        assert words in text, words


def test_the_map_names_every_moved_section_and_its_file():
    text = agents_md()
    table = text.split("**Where the rest of this file went**", 1)[1].split("\n## ", 1)[0]
    for path, headings in MOVED.items():
        assert (ROOT / path).is_file(), path
        rows = [row for row in table.splitlines() if f"`{path}`" in row]
        assert rows, f"the map doesn't name {path}"
        moved = (ROOT / path).read_text()
        for heading in headings:
            assert any(f'"{heading}' in row for row in rows), f"{heading} -> {path}"
            assert f"\n## {heading}" in moved, f"{path} has no section {heading}"


def test_the_tax_paths_point_to_the_invariants_first():
    first = agents_md().split("## Before you change…\n", 1)[1].lstrip().split("\n- ", 1)[0]
    for words in ("Tax figures, login, the database", "backend/services/", "backend/migrations/",
                  "testdata/", "docs/TAX-INVARIANTS.md", "docs/SECURITY-RULES.md", '"Reviews"'):
        assert words in first, words


def test_a_path_scoped_rule_names_the_invariants_for_the_tax_paths():
    """Claude Code loads a .claude/rules/ file with `paths:` when a session
    reads or edits a matching file (code.claude.com/docs/en/memory.md)."""
    rule = (ROOT / ".claude/rules/tax-and-security.md").read_text()
    front, body = rule.split("---\n", 2)[1:]
    assert front.startswith("paths:\n")
    for glob in ("backend/services/**/*", "backend/migrations/**/*", "backend/assets/**/*", "testdata/**/*",
                 "backend/*.py", "mcp_server/btctx_mcp/**/*", "Dockerfile"):
        assert f'  - "{glob}"' in front, glob
    for words in ("docs/TAX-INVARIANTS.md", "docs/SECURITY-RULES.md", '"Reviews"'):
        assert words in body, words


# The maintenance lead (the owner, 2026-11-04, #869): a lead starts from
# docs/MAINTENANCE-LEAD.md and #869's kickoff. Since 2026-11-09 the work runs
# in lanes, and since 2026-12-02 (the owner) in a Claude project: one umbrella
# issue per release whose body is the board, a thread for each lane on its
# "go", the lead on Fable 5.2 and each thread on the model and the effort of
# its work's tier (three tiers, approved by the owner on 2026-12-04), and the
# Mac mini for what only it can do.
LEAD = "docs/MAINTENANCE-LEAD.md"


def test_the_maintenance_leads_job_has_its_own_doc():
    text = " ".join((ROOT / LEAD).read_text().split())
    for words in ("## Starting as lead", "## One umbrella issue per release", "its body is the board",
                  "| **Updates** |", "| **StartOS** |", "| **Fix** |", "| **Release** |",
                  'When the owner says "start the cycle"', "### Who gives a \"go\"", "### The lane brief", "### Which model",
                  "The lead runs on Fable 5.2 at high effort",
                  "Approved by the owner, 2026-12-04 6:06 AM Central, in the project chat: the lead picks the model and the effort",
                  "| tax figures, the IRS forms, the database, `startos/`, security or a release step; and every review of those | Fable 5.2 at high effort |",
                  "| any other change to the app; hard debugging | Fable 5.2 at its default effort |",
                  "| reading, triage, GitHub housekeeping, docs, tooling with no app change | Opus 5.5 (or a later Opus release) at its default effort |",
                  "moves up a tier when its work needs it, never down",
                  "so is the StartOS lane when it changes `startos/`",
                  "A routine version update is third-tier work", "whose whole change is a version pin or a lock",
                  "A review never runs below the tier of the work it reviews",
                  "second-tier work is reviewed on Fable 5.2 at its default effort",
                  "A thread at any effort but high says so on its commits",
                  "A `tax-figures` review runs on Fable 5.2, or waits for it", "### Usage", "above 85%", "above 92%",
                  "### The lead's own check", "## The Mac mini", "## Same-day security fixes",
                  "Never a lane item", "Between cycles", "One at a time",
                  "before anything is pushed", "Never turn on auto-merge", "About an hour after each",
                  "nothing here loosens them",
                  "says why in one line",
                  "Never a Sonnet or a Haiku", "### Who talks to whom", "recorded by the lead", "never quoted on GitHub",
                  "`Approved by the owner, <date> <time> Central, in the project chat`", "## Releases",
                  "go out as soon as the IRS publishes", "without calling it a freeze", "three rounds in a row",
                  "## What always needs the owner", "## At each release", "## The switch after 2.0.4",
                  "Maintained by Antigravity, reviewed by Grok Bot", "The lead runs them itself, never a lane",
                  "The last 5%", "never a \"go\" that the usage left can't finish", "**The owner's word**",
                  "Waiting is the default", "the owner's list wins",
                  "## How we post on GitHub", "— Claude (maintenance lead)", "BitcoinTX vX.Y.Z", "the agent lines that",
                  "## Rollback points", "Protect release tags", "pin/<next version>-before-<N>",
                  "A project thread can't take it", "the pin is pushed from the Mac mini",
                  "Kickoff prompt for the lead session", '"ready: #N"', 'AGENTS.md`\'s "Reviews"'):
        assert words in text, words
    # GitHub refuses a project thread the creation of a tag (#1139's pin, 2026-12-04):
    # the command the guide once gave for it must not come back.
    assert "-f ref=refs/tags/pin" not in text


def test_the_map_names_the_maintenance_lead():
    table = agents_md().split("**Where the rest of this file went**", 1)[1].split("\n## ", 1)[0]
    assert f"`{LEAD}`" in table


def test_releasing_ends_with_the_leads_brief():
    steps = (ROOT / "docs/RELEASING.md").read_text().split("\n## Releasing\n", 1)[1]
    numbered = [line for line in steps.splitlines() if line[:1].isdigit() and ". " in line[:4]]
    last = steps.split(numbered[-1], 1)[1].split("\n\n", 1)[0]
    assert "Bring the lead's brief up to date" in numbered[-1], numbered[-1]
    step = " ".join((numbered[-1] + last).split())  # the words, whatever the line breaks
    for words in ("#41", "Kickoff prompt for the lead session", "umbrella issue", f"`{LEAD}`",
                  '"At each release"'):
        assert words in step, words


# Nobody quotes the owner on GitHub (the owner, 2026-12-04): an approval or a
# decision is recorded by its date, time and place and, in the writer's own
# words, what was decided. The rule sits where every AI session loads it, and
# the docs, the comments in code and the instruction files keep it themselves.
# Three shapes a quotation of the owner takes: after a citation ("the owner,
# 2026-10-17: "), after the possessive, and after a verb of saying.
GATE_WORDS = r"(?:merge|release|start the cycle)[\"”]"  # terms of the workflow, never somebody's sentence
A_SETTING = r"Don't warn for fixes[\"”]"  # the app's own: its owner is whoever runs it
QUOTES_THE_OWNER = re.compile("|".join((
    r"(?:\b[Tt]he owner|\([Oo]wner(?:'s \w+)?|\bOwner)(?:,? \d{4}-\d\d-\d\d)?(?:, [^:().]{0,120})?: [\"“']",
    rf"\b[Oo]wner's [\"“](?!{GATE_WORDS}|{A_SETTING})",
    rf"\b[Oo]wner (?:said|says|wrote|writes|answered|replied),?:? [\"“](?!{GATE_WORDS})",
    r"\b[Oo]wner's (?:own )?words\)?:? [\"“]",
)))
# History, kept as written, and this file's made-up examples.
KEEP_THEIR_WORDS = ("docs/archive/", "docs/spec/", "backend/tests/test_agent_rules.py")
TEXT = (".md", ".py", ".sh", ".ts", ".tsx", ".mjs", ".yml", ".yaml", ".toml", ".css", ".spec", ".in")
NAMED = ("Dockerfile", "Makefile")


def as_one_line(text: str) -> str:
    """A doc's or a comment's words on one line, without the comment marks a new line starts with."""
    return " ".join(re.sub(r"\n\s*(?:#|//|\*)\s?", "\n", text).split())


def test_every_ai_is_told_never_to_quote_the_owner():
    short = " ".join(section(agents_md(), "Public, and on GitHub").split())
    for words in ("Never quote the owner's own words on GitHub", "an approval or a decision",
                  "`Approved by the owner, <date> <time> Central, in the project chat` (or where it was given)",
                  "in your own words", "docs/HOW-CHANGES-FLOW.md"):
        assert words in short, words
    full = " ".join(section((ROOT / "docs/HOW-CHANGES-FLOW.md").read_text(), "Working through GitHub").split())
    for words in ("The owner's own words are never quoted in it", "an instruction file such as `AGENTS.md`",
                  "`Approved by the owner, <date> <time> Central, in the project chat`",
                  "a Claude Code session on any computer", "is a term, not a quotation"):
        assert words in full, words
    assert "Nobody quotes the owner on GitHub" in (ROOT / "docs/GROK-REVIEW.md").read_text()
    assert "quote the owner nowhere either" in " ".join((ROOT / LEAD).read_text().split())


def test_nothing_quotes_the_owner():
    tracked = subprocess.run(["git", "ls-files"], cwd=ROOT, capture_output=True, text=True, check=True).stdout.splitlines()
    found = []
    for path in tracked:
        if not (path.endswith(TEXT) or Path(path).name in NAMED) or path.startswith(KEEP_THEIR_WORDS):
            continue
        text = (ROOT / path).read_text(encoding="utf-8", errors="replace")
        if path == "docs/CHANGELOG.md":  # the released entries keep their words
            text = text.split("\n## [", 2)[1]
        found += [f"{path}: {match.group(0)}" for match in QUOTES_THE_OWNER.finditer(as_one_line(text))]
    assert found == [], found


@pytest.mark.parametrize("quoted", [
    'the lead runs it (the owner, 2026-10-17: "a made-up sentence")',
    '# The owner, 2026-10-24: "a made-up\n# sentence over two lines"',
    'retired on 2026-11-04 (the owner: "a made-up go-ahead")',
    'a reminder (owner\'s request, 2026-09-29: "made up")',
    'the same suite twice (owner, 2026-10-13: "made up")',
    'the owner, 2026-12-02, approving a change: “made up”',
    'the owner, 2026-12-02, approving "a made-up change": "made up"',
    "the owner, 2026-12-02: 'made up'",
    'the price of noon (#1, the owner\'s "Yes, made up", 2026-12-01)',
    'now can\'t: the owner\'s "made up".',
    'the owner said "made up", so the lane went on',
    'The owner wrote: "made up"',
    'Bitcoin amounts only (the owner\'s words): "made up"',
    'in the owner\'s own words: "made up"',
])
def test_the_check_finds_a_quotation_of_the_owner(quoted):
    assert QUOTES_THE_OWNER.search(as_one_line(quoted)), quoted


@pytest.mark.parametrize("fine", [
    "(the owner, 2026-11-14: the time between releases may grow)",
    'then the owner\'s "merge" in chat',
    'published from `2.0` with the owner\'s "release" (section 2b)',
    'When the owner says "start the cycle", the lead opens the umbrella',
    'one would make never ask (the owner\'s "Don\'t warn for fixes")',
    "Approved by the owner, 2026-12-04 1:48 PM Central, in the project chat: the three texts of the pull request",
    "unless the owner said Yes to downloading them without Tor",
])
def test_the_check_leaves_a_citation_in_our_words_alone(fine):
    assert not QUOTES_THE_OWNER.search(as_one_line(fine)), fine


# The owner's 2026-12-04 decision (#924) and 2026-12-22 decision (#1203):
# throwaway BitcoinTX test logins/AI keys on the StartOS test VM and, on the
# Mac mini, a throwaway StartOS password managed by the agent running the VM
# tests for the local StartOS test VMs on the Mac mini (kept in a locked local
# folder outside every repository; never changing what review agents do) are
# allowed; the owner's own StartOS server, any VM with real data, real
# passwords (Mac app, live StartOS node, GitHub, exchanges), real ledgers,
# real backups, storing VM passwords in a repository, and posting any VM
# name, address, password or key on GitHub remain strictly forbidden, and a
# session's own safety rules still apply.
def test_agent_tests_records_the_vm_test_login_rule():
    guide = (ROOT / "docs/AGENT-TESTS.md").read_text()
    by_hand = " ".join(section(guide, "What stays by hand").split())
    block = by_hand.split("**Test logins and AI keys on the test VM** (#924; local test-VM StartOS passwords: #1203).", 1)[1]
    header, rest = block.split("- **Allowed:**", 1)
    allowed, rest = rest.split("- **Still strictly forbidden:**", 1)
    refused, own_rules = rest.split("- **A session's own safety rules still apply.**", 1)

    assert "Approved by the owner, 2026-12-04 6:23 AM Central, in chat with 2.0.4's lead" in header
    assert "approved by the owner, 2026-12-22 8:42 PM Central, in the project chat" in header
    for words in (
        "a session may send BitcoinTX's own test login",
        "the AI key that install generates to the StartOS test VM, by script or on BitcoinTX's own pages there",
        "the agent running the VM tests on the Mac mini may set, keep and read its own throwaway StartOS password for the local StartOS test VMs on the Mac mini, stored only in a locked local folder outside every repository",
        "run StartOS backup and restore there with `start-cli`",
        "This permission is only for the agent running the VM tests on the Mac mini: it does not change what review agents do.",
        "Test values only",
        "never repeated in an issue, a pull request, chat, a commit or the report",
        "the report says a value was shown, never the value itself",
        "the script route's session cookie counts as a test value too",
    ):
        assert words in allowed, words
    assert not re.search(r"\breal\b", allowed.lower())
    assert "live StartOS" not in allowed
    assert "maintenance and review agents" not in allowed
    assert "—" not in by_hand

    for words in (
        "it never covers the owner's own StartOS server or any VM with real data",
        "the owner's real passwords, anywhere",
        "live StartOS node",
        "GitHub, exchanges",
        "any real ledger or real backup on a test VM",
        "storing any VM password inside a repository",
        "posting any VM name, address, password or key on GitHub, in a commit or in a report",
        "Outside the local StartOS test VMs on the Mac mini, whoever set up the VM still types its StartOS password by hand.",
    ):
        assert words in refused and words not in allowed, words

    for words in (
        "sends the test login by script instead",
        "setting the tax timezone after INS-5",
        "runs that step on `127.0.0.1` as 2.0.4 did, and says which in the report",
        "if its rules stop it from reading or using a test-VM StartOS password, whoever set up the VM types it by hand or the step is recorded BLOCKED.",
        "Whatever the session did not see through StartOS's proxy is recorded BLOCKED on the VM (rules 2 and 3), never PASS.",
    ):
        assert words in own_rules, words

    sec = " ".join(guide.split("\n### SEC: the live install from outside\n", 1)[1].split("\n- **SEC-1**", 1)[0].split())
    for words in (
        "Test logins and test AI keys on the VM are allowed",
        "2026-12-04 6:23 AM Central",
        "SEC-1 to SEC-7b and SEC-9 on the VM with the test install's own throwaway login",
        "SEC-8 runs in `scripts/gate/pages.py` on `127.0.0.1`",
        "the `AI` track above verifies the test AI key through the proxy",
        "Test values only",
        "never repeated in an issue, a pull request, chat or the report",
        "every limit in **Test logins and AI keys on the test VM**",
        "If a session's own safety rules stop it from sending a test login to a host off the Mac, "
        "it runs the affected step on `127.0.0.1` against the candidate's Docker image as 2.0.4 did, "
        "and says which in the report",
        "is recorded BLOCKED on the VM (rules 2 and 3), never PASS.",
    ):
        assert words in sec, words
    assert "Left out on the VM, BLOCKED" not in sec


def test_agent_tests_vm_signin_and_timezone_step():
    guide = (ROOT / "docs/AGENT-TESTS.md").read_text()
    ledger = " ".join(guide.split("\n### The golden ledger\n", 1)[1].split("\n## ", 1)[0].split())
    on_vm, signin = ledger.split("To sign the VM's browser in for its other pages", 1)

    for words in (
        "**On the VM**, those seven steps aren't walked there",
        "run on the VM using BitcoinTX's own throwaway test login and test AI key (**Test logins and AI keys on the test VM**",
    ):
        assert words in on_vm, words

    for words in (
        "a session may use BitcoinTX's own throwaway test login (INS-3's, then LCK-2's) on BitcoinTX's own login page on the VM",
        "If a session's own safety rules stop it from typing a password into a page not on the Mac itself, it uses the script route instead",
        "a session whose browser can't take the cookie says so before the run (rule 8), and those VM browser steps are recorded BLOCKED (rule 3), never left waiting.",
        "After INS-5, only the login page's submit sets the tax timezone on an empty ledger",
        "`curl --cacert ca.crt -s -b jar -X POST $API/settings/tax-timezone/fill -H 'Content-Type: application/json' -d '{\"timezone\":\"America/New_York\"}'`",
        'expecting `"filled":true` (at this first sign-in only; sent again later on this install it answers `"filled":false` and changes nothing)',
        'Settings, **Account** reads "Current: America/New_York" before GLD-1',
        "throwaway test-VM passwords only (for the agent running the VM tests on the local StartOS test VMs on the Mac mini, kept in a locked local folder outside every repository, #1203; this does not change what review agents do)",
        "never the owner's own StartOS server, any VM with real data, the owner's real passwords (Mac app, live StartOS node, GitHub or exchanges)",
        "a real ledger or real backup on a test VM",
        "any VM name, address, password or key on GitHub",
    ):
        assert words in signin, words
    assert "127.0.0.1" not in signin

    auth3 = " ".join(guide.split("\n- **AUTH-3**", 1)[1].split("\n- **", 1)[0].split())
    assert (
        'On the VM: the check in [The golden ledger](#the-golden-ledger), "To sign the VM\'s browser in", '
        "stands in for this, recorded under AUTH-3, beside the script's result."
    ) in auth3

    for step_id in ("INS-3", "LCK-2"):
        tail = guide.split(f"\n- **{step_id}**", 1)[1]
        step = " ".join(re.split(r"\n(?:- \*\*|#{2,3} )", tail, maxsplit=1)[0].split())
        assert "for the session's own use, never in the report" in step, step_id


def test_agent_tests_has_no_stale_924_open_question_or_vm_ban():
    guide = " ".join((ROOT / "docs/AGENT-TESTS.md").read_text().split()).lower()
    for stale in (
        "#924's open question",
        "an agent types a test login only into a page on its own computer",
        "never on the vm's `.local` address",
        "own computer, never the vm's",
        "until it is, ask the lead which way a run goes",
        "left out on the vm, blocked",
        "an agent never stores it",
        "never startos's own sign-in",
        "never the vm's startos password",
        "once the owner has run `start-cli -h $url auth login`",
        "maintenance and review agents",
    ):
        assert stale not in guide, stale

    machine = " ".join(
        (ROOT / "docs/AGENT-TESTS.md").read_text()
        .split("\n### The machine\n", 1)[1]
        .split("\n### ", 1)[0]
        .split()
    )
    assert "the agent running the VM tests may read its own throwaway test password from a locked local folder outside every repository (#1203; this does not change what review agents do)" in machine
    assert "the agent running the VM tests on the Mac mini using its own throwaway StartOS password kept in a locked local folder outside every repository, #1203" in machine


def test_docs_state_the_no_outside_backlink_rule():
    # #1177 / #1183: the rule against leaving GitHub "mentioned this" backlinks
    # on outside repositories' issues and pull requests lives in AGENTS.md and
    # the docs every session reads, not only in #41.
    public_gh = " ".join(section(agents_md(), "Public, and on GitHub").split())
    for words in (
        "Never leave a backlink or `@`-mention on an outside repository",
        "plain words, a code span or `redirect.github.com`",
        "`docs/START9.md`",
    ):
        assert words in public_gh, words

    start9 = " ".join(section((ROOT / "docs/START9.md").read_text(), "Start9").split())
    for words in (
        "Never leave a backlink on an outside repository's issue or pull request",
        "`owner/repo#N`, `#N`, `GH-N`, or a direct `github.com` link",
        'GitHub posts a "mentioned this" line on their thread (or links to the wrong issue here)',
        "pull request 14 on Start9's fork",
        "inside a code span",
        "`redirect.github.com`",
    ):
        assert words in start9, words

    releasing = " ".join(section((ROOT / "docs/RELEASING.md").read_text(), "Releasing").split())
    for words in (
        "Any issue or notice we write about an open pull request on Start9's fork names it in plain words only",
        "never `owner/repo#N`, `#N`, `GH-N`, or a direct pull-request URL",
        "so GitHub leaves no backlink on Start9's thread and never links to the wrong issue here",
        "`docs/START9.md`",
    ):
        assert words in releasing, words

    flow = (ROOT / "docs/HOW-CHANGES-FLOW.md").read_text()
    gh = " ".join(section(flow, "Working through GitHub").split())
    for words in (
        "Never leave a backlink on an outside repository's issue or pull request",
        "`owner/repo#N`, `#N`, `GH-N`, or a direct `github.com` issue/PR URL",
        'GitHub adds a "mentioned this" line on their thread (or links to the wrong issue here)',
        "pull request 14 on Start9's fork",
        "in a code span",
        "`redirect.github.com`",
    ):
        assert words in gh, words

    plain_bugs = " ".join(section(flow, "5. When a bug is found, or an idea arrives").split())
    assert "opens an issue here that links to it" not in plain_bugs
    assert "opens an issue here that names it in plain words" in plain_bugs
    assert "`redirect.github.com`" in plain_bugs

    bugs = " ".join(section(flow, "Bugs and security").split())
    assert "open an issue here that links to it" not in bugs
    assert "open an issue here that names it in plain words" in bugs
    assert "`redirect.github.com`" in bugs


def test_grok_review_guide_systematizes_pr_checks():
    """2.0.5 close-out (#1204): pin the actual post-2.0.5 review rules (not
    only headings) across AGENTS.md, docs/GROK-REVIEW.md,
    docs/MAINTENANCE-LEAD.md, docs/HOW-CHANGES-FLOW.md, docs/RELEASING.md,
    and the pull request template."""
    who = " ".join(section(agents_md(), "Who does what").split())
    reviews = " ".join(section(agents_md(), "Reviews").split())

    # Both new roles in AGENTS.md, and Claude Code only when the owner asks.
    for words in (
        "**Antigravity** is the maintenance lead and developer",
        "**Grok Bot** is the independent second-family reviewer (`docs/GROK-REVIEW.md`): read-only reviews with live proofs; never merges.",
        "Findings are reproduced through the app before acting.",
        "**Claude Code** is on call, never required: it reviews a change, or leads a named piece of work, only when the owner asks",
    ):
        assert words in who, words
    for words in (
        "(Grok Bot per `docs/GROK-REVIEW.md`, plus Claude Code where the owner calls it in)",
        "A new commit cancels an earlier PASS.",
        "The owner keeps Grok Bot's standing rules and sees each report first; `docs/GROK-REVIEW.md` and this section change only with the owner's \"merge\", and any unresolved blocker or should-fix waits for the owner.",
        "database also 1.x backup/restore and owner approval.",
        "| App code | A review, then a re-check of the fixes |",
        "| Tax figures or what the app computes, the database | A review and a re-check, plus `test_seed_ledger.py`, `scripts/independent_figures.py` and `scripts/equivalence_check.py`;",
        "| The StartOS package, releases, review rules, anything sent to Start9 | A review and a re-check; then the owner's \"merge\" in chat",
        "The lead posts each review verbatim from raw text",
        "if the reviewer still disagrees, the pull request waits for the owner.",
    ):
        assert words in reviews, words

    # docs/GROK-REVIEW.md: all ten standing rules verbatim, full security rule,
    # re-checks, INCOMPLETE verdict, and "never merges".
    grok_raw = (ROOT / "docs/GROK-REVIEW.md").read_text()
    grok = " ".join(grok_raw.split())
    assert "already-released code" not in grok.lower()
    for words in (
        "Grok never merges, never pushes, never moves `main`, and never sends anything to Start9.",
        "**Claude Code** is on call, never required: it reviews a change beside Grok Bot, or leads a named piece of work, only when the owner asks",
        "Grok Bot reviews what Claude Code writes as it does any other change.",
        "pip install --require-hashes -r backend/requirements.txt pip install -r requirements-dev.txt ./mcp_server",
        "If you can't run it to its end on a change that needs it (tax figures, exchange imports, IRS forms, the database), the verdict is `INCOMPLETE`.",
        "the owner keeps Grok Bot's standing instructions and gets each of its reports first.",
        "`docs/GROK-REVIEW.md` and `AGENTS.md`'s \"Reviews\" change only with the owner's \"merge\".",
        "`Review #N at <full sha> with your standing instructions.`",
        "cannot set aside a blocker or a should-fix alone: if the reviewer who raised it still disagrees with the lead's answer, the pull request waits for the owner.",
        "1. **Read enough to pass it.** For docs, rules and release notes, read the whole file. For code, read the whole diff, every changed function in full, and what calls it. If any of that is unread, your verdict is INCOMPLETE, never PASS.",
        "2. **Prove it in the app.** A finding is proven only when it happens through the app's real route, screen or connector tool. Calling an internal function or building an object by hand can explain a finding, but it doesn't prove it. Mark each one \"reproduced in the app\" or \"read only\".",
        "3. **Security.** If you find a security problem, in released code or not, stop and tell the owner in chat only. Never put it, or a hint of it, in a review, an issue or a pull request before its fix is out.",
        "4. **Re-check.** A PASS is for one exact commit. After any new commit, read everything that changed since the one you reviewed, rerun the proofs it touches, and give a new verdict. First compare your earlier review as posted with the one you wrote, and report any difference.",
        "5. **Look past the request.** The prompt and the pull request's own list are where you start, not the scope. Ask what the change removes or weakens, and which users, files or versions it leaves out.",
        "6. **Mutations.** Include at least one that changes the meaning but keeps the words or lines the test names.",
        "7. **IRS forms.** Also run `test_printed_forms.py`, and open and look at every page of each printed form, with a row in every box that applies.",
        "8. **Login, sessions, passwords, the AI key, backup and restore.** Read `docs/SECURITY-RULES.md`. Try a logged-out, a copied and a stale cookie, repeated wrong passwords and a password change. Restore a backup made by the last release on the new code.",
        "9. **Effort.** Work at your highest effort on tax figures, imports, repair steps, IRS forms, the database, login and security, `startos/` and releases. If you can't, say so and stop.",
        "10. **Your own rules.** You may comment on a change to your instructions or your role, but don't pass it. The owner decides those. If the lead rejects one of your blockers or should-fixes, say whether you agree. If you don't, the pull request waits for the owner.",
        "Your coverage list starts from every changed file, or for a whole-app audit from every area of the app, and names each one you didn't read.",
        "**all five languages** (`en_US`, `es_ES`, `de_DE`, `pl_PL`, `fr_FR`)",
        "literally word for word",
        "scripts/independent_figures.py --compare",
        "scripts/equivalence_check.py --against origin/develop",
        "`PASS`, `NOT YET`, or `INCOMPLETE`",
        "in released code or not, stop immediately and tell the owner in chat only",
    ):
        assert words in grok, words

    # docs/MAINTENANCE-LEAD.md: exact merge conditions, highest-effort rule for
    # every reviewer, Claude Code on call, and "Who controls the reviewer".
    lead = " ".join((ROOT / LEAD).read_text().split())
    for words in (
        "**Claude Code** is on call, never required: it reviews a change, or leads a named piece of work, only when the owner asks (\"Calling in Claude Code\").",
        "only when all of these are true: the latest PASS of every reviewer the change needs (Grok Bot, and Claude Code where the owner called it in to review) is for that exact head; CI passed on it; every blocker and should-fix is fixed and re-checked, or the reviewer who raised it agrees in writing that it needs no fix; the owner's approval is recorded, before the merge, for anything that moves a tax figure, changes what the app does or touches the database, `startos/`, a release, anything sent to Start9 or the review rules, and for any new batch.",
        "For `startos/`, releases and the review rules that approval is the owner's \"merge\"; for a figure moved on purpose it is their approval of the plain-words before-and-after. A new commit cancels every PASS, a merge of `develop` included.",
        "Grok Bot never passes a change to the review rules: there it reads and comments, its blockers and should-fixes count as always, and the owner's \"merge\" stands in for its PASS.",
        "- a database change, even when no figure moves;",
        "The rule that a tax-figures review runs at the highest level or waits applies to every reviewer, Grok Bot included.",
        "the owner keeps Grok Bot's standing instructions and gets each of its reports first",
        "`Review #N at <full sha> with your standing instructions.`",
    ):
        assert words in lead, words

    # docs/HOW-CHANGES-FLOW.md: role list, signature, one-line review prompt,
    # and app-reproduction requirement.
    flow = " ".join((ROOT / "docs/HOW-CHANGES-FLOW.md").read_text().split())
    for words in (
        "**Claude Code** is on call, never required: it reviews a change, or leads a named piece of work, only when the owner asks",
        "Where an older line in these docs gives a maintenance step to Claude, it is the lead's.",
        '"— Grok (Bot), <date>"',
        "`Review #N at <full sha> with your standing instructions.`",
        '"reproduced in the app" or "read only"',
        "Once every needed reviewer's latest PASS is for that exact head, CI passed on it, and every blocker and should-fix is closed:",
        "Auto-merge stays off, since it would also merge a later commit nobody reviewed",
        "A database change needs the owner's approval even when no figure moves.",
        "The StartOS package, the review rules, releases and anything sent to Start9 wait for the owner's \"merge\" in chat.",
    ):
        assert words in flow, words
    assert "— Grok (reviewer)" not in flow

    # Calling in Claude Code: only the owner does, and never two leads on one piece of work.
    called = " ".join(section((ROOT / LEAD).read_text(), "Calling in Claude Code").split())
    for words in (
        "**Only the owner calls it in**",
        "nothing waits for it unless the owner has asked",
        "**It goes on the board before the work starts.**",
        "beside Grok Bot, never instead of it",
        "**As the lead of a piece of work, it is the only lead there.**",
        "Until the hand-back Antigravity changes nothing in it",
        "**One merger at a time.**",
        "the board says which goes first before the second one starts on it",
        "**Nobody reviews what they wrote**, and another session of the same AI doesn't count.",
        "**Hand-over and hand-back are each a comment on the umbrella issue**",
        "**The owner's gates don't change**, whoever leads",
        "**Advice, not a rule:** the final IRS forms (#949) and the first database migration after 2.0.5",
        "Neither waits for it.",
    ):
        assert words in called, words

    # Nowhere is Claude Code's review still required.
    for path in ("AGENTS.md", "docs/GROK-REVIEW.md", "docs/HOW-CHANGES-FLOW.md", LEAD, "docs/TESTING.md",
                 "docs/IRS_ANNUAL_FORM_UPDATE.md", "docs/MAINTENANCE.md", "docs/RELEASING.md",
                 "scripts/irs_new_year.py"):
        text = " ".join((ROOT / path).read_text().split())
        for stale in ("**Claude Code** reviews too", "until the owner ends", "where it reviews too",
                      "Claude's review", "Claude merges", "For Claude:"):
            assert stale not in text, f"{path}: {stale}"

    # No stale "2.0.5 trial" or leftover "fresh Claude" in live workflow docs.
    for path in ("AGENTS.md", "docs/GROK-REVIEW.md", "docs/HOW-CHANGES-FLOW.md", "docs/MAINTENANCE-LEAD.md"):
        assert "2.0.5 trial" not in (ROOT / path).read_text(), path
    for path in (
        ".github/pull_request_template.md",
        "docs/RELEASING.md",
        "docs/MAINTENANCE-LEAD.md",
        "docs/HOW-CHANGES-FLOW.md",
    ):
        text = (ROOT / path).read_text()
        assert "fresh Claude" not in text, path
        assert 'independent reviewer (`AGENTS.md`, "Reviews")' in " ".join(text.split()), path


def test_docs_wait_for_start9_promotion_before_asking():
    """Owner rule (2026-12-26): Start9 normally promotes releases from
    Community Beta to the Community Registry on its own schedule; open a
    promotion issue on Start9's fork only if it stalls, and only on the
    owner's word (urgent security fixes are the exception)."""
    start9 = " ".join(section((ROOT / "docs/START9.md").read_text(), "Start9").split())
    for words in (
        "wait for Start9 to promote it to `https://community-registry.start9.com` on its own schedule",
        "open a promotion issue on the fork only if it stalls, and only on the owner's word",
    ):
        assert words in start9, words
    assert "then asks Start9 in an issue on the fork to promote it" not in start9

    flow_raw = (ROOT / "docs/HOW-CHANGES-FLOW.md").read_text()
    flow_send = " ".join(section(flow_raw, "3. Sending a release to Start9").split())
    for words in (
        "Wait for Start9 to **promote** it to the main store (`https://community-registry.start9.com`) on its own schedule.",
        "Open a promotion issue on their copy only if it stalls, and only on the owner's word",
        "urgent security fixes are the exception",
    ):
        assert words in flow_send, words
    assert "When satisfied, the owner asks Start9" not in flow_raw
    assert "Community Beta ──owner asks Start9──▶ main store" not in flow_raw

    roadmap = " ".join((ROOT / "docs/ROADMAP.md").read_text().split())
    assert "when the owner asks Start9 to promote it" not in roadmap
