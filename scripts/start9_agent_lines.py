#!/usr/bin/env python3
"""
The agent lines of a pull request to Start9's fork: for each AI agent that
wrote any of it, three lines of their own (Start9's publishing.md, "The
Pipeline", 2026-12-02; Start9 picks its AI reviewer from them):

    harness: claude-code
    model: claude-opus-5-5
    effort: high

    start9_agent_lines.py --commits   # stdin: commit messages; prints each agent's lines once
    start9_agent_lines.py --text      # stdin: any text (a description); prints the agents it names

--commits is scripts/start9-models.sh's reader: each message comes after a
line holding \\x01 and the commit's short id. A commit names its agent in
the lines at its end, together, no blank line between (#1099):

    Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>
    Agent-Harness: claude-code
    Agent-Model: claude-opus-5-5
    Agent-Effort: high

A Claude co-author alone is Claude Code at high effort, the usual here, and
its model is read from its name ("Claude Opus 5.5" is claude-opus-5-5; a
note after the name, "(1M context)", isn't part of the id). Agent-Model
wins over the name. Any other agent writes all three Agent- lines. Nothing
is guessed: a co-author that is no Claude model, a model with no harness or
effort to be found, or Agent- lines with no one model to belong to are
named on stderr for a person to complete, and left out.

--text reads the lines however a person wrote them (indented, quoted, in
backticks) and keeps their order, each agent once: the release workflow
compares an open pull request's description with what the commits give.
"""

import re
import sys
from typing import NamedTuple

CLAUDE = "<noreply@anthropic.com>"
USUAL_HARNESS = "claude-code"
USUAL_EFFORT = "high"
# One id or level, as a harness reports it ("claude-opus-4-7[1m]", "gpt-5.1"): what
# --commits prints, --text must read back the same
WORD = r"[A-Za-z0-9][A-Za-z0-9._:/@+\[\]-]*"
COMMIT_LINE = re.compile(r"^\s*(co-authored-by|agent-harness|agent-model|agent-effort)\s*:\s*(.*?)\s*$", re.IGNORECASE)
TEXT_LINE = re.compile(r"^[\s>*-]*(harness|model|effort)\s*:\s*(\S*)", re.IGNORECASE)
RULE = re.compile(r"^-{3,}$")
LEFT_OUT = "left out of the agent lines"


class Agent(NamedTuple):
    harness: str
    model: str
    effort: str


class Named(NamedTuple):
    """What one paragraph of a commit message says of its agent."""
    co_authors: list[str]
    lines: dict[str, set[str]]  # "agent-effort" -> the values given


def lines_of(agents: list[Agent]) -> str:
    """Each agent's three lines, a blank line between two agents."""
    return "\n".join(f"harness: {agent.harness}\nmodel: {agent.model}\neffort: {agent.effort}\n" for agent in agents)


def agents_in_commits(log: str) -> tuple[list[Agent], list[str]]:
    """The agents of these commits, sorted, and what a person must complete."""
    agents: set[Agent] = set()
    problems: list[str] = []
    for entry in log.split("\x01")[1:]:
        commit, _, message = entry.partition("\n")
        seen: set[str] = set()
        paragraphs = [paragraph for paragraph in re.split(r"\n[ \t]*\n", message.replace("\r", "")) if paragraph.strip()]
        for at, paragraph in enumerate(paragraphs):
            named = _named(paragraph)
            if _is_githubs_list(paragraphs, at):
                named = Named([who for who in named.co_authors if _same(who) not in seen], {})
            found, wrong = _agents_of(named, commit.strip())
            agents.update(found)
            problems += [problem for problem in wrong if problem not in problems]
            seen.update(_same(who) for who in named.co_authors)
    return sorted(agents), problems


def agents_in_text(text: str) -> list[Agent]:
    """The agents a text names, in its order, each once: three lines together,
    one each of harness, model and effort, whichever comes first."""
    agents: list[Agent] = []
    group: dict[str, str] = {}
    for line in text.replace("`", "").replace("\r", "").split("\n"):
        match = TEXT_LINE.match(line)
        key, value = (match[1].lower(), match[2]) if match else ("", "")
        said = bool(re.fullmatch(WORD, value))  # a word alone: a note after it is dropped, "a, b" is no id
        if not said or key in group:
            group = {}
        if said:
            group[key] = value
        if len(group) == 3:
            agent = Agent(group["harness"], group["model"], group["effort"])
            if agent not in agents:
                agents.append(agent)
            group = {}
    return agents


def _named(paragraph: str) -> Named:
    named = Named([], {})
    for line in paragraph.split("\n"):
        match = COMMIT_LINE.match(line)
        if not match:
            continue
        if match[1].lower() == "co-authored-by":
            named.co_authors.append(match[2])
        else:
            named.lines.setdefault(match[1].lower(), set()).add(match[2])
    return named


