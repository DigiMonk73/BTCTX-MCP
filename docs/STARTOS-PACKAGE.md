# The StartOS package: releasing it and keeping up with Start9

How BitcoinTX's StartOS package (`startos/`) is released, kept up with
Start9 and built. Moved word for word from `startos/UPDATING.md` on
2026-11-23 (#915), then its pointers and the SDK's timing updated:
Start9's guide has a package's `UPDATING.md` hold the
upstream bump recipe and nothing else (`project-structure.md`,
"UPDATING.md"), and the recipe stays there. Where the text below says
"this file", it means this doc.

This package is developed in `startos/` of
[DigiMonk73/BTCTX-MCP](https://github.com/DigiMonk73/BTCTX-MCP), together with
the app it runs. One `VERSION` file (repository root) versions the app, the
Docker image, the macOS app and this package. It is mirrored to
[DigiMonk73/BTCTX-StartOS](https://github.com/DigiMonk73/BTCTX-StartOS), the
repository Start9 forks into Start9-Community for its community registry,
as it is but for one thing: the image's digest beside its tag ("The image's
digest", below).

## Releasing a new version

Branches (BTCTX-MCP's `AGENTS.md`, "Branches"): work reaches `develop` by
pull request; `main` holds released code only and moves by fast-forwarding
to `develop`.

1. In a pull request of its own into `develop`, bump the version
   everywhere it is written (the tests fail until all agree; a new tax
   year's forms take the next patch version):
   - `VERSION` and the two `CFBundle…Version` values in `desktop/BitcoinTX.spec`
   - `version` in `mcp_server/pyproject.toml` (the AI connector)
   - `dockerTag` in `startos/startos/manifest/index.ts`:
     `ghcr.io/digimonk73/btctx-mcp:v<VERSION>`
   - the package version ("The package version", below)

   In the same pull request, run `make prices` (online): it adds the hourly
   price history's new hours to `backend/assets/btc_prices/MANIFEST.csv`,
   cross-checked against a second exchange (that folder's README). The
   release refuses a history that ends more than 14 days before it.
2. Move the `## [Unreleased]` section of `docs/CHANGELOG.md` to
   `## [vX.Y.Z] - <date> - <summary>`, and remove the ticked items from
   `docs/ROADMAP.md` (the CHANGELOG has them now). The release notes in
   `current.ts` follow Start9's rule and ours (`startos/AGENTS.md`, its
   **Release notes** line): what a user observes, and each `tax-figures` fix:
   what was wrong, which tax years, what to do.
3. Once it has merged, wait for CI on `develop`. Run the agent release tests
   (`docs/AGENT-TESTS.md`) on that commit's CI artifacts; a blocker FAIL
   stops the release. Meanwhile, the docs check (BTCTX-MCP's `AGENTS.md`,
   "Releasing", step 1): anything stale is fixed by pull request first.
   Then, once CI is green on `develop`'s head (with those fixes),
   fast-forward `main` to it
   (`git fetch origin && git checkout main && git merge --ff-only origin/develop && git push`).
   `.github/workflows/image.yml` publishes the image
   `ghcr.io/digimonk73/btctx-mcp:vX.Y.Z`.
4. Push a branch `release/vX.Y.Z` from that commit on `main` (the release
   workflow refuses a commit that isn't on `main`). `.github/workflows/release.yml`
   then builds the image (if `main` hasn't yet), the macOS `.dmg` and `.zip`
   and `btctx.s9pk`, creates the tag and one GitHub release with all three
   (titled `vX.Y.Z · StartOS package X.Y.Z:N`, the version StartOS and the
   mirror show) and their `SHA256SUMS`, with a GitHub build provenance
   attestation of each (`gh attestation verify <file> -R DigiMonk73/BTCTX-MCP`),
   publishes the AI connector to PyPI (`btctx-mcp==X.Y.Z`, by trusted
   publishing through the GitHub environment `pypi`, no token; not for
   `-N` revisions), and pushes `startos/` to BTCTX-StartOS's `main`, with
   the image's digest beside its tag ("The image's digest", below; when
   `MIRROR_TOKEN` exists). There, Start9's **Tag and Release** workflow
   tags it `v<upstream>_<revision>` and creates the release with its own
   build (it needs `DEV_KEY` and `REFERENCE_REGISTRY`, below). Delete the
   `release/…` branch afterwards.
5. Once Start9 has forked the mirror: open a pull request from
   DigiMonk73/BTCTX-StartOS `main` to their fork (below).
6. Check the landing page (BTCTX-MCP's `AGENTS.md`, "Releasing", step 5).

Between releases, a change to `startos/` that is docs only (its root-level
`*.md`) reaches the mirror at once, when everything on `develop` not yet on
`main` is docs, tests or tooling: fast-forward `main` and run
`scripts/sync-startos-mirror.sh --push` (BTCTX-MCP's `AGENTS.md`,
"Branches" and "Releasing"). Once Start9 has forked the mirror, such a sync
also needs its pull request to their fork (or rides in one of ours still
open), or Start9 never gets it. Anything else in `startos/` waits for a
release, except a change Start9's review asks for (below).

### The image's digest

The mirror's manifest names the image by its tag and its digest
(`ghcr.io/digimonk73/btctx-mcp:v<VERSION>@sha256:<digest>`); `startos/`
here names it by its tag alone (#1009; the owner's choice, 2026-11-29).

- **Why a digest.** Start9 builds its package from the mirror, days after
  our release, fetching the image the manifest names. A tag can be pointed
  at another image later; a digest can't. With it their build carries the
  image our release published, or fails (Start9's
  `recipe-prebuilt-image.md`, "Verify the image").
- **Which package carries it.** The one built on the mirror and on Start9's
  fork, which is what the registry serves. Not the `btctx.s9pk` our own
  GitHub release attaches: the release refuses a package whose source
  differs from its commit, and packs it in the same run from the image
  that run pulled. Not `startos/` here either: the digest exists once the
  image is published, after the version pull request has merged, and CI
  packs with an image it builds itself.
- **How.** `scripts/sync-startos-mirror.sh` calls `scripts/image_digest.py
  --write` on its copy of the manifest before it touches the mirror's
  folder. The script asks the registry for the tag's manifest list (the
  multi-arch index, never one architecture's), works the digest out from
  the bytes it gets, compares it with the registry's own, and needs both
  linux/amd64 and linux/arm64 under it. The tag then stands on a line of
  its own, as the package's formatter writes a long one: a `make` by hand
  formats the package (ours at a release, a reviewer's) and must find
  nothing to change.
- **When.** When a version's tag first reaches the mirror, which is at its
  release: a tag the mirror doesn't have yet gets its digest, whatever
  anyone's fork says. For a tag the mirror already has, a line already
  there decides (`--held`, `--theirs`): Start9's, once their fork has that
  tag too (they merge ours, then may change it), else the mirror's own.
  - With a digest, the registry must still give that one. Another means
    the tag was moved, or Start9 wrote another digest: the sync stops for
    a person to look, and never writes the new one over it.
  - Without one, the line stays as it is. So a docs-only sync never
    changes the manifest (it would start a build on the mirror), and a
    digest Start9 took off for a version stays off for it.

  The mirror got 2.0.3 before this existed, so its first digest came
  with 2.0.4.
- **When it can't.** The registry out of reach after three tries, the
  image not published, a list without both architectures, another digest
  than the mirror has, a manifest without its one `dockerTag`: the sync
  stops with the reason, the mirror as it was and no file changed in its
  folder (the next run starts it afresh). At a release that is a red "mirror" job after the GitHub release is made:
  once the cause is gone, run that job again (it also opens the reminder
  to send the release to Start9), not the sync by hand.
- **Taking Start9's changes back.** `scripts/start9-pull.sh` compares their
  fork and the mirror with BitcoinTX's digest taken out (`image_digest.py
  --plain`), so a change of theirs applies to `startos/` as it is. A
  digest of theirs alone is nothing to take, but never silent: for the
  same tag, the script notes when their fork has another digest than the
  mirror, or none (the sync then goes by their line, above).
- **To see the line without sending anything:** `scripts/image_digest.py
  ghcr.io/digimonk73/btctx-mcp:v<VERSION>` prints the digest, and
  `scripts/sync-startos-mirror.sh <a folder>` (no `--push`) prints "The
  mirror's image: …" and leaves its commit in that folder.
- **Tried, 2026-11-29:** with the line for v2.0.3, start-cli 2.8.0 packed
  both architectures, from the registry's image and not from a local
  image under the same tag; with one character of the digest changed, the
  pack failed and made no package. Start9's own build of such a line was
  first seen at 2.0.4.

## After Start9 forks the mirror

Start9 forks DigiMonk73/BTCTX-StartOS into Start9-Community; from then on
their fork is the package's upstream for the registry. They change it too:
template updates about monthly (their `syncNext` workflow keeps a `next`
branch), SDK bumps and review fixes, by pull requests on their fork.

- **Before each sync, take their changes:** on a branch cut from `develop`,
  run `scripts/start9-pull.sh` to see what they changed since they last took
  ours, then `scripts/start9-pull.sh --apply`, review, run the checks,
  commit and open a pull request into `develop`. If what they changed moves
  a sibling in `package-lock.json`, save the bundle's list of sibling
  modules before `--apply` and compare it after ("Bumping the SDK", step 2).
  `--apply` also records their commit in BTCTX-MCP's `scripts/start9-taken`;
  commit it with the change, so later checks count only what they changed
  since. The mirror sync replaces the mirror's contents with `startos/`, so
  anything not brought back here would be undone. The sync runs
  `scripts/start9-pull.sh --check` first and stops if their changes aren't
  in `startos/`, and so does the release workflow, before publishing
  anything.
- **Contribute each release, only by a pull request:** from
  DigiMonk73/BTCTX-StartOS `main` to the fork's default branch. Before
  opening or updating one, the SDK must be current
  (`npm view @start9labs/start-sdk version`; Start9's `publishing.md`,
  "Pre-Publish Checklist"): bump it first ("Bumping the SDK"). The sync
  first fast-forwards the mirror's `main` to the fork's branch, so the pull
  request shows only our changes. After the mirror push, the release
  workflow opens an issue in BTCTX-MCP, "Send vX.Y.Z to Start9: open the
  pull request", with a link that opens GitHub's pull-request page ready to
  create; or `gh pr create -R <fork> --head DigiMonk73:main`. Start9 reviews and merges it and publishes to the
  community registry. While a pull request of ours is still open there, the
  mirror push adds the new release to it, and no "Send" issue is opened
  (one may ask to update its agent lines, next).
- **Name the agents in its description** (Start9's `publishing.md`, "The
  Pipeline", and `agent-context.md`, 2026-12-02; until then one `model:`
  line): for each AI agent
  that wrote any of it, three lines of their own, `harness: claude-code`,
  `model: claude-opus-5-5`, `effort: high`, the model's id and the effort
  as the harness reports them, repeated for each further agent. Start9
  picks its AI reviewer from them, so they are updated when a later push
  comes from another agent. The mirror's commits carry no co-authors, so
  the agents are read from this repository's commits that changed
  `startos/` since the newest one Start9's fork holds (its newest "Sync
  from DigiMonk73/BTCTX-MCP@…"): `scripts/start9-models.sh` prints each
  different agent's three lines once (#1099).
  - **What a commit says.** Its `Co-Authored-By` line gives the model
    ("Claude Opus 5.5" is `claude-opus-5-5`; a note after the name, "(1M
    context)", is not part of it), and stands for the usual harness and
    effort here, `claude-code` and `high` (the owner, 2026-12-02). A
    commit made otherwise says so in lines beside it, no blank line
    between: `Agent-Harness: <harness>`, `Agent-Model: <model id>`,
    `Agent-Effort: <level>` (BTCTX-MCP's `docs/HOW-CHANGES-FLOW.md`,
    "Who does what"). `Agent-Model` wins over the name; an agent that is
    no Claude model writes all three.
  - **Nothing is guessed.** The script names on stderr, and leaves out: a
    co-author that is no Claude model (Cursor's agent co-wrote some of
    `startos/` in 1.2.x); and, with the commit to look at, a model with
    no harness or effort to be found (in another harness "high" is not
    assumed, nor for a model that is no Claude model), `Agent-` lines
    with no one model to belong to, and a co-author whose `Agent-` lines
    a blank line sets apart from it. A person completes those. GitHub's
    own list of co-authors at the end of a squash's message repeats no
    agent its commits named, a bare "Claude" there included.
  - **Where the lines go.** The release workflow puts them, and anything
    left out, in the "Send vX.Y.Z to Start9" issue. While a pull request
    of ours is still open there, it reads that description's agent lines
    (`scripts/start9_agent_lines.py --text`) and opens an issue with the
    whole set when the new release brings an agent they don't name, or
    left something out.
- The script finds the fork itself (Start9 may rename it, and it keeps the
  mirror's default branch unless they change it): `scripts/start9-pull.sh
  --fork` prints it. If they made a new repository instead of a fork, set
  it in `START9_FORK=Owner/Repo`, and in BTCTX-MCP's repository variable
  `START9_FORK` for the release workflow.

A package-only fix (no app change) keeps `VERSION` and raises the package
revision instead (`0.9.0:0` → `0.9.0:1`, next section), once the community
registry serves the current version. Release a revision the same way with the
tag `vX.Y.Z-N`: a `## [v0.9.0-1]` CHANGELOG section and a branch
`release/v0.9.0-1`. The image is reused; the macOS app is rebuilt unchanged.

**Before the community registry serves the current version** (it is only on
Community Beta, as while the owner tests it there), a revision isn't allowed
(Start9's Versions page, "A version is released once the reference registry
serves it"), and our release workflow can't ship the same version again.
That page's check, with the version and its revision:
`start-cli -r https://community-registry.start9.com registry package get btctx --target-version "=2.0.3:0" --format json`.
The registry serves the version when it is in the answer's `best`; when
the query succeeds with an empty `best` (`"best":{}`), not yet.
Ship the package fix inside a small app release instead: a new `VERSION`
with a real app fix (never a bump with nothing in it), its package version
back at `:0`, released as in
"Releasing a new version" above, release tests and docs check included
(owner's rule, 2026-10-17). If a package fix can't wait and no app fix is
ready, ask the owner: the rules change then.

**A change Start9's review asks for** on a pull request to their fork, for a
version the community registry doesn't serve yet, is taken as Start9's
Versions page says, under that same version (the owner, 2026-10-23, #617):
byte-identical to their proposal when they give one, in `startos/` by a pull
request from a
branch cut from `main` (the release the mirror holds), and the mirror is synced
from that branch so the fork's pull request carries only it.
Our GitHub release keeps the `.s9pk` it shipped; the CHANGELOG says how
Start9's build of that version differs.

## The package version

Start9's [Versions](https://docs.start9.com/packaging/versions.html) page is
the rule for bumping it: when `current.ts` is edited in place and when a
version file is spun off, migrations, release notes, and when a version
counts as released. This file doesn't repeat it (Start9's
`maintaining-a-package.md`, "Chasing upstream"); where the two seem to
differ, follow the page. What this package adds:

- The version is `<VERSION>:<revision>`, `<VERSION>` being BTCTX-MCP's root
  `VERSION` file.
- `down` is always `IMPOSSIBLE`: an older BitcoinTX refuses a database a newer
  one has migrated.
- The reference registry, `REFERENCE_REGISTRY` on the mirror and on Start9's
  fork, is `https://community-registry.start9.com`: Community Beta doesn't
  count. Our release workflow can't release a version again: what that
  means for a package-only fix is under "After Start9 forks the mirror",
  above ("Before the community registry serves the current version").
- Release notes: ours, beside Start9's rule, are `startos/AGENTS.md`'s
  **Release notes** line (each `tax-figures` fix, the AI connector's new
  version, the CHANGELOG link).

Checks: `npm run format:check && rm -rf javascript && make javascript/index.js && node scripts/check-manifest.mjs`
(`make` type-checks, lints and bundles; from start-sdk 3.1.0 it formats
instead of checking, so the format check comes first), and `backend/tests/test_versions_agree.py`.

## Watching Start9

Start9 moves fast (on 2026-10-23 alone: StartOS 0.4.0.3, start-cli 2.5.0 and
start-registry 1.2.0), and their reviewers hold the
package to their current guide and SDK. So BTCTX-MCP watches them weekly, on
Mondays (BTCTX-MCP's `.github/workflows/start9-watch.yml` and `scripts/start9-watch.sh`; the owner,
2026-10-23, weekly since 2026-10-31. GitHub runs the schedule only from `main`, which ran the
daily one until 2.0.1's release brought the weekly one there): one issue, labelled `start9`, for each newer start-sdk or
start-cli than `develop` pins, each StartOS release (test the package on it,
the lab VM first), each start-registry release (check our start-cli still
reads the registries), the changes to Start9's packaging guide or shared package
workflows since the last such issue (one issue listing them), a failed build on the mirror or their fork, and changes on
their fork not taken back. In BTCTX-MCP, `scripts/start9-watch.sh --dry-run` shows the
same without opening anything. Each issue says what to do; the Monday report
lists the open ones.

The watch reads only what `develop` pins, never the machines we pack and
test with. So before a release's test sitting, the start-cli that packs and
installs the package is the version CI pins (`START_CLI_VERSION`), checked
against the SHA-256 in Start9's release notes, and the test VM is updated to
the newest StartOS the release supports. That update asks for the VM's
StartOS password, so it is the owner's step.

### Differences kept from Start9's package template

`startos/` follows Start9's current package template (checked in
`backend/tests/test_startos_conformance.py`), with five differences kept
on purpose:

- **No `.forgejo/workflows/`:** our mirror (`DigiMonk73/BTCTX-StartOS`) and
  Start9's fork (`Start9-Community/BTCTX-StartOS`) live on GitHub, not
  Forgejo.
- **`.prettierignore`:** keeps the built `javascript/` folder,
  `node_modules` and Markdown files out of `npm run format:check`.
- **`package.json` scripts:** `lint` and `format:check`, which CI runs.
  The template's `package.json` has no `scripts`.
- **`startos/scripts/`:** our own `check-manifest.mjs` validator and
  `signing-key.sh` helper. The template has no such folder.
- **`startos/startos/sdk.ts`:** the comment line above `export const sdk`
  is worded differently. The code is the template's.

Not differences, though they can look like it: the workflows name `main`
because the mirror and the fork use `main`, as Start9's guide asks of a
package on `main`; `build.yml` and `pr-retarget.yml` pass no `DEV_KEY`,
exactly as the template's own files do; and `SECURITY.md` gives a
security-report email address above GitHub's private reporting form on
`DigiMonk73/BTCTX-MCP` (the maintainer's repository, never Start9's
fork), which is what Start9's `SECURITY.md` guidance asks.

## Bumping the SDK

**When:** BitcoinTX follows Start9's newest start-sdk once the StartOS
it needs (its release notes say which) has been out four weeks, counted
from that StartOS's release, not its release candidates (the owner,
2026-11-14, #972). Until then the package stays on the SDK it has, and a
user on an older StartOS keeps the last BitcoinTX it installs on. Start9's
Pre-Publish Checklist asks for the newest SDK before a pull request to
their fork, so the release that follows the four weeks takes it. start-cli
isn't bound by it (step 3). From 2.0.3, start-sdk 4.1.0: StartOS 0.4.2 or
later, the owner's own decision (#972), taken before the four weeks
(0.4.2 came out on 2026-11-09); 2.0.3 is released with it on
2026-11-28. From 2.0.5, start-sdk 5.0.1: StartOS 0.4.3 or later, the
owner's own decision (recorded on #1132, 2026-12-13), taken before the
four weeks (0.4.3 came out on 2026-12-10) so the 2.0.5 pull request to
Start9's fork meets their Pre-Publish Checklist's current-SDK rule. The
four weeks apply from the next SDK.

BTCTX-MCP's `scripts/start9-watch.sh` opens an issue when npm has a newer
`@start9labs/start-sdk`, or Start9 a newer start-cli. To adopt them:

1. Read its release notes
   (`https://github.com/Start9Labs/start-technologies/releases/tag/start-sdk/v<version>`;
   the npm package's `CHANGELOG.md` can lag, as 3.1.0's did) for breaking
   changes and the minimum StartOS version (the SDK's `OSVersion`).
2. First save the bundle's list of sibling modules, on the tree as it is
   (below). Then `npm install --save-exact @start9labs/start-sdk@<version>`,
   and run `npm install` again until `package-lock.json` stops changing
   (Start9's `maintaining-a-package.md`: the first install's lockfile isn't
   final). To move `mempool-startos` and `tor-startos` (the packages the
   dependency constants come from, pinned at `#next`) to their newest
   commits, delete every git-resolved entry from `package-lock.json`
   (`"resolved": "git+…"`: those two and the packages they bring, such as
   `bitcoin-core-startos`), and anything under them, and run `npm install`:
   `npm update` does nothing for a git dependency. Then check the lockfile
   holds one SDK, `node_modules/@start9labs/start-sdk` and no copy under
   another package (`overrides` keeps it so).

   A sibling's new commit can change what BitcoinTX ships (Start9's
   `maintaining-a-package.md`, "Read the lockfile diff as code review"):
   Mempool's `utils`, where two of the constants come from, imports
   Bitcoin Core's and LND's packages, so their manifests and SDK setup are
   in BitcoinTX's bundle and run when it loads. So whenever the lockfile
   moves a sibling (here, or in a change taken back from Start9's fork),
   list the bundle's sibling modules before the refresh and after it:

   ```sh
   rm -rf javascript && make javascript/index.js
   grep 'CONCATENATED MODULE: ./node_modules/[a-z-]*-startos' javascript/index.js | sort > /tmp/siblings-before
   # refresh, then the same two lines into /tmp/siblings-after
   diff /tmp/siblings-before /tmp/siblings-after
   ```

   Read what changed in the files of the second list between the
   lockfile's old and new commits
   (`https://github.com/Start9Labs/<package>/compare/<old>...<new>`). A
   file only the second list has is code BitcoinTX didn't ship before:
   name it in the pull request.
3. `START_CLI_VERSION` in BTCTX-MCP's `.github/workflows/ci.yml` and
   `release.yml` is Start9's newest start-cli, with `START_CLI_SHA256`, its
   `start-cli_x86_64-linux` SHA-256 from the release notes: the mirror's
   workflows call Start9's shared ones, which install the newest start-cli
   at each build, so Start9's package is packed with it. When the check
   reports a new start-cli, move both, with or without an SDK bump: read its
   release notes, then check CI's pack and a local pack installed on a test
   server. A start-cli bump alone changes only how BTCTX-MCP builds the
   package: it needs no package revision, and the next release uses it.
   Once Start9 has forked the mirror, they may bump the SDK there first:
   take it with `scripts/start9-pull.sh` instead of steps 1 and 2.
4. Run the checks, bump the package revision, release. While the community
   registry doesn't serve the current version, the bump rides in the next
   app release instead ("Before the community registry serves the current
   version"), unless Start9's review asks for it (the paragraph after that
   one).

**When `npm audit` reports something in `startos/`.** `make audit-deps` and
CI's audit job scan its lockfile for high and critical advisories (#1069),
so one of those fails every pull request but one of docs alone until it
is dealt with. A lower
one shows in `npm audit` there and in the Security tab's alerts. Nearly all
of the lockfile comes with the SDK. Before changing it, answer four
questions:

- **Is the module in the built package?** After
  `rm -rf javascript && make javascript/index.js`,
  `grep 'MODULE: .*/node_modules/<name>/' javascript/index.js` finds a
  module the bundle names, a copy nested inside the SDK too. A match
  proves it is there. No match proves nothing: a module that another one
  loads with `require` has no such line (node-fetch is in the bundle
  without one). To say "not there", show where it hangs
  (`npm ls <name>`: only under the lint tools) or search the bundle for a
  name from the module's own source.
- **Can it be reached?** By anything in the bundle: the package's own
  code, the sibling packages' code the bundle holds (it runs when the
  bundle loads, step 2) and the SDK's own. A module that none of them
  hands anything from outside can't be reached on a server. A tool that
  isn't in the bundle still runs in the build, in the job that holds the
  signing key: ask what the build hands it (a pattern, a file we didn't
  write). An advisory that says the release itself is bad counts
  whatever it is handed.
- **How old are the releases a fix brings?**
  `npm audit fix --package-lock-only` writes the lockfile and installs
  nothing; a plain `npm audit fix` installs them, and so does `make` after
  a lockfile change. Read the lockfile's diff module by module ("Read the
  lockfile diff as code review", above), a module new to the lockfile first, then
  `git checkout package-lock.json` unless the fix is taken. The build runs
  where the signing key is, ours and Start9's, so a release a few days
  old waits, with two exceptions. An advisory that can be reached doesn't
  wait (the next point). Nor does one that turns the audit red: its
  mended release is taken, that one module, and only after its difference
  from the locked release is read as code (`npm pack` both into a scratch
  folder and compare them). If mending it moves other modules too, each
  of them is read the same way before the refresh is taken.
- **Never `npm audit fix --force`.** For a module the SDK pins, its "fix"
  is another start-sdk, which can be an old one. The fix is Start9's next SDK,
  taken as this section says. A finding that can be reached doesn't wait
  for it: it is a security problem, handled as BTCTX-MCP's `AGENTS.md`
  says ("Public, and on GitHub": never public before its fix).

A lockfile change is a `startos/` change: it waits for the owner's "merge"
and reaches Start9's fork. After one that moved only lint tools, the
bundle is byte-identical (`shasum -a 256 javascript/index.js` before and
after). After any other, one that moved what builds the bundle
(`@vercel/ncc`, `typescript`) or a module in it, read the bundle's diff.

**When the audit is red and no lockfile refresh mends it** (the SDK pins
the module outside its mended release), it is decided that day, never
left red and never made green by lowering the audit's level or taking
`startos/` out of it:

- Start9's newer SDK, if they have published one and its four weeks
  ("When", above) have passed, taken as this section says.
- Else (no newer SDK, or one still inside its four weeks) an `overrides`
  entry in `startos/package.json` for that one module, taken out again at
  the next SDK bump. It changes what the package runs on a server when
  the module is in the bundle, so the bundle's diff is read and the
  package tried on the test VM first.

Either is a `startos/` change, put to the owner with the four answers.
Taking an SDK before its four weeks instead is the owner's to decide, as
for 4.1.0 and 5.0.1.

The cases so far, on start-sdk 4.1.0 (all four open advisories below were
closed by moving to start-sdk 5.0.1; see "Closed on start-sdk 5.0.1" below):

- **minimatch, under the SDK's lint tools** (2026-11-29;
  GHSA-g3hv-75wg-m249, a slowdown on crafted patterns). Not in the bundle: `npm ls minimatch`
  shows it only under eslint and typescript-eslint. In the build, the
  flagged copy (typescript-eslint's) is handed no pattern at all: it
  matches only a setting the SDK's lint settings leave out
  (`allowDefaultProject`). The fix would
  move 15 lint modules, 13 of them released that week, and add one,
  `@isaacs/nonrecursive-glob-match`, a package a month old. Left as it is:
  it comes with Start9's next SDK, whose source asks for a newer
  typescript-eslint.
- **fast-xml-parser 5.7.x, which the SDK pins** (2026-11-29;
  GHSA-474x-hrwr-fgx4, a slowdown on crafted XML, with an option only a
  caller sets). In the
  bundle, but nothing in it reads XML: the one use is the SDK's
  `FileHelper.xml`, which no code in the bundle calls, and BitcoinTX's two
  files are JSON. The only "fix" offered is start-sdk 1.2.0. Start9's
  source already asks for a fixed fast-xml-parser, so it comes with their
  next SDK.
- **cross-spawn 7.0.6, under eslint** (2026-12-01, #1069;
  GHSA-ghv9-86vm-4v8m, critical, about Windows). Not in the bundle, and
  only eslint's command line loads it, which the SDK's lint step never
  runs. eslint's range took the mended 7.1.2, the one module, a release
  three days old (29 November, the third in nine hours): taken although
  it can't be reached, because it is what turns the audit red. Read
  against 7.0.6 as code first; it is the release `frontend/`'s lockfile
  holds, and the bundle came out byte for byte the same.
- **A second advisory each, 2026-12-01,** for minimatch
  (GHSA-c859-jr93-m5j4) and fast-xml-parser (GHSA-7cfw-w2rf-f3jc), both
  below the audit's level. The answers above hold: the lint tools' fix now
  needs minimatch 11.0.8 or later and would bring two releases a day old;
  fast-xml-parser's mended release (5.12.1) is outside the SDK's range.
  Both still wait for Start9's next SDK.
- **Closed on start-sdk 5.0.1 (2026-12-13):** moving to start-sdk 5.0.1
  re-resolved the lockfile narrowly from 4.1.0's pins, updating only the SDK,
  the five sibling commits and the modules their updated ranges require, each
  non-SDK release 13 or more days old (published on or before 2026-11-30):
  `smol-toml` 1.9.1 (replaces `@iarna/toml` 3.0.0) and `is-unsafe` 2.0.3;
  `fast-xml-parser` 5.7.3 → 5.12.1 (`fast-xml-builder` 1.3.2, `strnum` 2.5.1,
  `@nodable/entities` 3.1.0); `typescript-eslint` and its `@typescript-eslint/*`
  packages 8.71.1 → 8.73.0 (2026-11-16); and nested `minimatch` 10.2.6 →
  11.0.10 (2026-11-30, closing both advisories above plus GHSA-3924-r96c-gp9w)
  with `@isaacs/nonrecursive-glob-match` 1.1.0 (2026-11-05). Unrelated lint
  tools (`acorn`, `brace-expansion`, `js-yaml`, `flatted`, `semver`,
  `regexpp`, `@types/estree`, `ignore`) stayed at 4.1.0's pins; `xml-naming`
  0.3.0 (in the bundle under `fast-xml-parser`; the package parses no XML)
  also stayed at 4.1.0's pin (0.3.1 came with Start9's lockfile, #1193).
  Every added or moved module was checked against its prior tarball (no
  install scripts, no network/process/eval calls), and `npm audit` reports 0
  vulnerabilities.
- **Start9's 2026-12-17 fork revision (`2.0.4:1`, taken back in #1193):**
  recorded Start9's `1ea2c2ea` commit in `scripts/start9-taken` and took
  its 26 `startos/package-lock.json` updates verbatim (refreshing the
  `mempool-startos`, `tor-startos` and `cln-startos` sibling pins with
  zero bundled sibling-module changes, updating `xml-naming` to `0.3.1`
  and `semver` to `7.8.6` to close its moderate advisory, and updating
  dev/lint tooling; no install scripts; `npm audit` reports 0
  vulnerabilities).

## Building locally

Needs Docker with Engine API 1.48 or later (Start9's guide,
`environment-setup.md`; start-cli takes the image with Docker's
`image save --platform`), with the containerd
image store for multi-arch images, `jq`, Node 24 and
[start-cli](https://docs.start9.com/packaging/environment-setup.html): the
release `START_CLI_VERSION` names in BTCTX-MCP's `.github/workflows/ci.yml`.
From 2.4, start-cli makes the SquashFS images itself, so the guide's
`squashfs-tools` aren't needed. start-cli packs only inside a *packaging
workspace*: a directory above the package that holds `.startos/build.key.pem`.
Create it above the repository, not inside it:

```sh
cd startos
npm ci
start-cli s9pk init-workspace ../..   # or: DEV_KEY="$(cat key.pem)" scripts/signing-key.sh ../..
docker pull --platform linux/amd64 ghcr.io/digimonk73/btctx-mcp:v$(cat ../VERSION)
docker pull --platform linux/arm64 ghcr.io/digimonk73/btctx-mcp:v$(cat ../VERSION)
make universal                          # btctx.s9pk; `make x86` for one arch
```

Sideload the result in StartOS (**Sideload** in the top bar; StartOS 0.4.1 and
later ask "Install untrusted software?": **Install anyway**. With start-cli:
`package install --trust -s`).

## One-time setup: secrets and a variable

Until these exist, releases still work: each `btctx.s9pk` is signed with a
new throwaway key and the mirror is not updated (or released) automatically.

### DEV_KEY: the package signing key

Every s9pk is signed. A registry (Start9's community registry, or your own)
accepts a package only from its authorized signer, so all releases should be
signed with one key that you keep.

1. Create the key on your own computer (Ed25519, PEM):

   ```sh
   openssl genpkey -algorithm ed25519 -out btctx-dev.key.pem
   openssl pkey -in btctx-dev.key.pem -pubout    # prints the public key
   ```

   If macOS's built-in `openssl` refuses `ed25519`, use Homebrew's:
   `brew install openssl` then `$(brew --prefix openssl)/bin/openssl genpkey …`.
2. Keep `btctx-dev.key.pem` safe and offline (a password manager is fine).
   Never commit it. Losing it means changing the package's signer on every
   registry that lists it.
3. On GitHub, open **DigiMonk73/BTCTX-MCP → Settings → Secrets and variables →
   Actions → New repository secret**. Name: `DEV_KEY`. Secret: the whole file,
   including the `-----BEGIN PRIVATE KEY-----` and `-----END PRIVATE KEY-----`
   lines. **Add secret.**
   (With the GitHub CLI instead: `gh secret set DEV_KEY -R DigiMonk73/BTCTX-MCP < btctx-dev.key.pem`.)
4. Add the same secret to **DigiMonk73/BTCTX-StartOS** (Settings → Secrets
   and variables → Actions → New repository secret, name `DEV_KEY`), where
   Start9's Tag and Release workflow signs its build:
   `gh secret set DEV_KEY -R DigiMonk73/BTCTX-StartOS < btctx-dev.key.pem`.
5. Check: the next release run's "Signing key" step prints "Signing with
   DEV_KEY" and the public key from step 1.

### REFERENCE_REGISTRY: the mirror's release check

Start9's Tag and Release workflow first asks a registry whether this version
is already published there, and skips the release if so. In
**DigiMonk73/BTCTX-StartOS → Settings → Secrets and variables → Actions →
Variables → New repository variable**: name `REFERENCE_REGISTRY`, value
`https://community-registry.start9.com` (Start9's community registry). Or:
`gh variable set REFERENCE_REGISTRY -R DigiMonk73/BTCTX-StartOS -b https://community-registry.start9.com`.
Leave `RELEASE_REGISTRY` unset: the mirror then only makes a GitHub release,
and Start9 publishes to its registries from its own fork.

### MIRROR_TOKEN: pushing to BTCTX-StartOS

The release workflow copies `startos/` to DigiMonk73/BTCTX-StartOS. It needs a
token that can push there, including workflow files.

1. On GitHub: your profile picture → **Settings → Developer settings →
   Personal access tokens → Fine-grained tokens → Generate new token**.
2. Name `btctx-mirror`; expiration up to a year (note the date: the mirror
   step stops working when it expires). Resource owner: **DigiMonk73**.
3. **Repository access: Only select repositories → DigiMonk73/BTCTX-StartOS.**
4. **Repository permissions:** **Contents: Read and write** and **Workflows:
   Read and write** (the mirror carries `.github/workflows/`). Leave the rest.
5. **Generate token** and copy it.
6. In **DigiMonk73/BTCTX-MCP → Settings → Secrets and variables → Actions →
   New repository secret**: name `MIRROR_TOKEN`, paste the token, **Add secret**.
7. Check: the next release run's "mirror" job pushes a commit "Sync from
   DigiMonk73/BTCTX-MCP@…" to BTCTX-StartOS, whose Tag and Release workflow
   then tags and releases it.

Without the token, sync by hand from a clone of BTCTX-MCP:

```sh
scripts/sync-startos-mirror.sh           # clones the mirror to a temp dir, commits, doesn't push
scripts/sync-startos-mirror.sh --push    # same, then pushes the commit
```

If the mirror's Tag and Release workflow can't run (no `DEV_KEY` or
`REFERENCE_REGISTRY` there yet), release it with this repository's package:

```sh
gh release download vX.Y.Z -p btctx.s9pk -D /tmp/pkg
scripts/mirror-startos-release.sh vX.Y.Z /tmp/pkg/btctx.s9pk   # tag + release on the mirror
```
