"""
One rules file for every AI (AGENTS.md, "Working through GitHub"): AGENTS.md at
the repository root, which other AI tools read, and CLAUDE.md only importing
it, so the two can never drift apart. startos/ has the same pair, checked by
test_startos_conformance.py.
"""

from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]


def test_claude_md_only_points_to_agents_md():
    assert (ROOT / "AGENTS.md").is_file()
    assert (ROOT / "CLAUDE.md").read_text().strip() == "@AGENTS.md"


# The short AGENTS.md (#903): every session loads it, so it stays small, and
# its map leads each section it used to hold to the file that holds it now.
AGENTS_LIMIT = 12 * 1024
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
# "go", the lead on Fable 5.2 and a thread on Opus 5.5 unless its work needs
# more, and the Mac mini for what only it can do.
LEAD = "docs/MAINTENANCE-LEAD.md"


def test_the_maintenance_leads_job_has_its_own_doc():
    text = " ".join((ROOT / LEAD).read_text().split())
    for words in ("## Starting as lead", "## One umbrella issue per release", "its body is the board",
                  "| **Updates** |", "| **StartOS** |", "| **Fix** |", "| **Release** |",
                  'When the owner says "start the cycle"', "### Who gives a \"go\"", "### The lane brief", "### Which model",
                  "The lead runs on Fable 5.2 at high effort", "runs on Opus 5.5 (or a later Opus release) unless there is",
                  "A `tax-figures` review runs on Fable 5.2, or waits for it", "### Usage", "above 85%", "above 92%",
                  "### The lead's own check", "## The Mac mini", "## Same-day security fixes",
                  "Never a lane item", "Between cycles", "One at a time",
                  "before anything is pushed", "Never turn on auto-merge", "About an hour after each",
                  "nothing here loosens them",
                  "says why in one line",
                  "Never a Sonnet or a Haiku", "### Who talks to whom", "recorded by the lead", "never quoted on GitHub",
                  "`Approved by the owner, <date> <time> Central, in the project chat`", "## Releases",
                  "go out as soon as the IRS publishes", "I don't necessarily want to claim a freeze", "three rounds in a row",
                  "## What always needs the owner", "## At each release", "## The switch after 2.0.4",
                  "Not in force until 2.0.4 has shipped", "The lead runs them itself, never a lane",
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
