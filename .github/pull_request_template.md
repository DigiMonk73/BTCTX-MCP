## What and why

<!-- Two or three sentences. Link the issue it finishes: Closes #N -->

## In plain words

<!-- One or two sentences for the owner, without jargon: what changes for them. -->

## How it was tested

<!-- Commands run, tests added (a fix has one that fails on the old code), anything checked by hand. -->

## Risk

<!-- What could go wrong and who would notice. Say if it changes tax figures
or what the app computes, or the database: say whether any figure moves
(none, or the plain-words before-and-after the owner approves: AGENTS.md,
"Reviews", the figures rule). The StartOS package, anything that reaches
Start9 and releases wait for the owner's "merge". "None: docs only" is a
fine answer. -->

- [ ] `docs/CHANGELOG.md` updated, if a user or maintainer would notice
- [ ] Fixes a bug: says `Closes #N`, and has a test that fails without the fix
- [ ] Fixes a `tax-figures` bug: the CHANGELOG says what was wrong, which versions and tax years, and what users should do (the release repeats it in the StartOS release notes)
- [ ] `AGENTS.md`, or the `docs/` file its map names, updated, if a rule, invariant or the way we work changed
- [ ] Review posted (independent reviewer (`AGENTS.md`, "Reviews")), every finding fixed or answered
