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


# The owner's 2026-12-04 decision on #924's open question: throwaway test
# logins and test AI keys may go to the StartOS test VM (test values only),
# while real passwords, the VM's StartOS password, real ledgers and the VM's
# name/address on GitHub stay off-limits, and a session's own safety rules
# still apply.
def test_agent_tests_records_the_vm_test_login_rule():
    guide = (ROOT / "docs/AGENT-TESTS.md").read_text()
    by_hand = " ".join(section(guide, "What stays by hand").split())
    block = by_hand.split("**Test logins and AI keys on the test VM** (#924).", 1)[1]
    header, rest = block.split("- **Allowed:**", 1)
    allowed, rest = rest.split("- **Not allowed, as before:**", 1)
    refused, own_rules = rest.split("- **A session's own safety rules still apply.**", 1)

    assert "Approved by the owner, 2026-12-04 6:23 AM Central, in chat with 2.0.4's lead:" in header
    for words in (
        "a session may send BitcoinTX's own test login",
        "the AI key that install generates to the StartOS test VM, by script or on BitcoinTX's own pages there",
        "Test values only",
        "never repeated in an issue, a pull request, chat or the report",
        "the report says a value was shown, never the value itself",
        "the script route's session cookie counts as a test value too",
    ):
        assert words in allowed, words
    assert "StartOS password" not in allowed
    assert not re.search(r"\breal\b", allowed.lower())
    assert "—" not in by_hand

    for words in (
        "the owner's real passwords, anywhere",
        "the VM's StartOS password, which the person who set up the VM types on StartOS's own page",
        "a real ledger on the VM",
        "the VM's name or address on GitHub.",
    ):
        assert words in refused and words not in allowed, words

    for words in (
        "sends the test login by script instead",
        "setting the tax timezone after INS-5",
        "runs that step on `127.0.0.1` as 2.0.4 did, and says which in the report",
        "Whatever the session did not see through StartOS's proxy is recorded BLOCKED on the VM (rules 2 and 3), never PASS.",
    ):
        assert words in own_rules, words
    assert "StartOS password" not in own_rules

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
        'expecting `"filled":true` (at this first sign-in only; sent again later it answers `"filled":false` and changes nothing)',
        'Settings, **Account** reads "Current: America/New_York" before GLD-1',
        "never the VM's StartOS password",
        "the owner's real passwords",
        "a real ledger on the VM",
        "the VM's name or address on GitHub",
    ):
        assert words in signin, words
    assert "127.0.0.1" not in signin
    assert signin.count("StartOS password") == 1

    auth3 = " ".join(guide.split("\n- **AUTH-3**", 1)[1].split("\n- **", 1)[0].split())
    assert "On the VM: the check in The golden ledger's sign-in paragraph stands in for this, recorded under AUTH-3." in auth3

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
    ):
        assert stale not in guide, stale


def test_docs_state_the_no_outside_backlink_rule():
    # #1177: the rule against leaving GitHub "mentioned this" backlinks on
    # outside repositories' issues and pull requests lives in the docs every
    # session reads, not only in #41.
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
    """2.0.5 close-out: Grok Bot's mandatory PR review checklist is pinned in
    docs/GROK-REVIEW.md so repair steps, translations, and live proofs are
    never skipped."""
    grok = " ".join((ROOT / "docs/GROK-REVIEW.md").read_text().split())
    for words in (
        "## Pull-request review (the mandatory checklist)",
        "### 1. Scope, diff, and hygiene",
        "### 2. Full reads — never skip docs, repair steps, or translations",
        "Read **every** changed file's diff in full",
        "**all five languages** (`en_US`, `es_ES`, `de_DE`, `pl_PL`, `fr_FR`)",
        "### 3. Live verification — prove every claim on real code",
        "**Repair-step walkthrough",
        "literally word for word",
        "scripts/independent_figures.py --compare",
        "scripts/equivalence_check.py --against origin/develop",
        "**mutation check**",
        "### 4. Required report format",
        "**Honest file coverage:**",
        "**Security stop rule:**",
    ):
        assert words in grok, words
    for path in ("AGENTS.md", "docs/GROK-REVIEW.md", "docs/HOW-CHANGES-FLOW.md", "docs/MAINTENANCE-LEAD.md"):
        assert "2.0.5 trial" not in (ROOT / path).read_text(), path
