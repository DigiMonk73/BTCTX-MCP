#!/usr/bin/env bash
# Print the agent lines a pull request to Start9's fork needs: Start9's
# publishing.md, "The Pipeline" (2026-12-02), has its description give, for
# each AI agent that wrote any of it, three lines of their own, `harness:`,
# `model:` and `effort:` (`harness: claude-code`, `model: claude-opus-5-5`,
# `effort: high`), repeated for each agent; Start9 picks its AI reviewer
# from them. The mirror's commits carry no co-authors, so the agents come
# from this repository's commits that changed startos/ and are in the pull
# request: each one's Co-Authored-By line, with its Agent-Harness,
# Agent-Model and Agent-Effort lines when it has them (#1099).
#
#   scripts/start9-models.sh [SINCE [UNTIL]]
#
# SINCE  the commit Start9 already has; default, or --fork: the newest commit
#        of ours their fork holds (its newest "Sync from DigiMonk73/BTCTX-MCP@…",
#        which our mirror sync writes), found with start9-pull.sh --fork
# UNTIL  the commit sent (default HEAD)
#
# Prints each different agent's three lines once, a blank line between two
# agents, and nothing when no AI agent co-wrote those commits. How a commit
# names its agent, what is the usual and what is never guessed but named on
# stderr for a person to complete: scripts/start9_agent_lines.py, which
# reads the messages (python3).
#
# START9_FORK, START9_BRANCH, FORK_URL  their fork, as for start9-pull.sh
set -euo pipefail

[ $# -le 2 ] || { echo "usage: $0 [SINCE|--fork [UNTIL]]" >&2; exit 2; }
ROOT="$(git -C "$(dirname "$0")" rev-parse --show-toplevel)"
SINCE="${1---fork}"   # given but empty is refused below, never the default
UNTIL="${2-HEAD}"

commit_of() {  # the full id of a commit here, or nothing
  git -C "$ROOT" rev-parse -q --verify "$1^{commit}" 2>/dev/null || true
}

if [ "$SINCE" = --fork ]; then
  if [ -z "${START9_FORK:-}" ]; then
    read -r START9_FORK START9_BRANCH <<< "$("$ROOT/scripts/start9-pull.sh" --fork)" || true
  fi
  [ -n "${START9_FORK:-}" ] || { echo "Start9 hasn't forked the mirror yet: no pull request to name agents for." >&2; exit 1; }
  [ -n "${START9_BRANCH:-}" ] || { echo "START9_FORK is set, START9_BRANCH isn't: set both" >&2; exit 1; }
  TMP="$(mktemp -d)"
  trap 'rm -rf "$TMP"' EXIT
  git init -q --bare "$TMP/fork"
  git -C "$TMP/fork" fetch -q "${FORK_URL:-https://github.com/$START9_FORK.git}" "$START9_BRANCH" \
    || { echo "can't fetch $START9_FORK ($START9_BRANCH)" >&2; exit 1; }
  # Every sync of ours they hold, also inside a squash's message; the newest
  # one here is what they have.
  messages="$(git -C "$TMP/fork" log --format=%B FETCH_HEAD)"
  best="" best_count=-1
  for short in $(printf '%s\n' "$messages" | grep -o 'Sync from DigiMonk73/BTCTX-MCP@[0-9a-f]\{7,40\}' | sed 's/.*@//' | sort -u || true); do
    full="$(commit_of "$short")"
    [ -n "$full" ] || continue
    count="$(git -C "$ROOT" rev-list --count "$full")"
    if [ "$count" -gt "$best_count" ]; then best="$full" best_count="$count"; fi
  done
  [ -n "$best" ] || { echo "can't tell which of our commits $START9_FORK holds: give SINCE" >&2; exit 1; }
  SINCE="$best"
fi
for rev in "$SINCE" "$UNTIL"; do
  [ -n "$(commit_of "$rev")" ] || { echo "not a commit here: '$rev'" >&2; exit 2; }
done

# Each message after a line of its own holding \x01 and the commit's short
# id: the reader names the commit when a person must complete its lines.
git -C "$ROOT" log --format='%x01%h%n%B' "$SINCE..$UNTIL" -- startos/ \
  | python3 "$ROOT/scripts/start9_agent_lines.py" --commits
