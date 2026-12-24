# Releasing

Read before any release step, and before `main` moves. 2.0.0 is
released (2026-10-31), so the paragraph on 2.0's pre-releases and its
release is history, kept as it was.

Moved word for word from `AGENTS.md` on 2026-11-04 (#903); `AGENTS.md`
now keeps a map of where each part lives. Where the text below says
"this file", it means `AGENTS.md` and the files its map names, and a
section named in quotes ("Branches", "Reviews") is found through that
map.

## Releasing

Full steps, the package version and the signing/mirror secrets:
`docs/STARTOS-PACKAGE.md`. In short:

2.0's pre-releases and its release follow `docs/spec/2.0-accounts.md`,
7.4's B10a and B10b: their version bumps go into `2.0`, not
`develop`; a pre-release, an alpha and later a beta (#251's decision
28), is published from `prerelease/v2.0.0-alpha.N` or
`prerelease/v2.0.0-beta.N`; and for the release, `develop` takes
nothing from the last `develop` merge until `2.0` is in it. A
pre-release's `VERSION` is `2.0.0-alpha.N` or `2.0.0-beta.N`, its
`current.ts` the same with `:0` (never a package-only revision: a fix
is the next pre-release), and `release.yml` publishes it as `release/`
does a release, but as a GitHub pre-release (the Mac app "BitcoinTX
Preview", the image's own tag only, the connector `btctx-mcp==2.0.0aN`
or `2.0.0bN`), with no mirror and no Start9 step:
`scripts/release-version.sh`, `image-tags.sh` and `mac-app.sh` hold
the rules.

1. In a pull request of its own into `develop` ("Branches"): bump
   `VERSION`, the version in
   `desktop/BitcoinTX.spec`, the image tag in
   `startos/startos/manifest/index.ts`, `startos/startos/versions/current.ts`
   and `mcp_server/pyproject.toml` (`backend/tests/test_versions_agree.py`
   fails until they agree), then the version the README names (three
   places), `docs/ROADMAP.md`'s "Now" and the two issue forms' examples
   (`.github/ISSUE_TEMPLATE/`), and run `make prices` (the hourly price
   history's new hours; the release refuses one more than 14 days old).
   Move the CHANGELOG's Unreleased section to the
   version and clear the ticked items from `docs/ROADMAP.md`. A new tax
   year's forms take the next patch version, as any maintenance update
   does (the owner, 2026-11-14, on #972). The StartOS release notes
   (`current.ts`) follow Start9's rule (what a user observes, never how)
   and ours in `startos/AGENTS.md`: each `tax-figures` fix, what was
   wrong, which tax years, what to do. Once it has merged, wait for CI on
   `develop`. Run `docs/AGENT-TESTS.md` (an agent on a StartOS VM) on that
   commit's CI artifacts; a blocker FAIL stops the release. First the
   start-cli that packs and installs the package is the one CI pins, and the VM runs
   the newest StartOS the release supports (its update asks for the StartOS
   password: the owner's; `docs/STARTOS-PACKAGE.md`, "Watching Start9"). Meanwhile an
   independent reviewer (`AGENTS.md`, "Reviews"), one that didn't write the release, reads every doc
   against what it ships (owner's rule, 2026-10-10): the READMEs,
   `startos/instructions.md`, the store descriptions
   (`startos/startos/manifest/i18n.ts`), the actions' text
   (`startos/startos/i18n/dictionaries/`), `mcp_server/AI_SETUP.md` and
   the AI guide (`guide.py`), `docs/`, `SECURITY.md`, the app's on-screen
   text (Settings, the form hints, `frontend/src/utils/aiSetup.ts`), and
   the CHANGELOG's new section against the pull requests merged since the
   last release, with the StartOS release notes (`current.ts`) against
   it. Anything stale is fixed by pull request before step 2: nothing is
   released, or sent to Start9, with stale docs. Such a fix changes
   wording only, so the agent tests aren't run again; a change to what
   the app or the connector does isn't a docs fix.
2. Fast-forward `main` to GitHub's `develop` ("Branches") and push: `.github/workflows/image.yml`
   publishes `ghcr.io/digimonk73/btctx-mcp:vX.Y.Z` (never overwritten) and
   `:main`.
3. Push a branch `release/vX.Y.Z` from `main`, and delete it once the
   release is out: `.github/workflows/release.yml` builds the
   macOS `.dmg` + `.zip` and `btctx.s9pk` (signed with the `DEV_KEY` secret if
   set), publishes the AI connector to PyPI as `btctx-mcp==X.Y.Z` (trusted
   publishing, GitHub environment `pypi`, no token; skipped for `-N`
   revisions), creates the tag and one GitHub release (with `SHA256SUMS` of
   its files and a GitHub build attestation of each: once it's out, check
   one file with `gh attestation verify`, as the README shows), and pushes
   `startos/` to DigiMonk73/BTCTX-StartOS's `main` if the `MIRROR_TOKEN`
   secret is set.
   There, Start9's Tag and Release workflow tags it `v<upstream>_<revision>`
   and releases it (needs the mirror's `DEV_KEY` secret and
   `REFERENCE_REGISTRY` variable). Until this step's tag exists, the Setup
   prompt's link to `blob/vX.Y.Z/mcp_server/AI_SETUP.md` answers 404:
   expected during the gate, not a finding (2.0.1, 2.0.2).

   **When a job of that run fails from outside** (not from the commit):
   re-run only what didn't finish, on the same commit, with
   `gh run rerun <run id> --failed`. It runs the failed and the
   cancelled jobs and what waited for them, never a job that passed, so
   PyPI and the image are not published twice. Never push the branch
   again. Nothing is tagged or released until the Mac and StartOS builds
   have both passed. The cases seen so far, and one worked out ahead:
   - **The Mac job is "cancelled" after about 15 minutes with no step
     run**: GitHub had no Mac runner for it (#1101). Its page says "The
     job was not acquired by Runner of type hosted even after multiple
     attempts". Nothing of ours can shorten it: re-run as above. Each
     try waits those 15 minutes again and can end the same way (both
     re-runs in December 2026's shortage did, 15 hours after their
     first tries): leave time between tries, and
     if [githubstatus.com](https://www.githubstatus.com) reports a
     problem with Actions or its macOS runners, wait for it to clear.
   - **The Mac job fails at "Unsigned .dmg and .zip"**: the step prints
     why. If it is `hdiutil verify failed on … and on a fresh copy of
     it`, neither the image nor a copy of it passed (#1096,
     `scripts/mac-app.sh`): re-run as above once, and if it fails
     again, stop and read the step's output, since the image may be
     broken. Any other failure of that step is read first.
   - **The attestation's signing service is down** (Sigstore, at
     2.0.1: the PyPI and release jobs passed on the third try, with the
     first try's Mac and StartOS builds): re-run as above once it
     answers.
   - **The PyPI job fails with "File already exists"** (#1108; worked
     out ahead, never seen): an earlier try uploaded the connector's
     wheel, or the wheel and the source archive, before it failed. The
     upload is that job's last step and sends the wheel first; a re-run
     builds both again, never byte for byte the same, and PyPI refuses
     a file's name a second time with other content. So the re-run is
     safe (nothing is published twice, nothing on PyPI is replaced) but
     can't pass. Look at the version's files on
     pypi.org/project/btctx-mcp: with the wheel there, the connector is
     published (`uvx` and `pip` install the wheel), so don't re-run
     for that job's sake (a later re-run for another job runs it
     again too, and it fails the same way, harmlessly), say on the
     release's issue which files PyPI has, and go on: the tag, the
     release and the mirror don't wait for PyPI. The run stays red
     though the release is complete. A source archive that is missing
     isn't added by hand: no token exists, and PyPI trusts only this
     workflow. With nothing there, the failure was another one: read
     it.
4. Once Start9 has forked the mirror, a release reaches them **only as a
   pull request** from the mirror's `main` to their fork: nobody but Start9
   can change the fork, and the mirror is never edited by hand. The release
   run opens an issue here, "Send vX.Y.Z to Start9", with the one-click link
   and steps for the owner; or open it yourself with the owner's OK
   (`gh pr create -R <fork> --head DigiMonk73:main`, the fork from
   `scripts/start9-pull.sh --fork`). Its description gives, for each AI
   agent that wrote any of it, three lines of their own:
   `harness: claude-code`, `model: claude-opus-5-5`, `effort: high`, read
   from the commits it carries (`scripts/start9-models.sh` prints them;
   Start9's `publishing.md`, "The Pipeline"; `docs/STARTOS-PACKAGE.md`).
   While a pull request of ours is still open there, it carries the new
   release too, and no "Send" issue is opened; if the release brings an
   agent its description doesn't name, an issue gives every agent's lines
   to put there. Any issue or notice we write about an open pull request on
   Start9's fork names it in plain words only (never `owner/repo#N`, `#N`,
   `GH-N`, or a direct pull-request URL), so GitHub leaves no backlink on
   Start9's thread and never links to the wrong issue here
   (`docs/START9.md`, #1129, #1177).
5. Check the landing page (DigiMonk73/btctx-site: `index.html`, screenshots in `img/`). Its
   download buttons, release-notes link and Docker `:latest` follow the
   release by themselves; its words don't. Update what the release made
   wrong (action names, StartOS steps, features) in a commit there, shown
   to the owner first: it's public. The pictures too, every release: run
   `make site-shots` (AGENT-TESTS REF-1 already took them), put the changed
   ones in `docs/images/` by pull request (the README's) and in btctx-site's
   `img/`, then fast-forward `main` to `develop` (docs only, see Branches),
   since GitHub shows the README from `main`: so the two always match.
   Then the release's fixture database, by pull request (#1018):
   `.venv/bin/python backend/tests/fixtures/make_reference_2x_db.py --release vX.Y.Z`
   saves the reference test ledger as the release's own code wrote it, so
   the next migration has a ledger of every 2.x release to upgrade
   (`test_reference_2x.py`; `docs/TESTING.md`).
6. **Bring the lead's brief up to date** (the owner, 2026-11-04; since
   2026-12-02 the lead keeps going instead of handing over to a new
   one). Once the release is out and sent to Start9, the maintenance
   lead rewrites #41 (dated), edits #869's comment "Kickoff prompt for
   the lead session" in place, closes the release's umbrella issue and
   opens the next one: `docs/MAINTENANCE-LEAD.md`, "At each release".
   2.0.4, the last release run from the Mac mini, hands over to the
   project instead: that file's "The switch after 2.0.4".

The mirror (DigiMonk73/BTCTX-StartOS) is the repo Start9 forks into
Start9-Community; their fork is then the package's upstream for the
registry. The mirror is generated: never edit it directly, change `startos/`
here. It is `startos/` as it is, but for the image's digest, which the
sync writes beside the tag in the mirror's manifest when a version first
reaches the mirror, and stops without (`docs/STARTOS-PACKAGE.md`, "The
image's digest"). It updates at releases (plus a `next` branch kept by Start9's
`syncNext` workflow), and **stays current between them** (owner's rule): when
a change to `startos/` is docs only (its root-level `*.md`), fast-forward
`main` and run `scripts/sync-startos-mirror.sh --push` right away. The
mirror's Tag and Release ignores root-level `*.md`, so nothing is rebuilt;
check the sync's commit lists only those files. Anything else in `startos/`
(code, `icon.*`, `assets/`, workflows) waits for a release. Once Start9 has
forked, such a sync also needs its pull request to their fork (or rides in
one of ours still open), or Start9 never gets it; its description, or the
open one's, names the agents (`scripts/start9-models.sh`, step 4). Before a release, bring
Start9's changes to their fork back into `startos/` with
`scripts/start9-pull.sh` (`--apply` on a branch cut from `develop`, then a
pull request into `develop`), or the sync undoes them;
the release workflow's first job stops if you haven't (`--check`). By hand: `scripts/sync-startos-mirror.sh --push`;
if the mirror's own workflow can't release,
`scripts/mirror-startos-release.sh vX.Y.Z <path to btctx.s9pk>`. If
`MIRROR_TOKEN` expires, the mirror job skips with a notice (renewal:
`docs/STARTOS-PACKAGE.md`).