def _is_githubs_list(paragraphs: list[str], at: int) -> bool:
    """GitHub ends a squash's message with a rule and every co-author again,
    without their Agent- lines: read as a commit's own, a co-author already
    named with another effort would be named a second time at the usual one."""
    if at == 0 or at != len(paragraphs) - 1 or not RULE.match(paragraphs[at - 1].strip()):
        return False
    return all(line.lower().lstrip().startswith("co-authored-by:") for line in paragraphs[at].split("\n"))


def _same(co_author: str) -> str:
    return " ".join(co_author.lower().split())


def _claude_id(co_author: str) -> str | None:
    """"Claude Opus 5.5 <noreply@anthropic.com>" is claude-opus-5-5, as the
    harness names it; a name that gives no such id gives none."""
    name = re.sub(r"\s*[(\[].*$", "", co_author.rsplit(" <", 1)[0])
    model = re.sub(r"[ .]", "-", name.lower())
    return model if re.fullmatch(r"claude(-[a-z0-9]+)+", model) and re.search(r"[0-9]", model) else None


def _agents_of(named: Named, commit: str) -> tuple[list[Agent], list[str]]:
    people = [who for who in named.co_authors if "[bot] <" not in who]  # a GitHub app (Dependabot): no agent, no question
    claude = [who for who in people if who.endswith(CLAUDE)]
    models = sorted({model for model in map(_claude_id, claude) if model})
    unknown = [f"A Claude co-author with no model id, {LEFT_OUT}: {who}" for who in claude if not _claude_id(who)]
    unknown += [f"Not an agent this script knows, {LEFT_OUT}: {who}" for who in people if not who.endswith(CLAUDE)]
    if not named.lines:
        return [Agent(USUAL_HARNESS, model, USUAL_EFFORT) for model in models], unknown
    said, problems = _said(named.lines, commit)
    if problems:
        return [], unknown + problems
    if "agent-model" in said:
        # One co-author beside Agent-Model is that agent's own line; of two, nothing says which
        extra = [f"More than one co-author beside Agent-Model {said['agent-model']} (commit {commit}), "
                 f"each {LEFT_OUT} unless it is that agent: {'; '.join(people)}"] if len(people) > 1 else []
        agent, missing = _agent(said, said["agent-model"], bool(claude), commit)
        return agent, extra + missing
    if len(models) != 1:
        names = " and ".join(sorted(name.title() for name in said))
        return [], unknown + [f"{names} with no one model to belong to, {LEFT_OUT} (commit {commit}): "
                              "they go with one co-author's line, no blank line between"]
    agent, missing = _agent(said, models[0], True, commit)
    return agent, unknown + missing


def _said(lines: dict[str, set[str]], commit: str) -> tuple[dict[str, str], list[str]]:
    """Each Agent- line's one value, or why its agent can't be named."""
    said: dict[str, str] = {}
    problems: list[str] = []
    for name, values in sorted(lines.items()):
        value = sorted(values)[0]
        if len(values) > 1:
            problems.append(f"{name.title()} given with two values, its agent {LEFT_OUT} (commit {commit})")
        elif not re.fullmatch(WORD, value):
            problems.append(f"{name.title()} is not one id or level, its agent {LEFT_OUT}: '{value}' (commit {commit})")
        said[name] = value
    return said, problems


def _agent(said: dict[str, str], model: str, by_claude: bool, commit: str) -> tuple[list[Agent], list[str]]:
    """The agent, with the usual harness and effort where a Claude co-author's
    commit leaves them out: "high" is Claude Code's own level, so it is the
    usual one in that harness only."""
    harness = said.get("agent-harness") or (USUAL_HARNESS if by_claude else "")
    effort = said.get("agent-effort") or (USUAL_EFFORT if by_claude and harness == USUAL_HARNESS else "")
    if harness and effort:
        return [Agent(harness, model, effort)], []
    missing = " or ".join(what for what, value in (("harness", harness), ("effort", effort)) if not value)
    return [], [f"An agent with no {missing} to be found, {LEFT_OUT}: model {model} (commit {commit})"]


def main(argv: list[str]) -> int:
    if argv == ["--commits"]:
        agents, problems = agents_in_commits(sys.stdin.read())
        for problem in problems:
            print(problem, file=sys.stderr)
    elif argv == ["--text"]:
        agents = agents_in_text(sys.stdin.read())
    else:
        print(f"usage: {sys.argv[0]} --commits | --text", file=sys.stderr)
        return 2
    sys.stdout.write(lines_of(agents))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
