#!/usr/bin/env bash
# Mirror startos/ to DigiMonk73/BTCTX-StartOS, the repository Start9's
# community registry forks: the mirror's root becomes the committed contents
# of startos/ (but for the image's digest, below), in one commit pointing at
# the source commit. The mirror's own Tag and Release workflow (Start9's)
# then tags it v<upstream>_<revision> and releases it;
# scripts/mirror-startos-release.sh does that by hand if it can't.
#
#   scripts/sync-startos-mirror.sh [--push] [MIRROR_DIR]
#
# MIRROR_DIR  an existing clone of the mirror, or where to clone it
#             (default: a new temporary directory)
# --push      push the commit; without it, it stays local to inspect
# MIRROR_URL  clone URL override (the release workflow passes one with a token)
# START9_FORK, START9_BRANCH, FORK_URL  Start9's fork, as for start9-pull.sh
#             (found with gh otherwise, so a sync by hand needs gh signed in)
#
# The mirror's manifest carries the image's digest beside its tag, which
# startos/ doesn't (#1009): scripts/image_digest.py looks it up in the
# registry and writes it into the mirror's copy when a version's tag first
# reaches the mirror. For a tag the mirror already has, the line already
# there decides (Start9's, once their fork has the tag; else the mirror's):
# a digest there must still be the registry's, and a tag alone stays alone.
# If the registry can't be reached, hasn't the image or gives another digest
# than the one there, the sync stops before it changes the mirror's files.
#
# Only committed files are mirrored; uncommitted changes in startos/ abort.
# Once Start9 has forked the mirror, the commit goes on top of their fork's
# branch (below). Run scripts/start9-pull.sh first once Start9 has changed
# its fork, so this never undoes their changes.
set -euo pipefail

PUSH=false
if [ "${1:-}" = "--push" ]; then PUSH=true; shift; fi
ROOT="$(git -C "$(dirname "$0")" rev-parse --show-toplevel)"
URL="${MIRROR_URL:-https://github.com/DigiMonk73/BTCTX-StartOS.git}"
BRANCH="${MIRROR_BRANCH:-main}"
DIR="${1:-$(mktemp -d)/BTCTX-StartOS}"

if [ -n "$(git -C "$ROOT" status --porcelain -- startos)" ]; then
  echo "startos/ has uncommitted changes; commit them first" >&2
  exit 1
fi
SRC_SHA="$(git -C "$ROOT" rev-parse HEAD)"
VERSION="$(sed -n "s/.*version: '\([0-9.]*:[0-9]*\)'.*/\1/p" "$ROOT/startos/startos/versions/current.ts" | head -1)"
[ -n "$VERSION" ] || { echo "can't read the package version from current.ts" >&2; exit 1; }

if [ -d "$DIR/.git" ]; then
  git -C "$DIR" fetch -q origin "$BRANCH"
  git -C "$DIR" checkout -q -B "$BRANCH" "origin/$BRANCH"
else
  git clone -q --branch "$BRANCH" "$URL" "$DIR"
fi

# Start our commit on top of Start9's fork, so a pull request from the mirror
# to it shows only our changes, not theirs undone. Normally their branch has
# merged ours and moved on: fast-forward. Already in ours (a pull request of
# ours still open there): nothing to do. Diverged (e.g. they squash-merged):
# record theirs as merged, keeping our tree. Either way our tree replaces
# theirs, so startos/ must already hold their changes: --check first, also
# for a docs-only sync by hand.
FORK_INFO="$("$ROOT/scripts/start9-pull.sh" --fork)"
read -r FORK FORK_BRANCH <<< "$FORK_INFO" || true
if [ -n "${FORK:-}" ]; then
  START9_FORK="$FORK" START9_BRANCH="$FORK_BRANCH" "$ROOT/scripts/start9-pull.sh" --check
  git -C "$DIR" fetch -q "${FORK_URL:-https://github.com/$FORK.git}" "$FORK_BRANCH" \
    || { echo "can't fetch $FORK ($FORK_BRANCH)" >&2; exit 1; }
  THEIRS_AT="$(git -C "$DIR" rev-parse FETCH_HEAD)"
  if git -C "$DIR" merge-base --is-ancestor FETCH_HEAD HEAD; then
    echo "$FORK $FORK_BRANCH is already in the mirror's $BRANCH."
  elif git -C "$DIR" merge-base --is-ancestor HEAD FETCH_HEAD; then
    git -C "$DIR" merge -q --ff-only FETCH_HEAD
    echo "Fast-forwarded the mirror's $BRANCH to $FORK $FORK_BRANCH ($(git -C "$DIR" rev-parse --short HEAD))."
  else
    git -C "$DIR" merge -q -s ours --allow-unrelated-histories --no-edit -m "Merge $FORK $FORK_BRANCH" FETCH_HEAD
    echo "WARNING: the mirror's $BRANCH and $FORK $FORK_BRANCH had diverged: merged it, keeping startos/ as the content." >&2
  fi
fi

# Replace everything but .git with the committed startos/ tree.
STAGE="$(mktemp -d)"
trap 'rm -rf "$STAGE"' EXIT
git -C "$ROOT" archive HEAD startos | tar -x -C "$STAGE"
# Start9 builds from the mirror later, fetching the image the manifest names:
# with the digest it gets the image this release published, or its build
# fails (Start9's recipe-prebuilt-image.md, "Verify the image"). Written into
# the staged copy, so a failure here leaves the mirror's files as they were;
# with the manifest the mirror has (origin's, whatever was merged above) and
# the one on Start9's fork, which decide for a tag already there.
manifest_at() { git -C "$DIR" show "$1:startos/manifest/index.ts" > "$2" 2>/dev/null || rm -f "$2"; }
manifest_at "origin/$BRANCH" "$STAGE/mirror-manifest.ts"
if [ -n "${THEIRS_AT:-}" ]; then manifest_at "$THEIRS_AT" "$STAGE/their-manifest.ts"; fi
LINE="$(python3 "$ROOT/scripts/image_digest.py" --write "$STAGE/startos/startos/manifest/index.ts" \
  --held "$STAGE/mirror-manifest.ts" --theirs "$STAGE/their-manifest.ts")"
echo "The mirror's image: $LINE"
find "$DIR" -mindepth 1 -maxdepth 1 ! -name .git -exec rm -rf {} +
cp -a "$STAGE/startos/." "$DIR/"

git -C "$DIR" add -A
if git -C "$DIR" diff --cached --quiet; then
  echo "Mirror already matches startos/ at ${SRC_SHA:0:7}."
else
  git -C "$DIR" commit -q -m "Sync from DigiMonk73/BTCTX-MCP@${SRC_SHA:0:7} ($VERSION)" \
    -m "Source: https://github.com/DigiMonk73/BTCTX-MCP/tree/$SRC_SHA/startos"
  echo "Committed $(git -C "$DIR" rev-parse --short HEAD) in $DIR"
fi
if $PUSH; then
  git -C "$DIR" push origin "HEAD:$BRANCH"
  echo "Pushed $BRANCH. The mirror's Tag and Release workflow tags and releases $VERSION."
else
  echo "Not pushed. Inspect $DIR, then: git -C $DIR push origin HEAD:$BRANCH"
fi
