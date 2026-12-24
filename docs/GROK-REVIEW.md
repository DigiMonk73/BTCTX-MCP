# Grok's review manual

The independent reviewer's manual for BitcoinTX. A fresh Grok Bot,
Cursor, or Grok Build session can run a thorough pull-request review, a
release pass, or a monthly sweep from this file alone. The rules it
points at live in `AGENTS.md` ("Reviews") and the files its map names
(`docs/HOW-CHANGES-FLOW.md`'s "Who does what" and "Bugs and security,"
`docs/TAX-INVARIANTS.md`, `docs/SECURITY-RULES.md`, `docs/RELEASING.md`,
`docs/START9.md`). It restates no rule in full: each section names what
to check and prove against them.

`docs/archive/HARDENING_FINDINGS.md` is a record of past findings, not this
routine. `docs/PRIVACY_AUDIT.md`'s first table, with the notes under it, is the checklist for area 3.

## Who does what

- **Antigravity** is the maintenance lead and developer (approved by the
  owner, 2026-12-24 10:18 AM Central, in the Antigravity chat): writes
  code, tests, dependency updates, StartOS packaging, VM tests, releases,
  and docs; checks every reviewer finding in the code; posts the review
  verbatim on the pull request; and merges once the review passes and
  any owner gate is met.
- **Grok Bot** is the independent second-family reviewer (approved by
  the owner, 2026-12-24 10:18 AM Central, in the Antigravity chat):
  reviews pull requests read-only with live proofs (temp SQLite
  databases, tests, mutation checks, repair-step walkthroughs, and its
  own Docker or VM tests whenever helpful), and runs release or monthly
  sweeps when asked. Grok never merges, never pushes, never moves
  `main`, and never sends anything to Start9. A Grok finding is verified
  in the code by the lead before acting on it. Comments end
  `— Grok (Bot), <date>` (or `— Grok (Cursor)` / `— Grok (Build)`).
- **Claude Code** may still be called in by the owner as an extra
  reviewer or developer when needed (for example on final IRS forms or
  database migrations).
- **Nobody quotes the owner on GitHub**, Grok included: an approval or
  a decision is written as its date, time and place and what was
  decided, in your own words (`AGENTS.md`, "Public, and on GitHub").
- **Grok Build** may also be used as a spare workshop only when the
  owner names one job, outside the money path, the doors (login and
  security), the database, and StartOS: not in the files of monthly
  areas 1–4 below, nor the database's (`backend/migrations/`,
  `backend/migrate.py`, `backend/database.py`, `backend/models/`). Every
  Grok-written change gets an independent review, and Grok never reviews
  its own change. A Grok session connected to the owner's BitcoinTX (the
  AI connector) is the owner's own use: never a review or a fix there.
- After each monthly or release sweep, the lead records it on issue #41:
  the area or release, the date, how many findings were confirmed and
  how many were not, and the next area. No separate scorecard file.

Do not name model versions or speed tiers in this file. They go stale.

## Before you start

`git fetch`, and read the exact commit or pull-request head against
`origin/develop` (never a stale checkout). Use temporary SQLite
databases, clean scratch checkouts, Docker containers, `make preview`,
or the StartOS test VM only. Never touch the owner's real Mac ledger,
real backups, or live StartOS server. On the Mac mini the Python to
trust is the repo's `.venv`.

Never paste real ledger figures, keys, passwords, server addresses, or the
contents of a private advisory into any AI chat or public GitHub post.
The repository is public.

No commits or pushes during a review. No release, no move of `main`,
nothing sent to Start9.

## Pull-request review (the mandatory checklist)

Run this checklist in order on every pull request you review. Do not
trust claims in the pull-request body: prove them yourself on the real
code.

### 1. Scope, diff, and hygiene

- Check `git diff --name-status origin/develop <head>` and
  `git diff --check origin/develop <head>`. Confirm every changed file
  belongs to the task and no stray binary, secret, lockfile drift, or
  invisible Unicode character snuck in.
- Verify commit trailers (`Agent-Harness`, `Agent-Model`,
  `Agent-Effort`) and check that commit messages and pull-request text
  have no unintended closing keywords (`Closes`/`Fixes`), no owner
  quotations, no local machine paths, no private data, no `"several"`
  wording violations (`test_disclaimer.py`), and no outside-repository
  backlinks (`owner/repo#N`, `#N`, `GH-N`, or direct Start9 PR URLs;
  `docs/START9.md`).
- Confirm CI status on the exact reviewed head SHA.

### 2. Full reads — never skip docs, repair steps, or translations

- Read **every** changed file's diff in full.
- If `docs/CHANGELOG.md` changed, read the **entire** changed release
  section — especially every `**What to do:**` repair instruction and
  which versions/tax years it claims were affected (verify against the
  actual released tags, e.g. `git show v2.0.4:...`, so released versions
  are never confused with unreleased `develop`).
- If `startos/startos/versions/current.ts` or
  `startos/startos/i18n/` changed, read **all five languages**
  (`en_US`, `es_ES`, `de_DE`, `pl_PL`, `fr_FR`) and check
  sentence-for-sentence parity (every repair warning, caveat, and screen
  name must appear in all five languages, with English app UI labels
  preserved and StartOS's own tab/action labels localized).

### 3. Live verification — prove every claim on real code

Run the relevant test suites (`pytest`, frontend `npm test` / `tsc`,
`startos/` `format:check` / `lint` / `tsc` / bundle / `check-manifest`)
plus every domain check that applies to the changed files:

- **Repair-step walkthrough (mandatory whenever CHANGELOG or StartOS
  notes tell users how to fix a ledger):** seed a temporary SQLite
  database using the *old* released code's buggy behavior, switch to the
  pull request's code on that same database, follow the written repair
  steps **literally word for word** (in the exact order written), and
  compare the resulting balances, lots, and Form 8949 / Schedule D
  figures field by field against a fresh import on the fixed code. Watch
  specifically for double-counted rows, refused deletions (delete newest
  first), hand-edited fields lost on re-import, and the opposite-case
  file that should be left alone.
- **Tax figures, exchange imports, IRS forms, or database changes:** run
  `test_seed_ledger.py`, `scripts/independent_figures.py --compare`, and
  `scripts/equivalence_check.py --against origin/develop` (for database
  changes, also test backup and restore of a 1.x ledger). Run at least
  one **mutation check**: temporarily break the fix in a scratch copy
  and prove the new test fails. Confirm the owner's plain-words
  before-and-after names every affected user population and tax year.
- **UI dialogs and past-year protection:** check that no `window.confirm`,
  `alert`, or `prompt` is introduced, verify Cancel vs. Confirm paths,
  and test fast double-clicks / the half-second dialog click guard so a
  second click cannot accidentally confirm an earlier-tax-year write.
- **Security, privacy, networking, and `startos/`:** probe host-header
  enforcement (`200` on allowed names vs. `421` on unlisted/spoofed
  names), confirm zero outbound requests before a price source is
  chosen, inspect any `package-lock.json` or `requirements.txt` delta
  and run `audit-deps` / `npm audit`, check `startos/` against Start9's
  live packaging guide (`maintaining-a-package.md`, `publishing.md`,
  `versions.md`, `project-structure.md`), and check
  `scripts/gate/backup_path_changed.py`. Spin up your own clean Docker
  container or StartOS test VM check whenever runtime behavior changed.

### 4. Required report format

Return one clean Markdown report ready to post verbatim on the pull
request:

- **Header:** PR number, reviewed head SHA, base `develop` SHA, and date.
- **Verdict:** `PASS` or `NOT YET`.
- **Blockers** (must fix before merge), **Should-fix**, and **Nits** —
  each naming exact `file:line`, user impact, and the live proof output.
- **Verified checks:** exact commands run and pass/fail counts.
- **Honest file coverage:** list what you **Read in full**, **Skimmed**,
  and **Skipped / Not verified**. Never leave an unread section silent.
- **Signature:** `— Grok (Bot), <date>` (or `— Grok (Cursor)`).

**Security stop rule:** if a review uncovers an unfixed security
vulnerability in already-released code, stop immediately and tell the
owner privately in chat only — never post it in a public pull-request
comment, board, or issue.

## Release pass

When the owner asks, before a release (a second set of eyes, not a
release gate), read what changed since the last release tag
(`git log --oneline $(git describe --tags --abbrev=0 origin/main)..origin/develop`;
tags look like `v1.2.8`; for a 2.0 pre-release,
`git log --oneline $(git describe --tags --abbrev=0 --match 'v*' origin/2.0)..origin/2.0`,
whose tags look like `v2.0.0-beta.1`). App
code, the database, prices, auth, backup, the connector, and `startos/`.
Skip a file that only moved words, except the StartOS release notes and
the instructions a user follows.

For each change, ask:

- Does it do what the pull request says?
- What happens when a step fails halfway?
- What can a logged-out, copied, or stale cookie still do?

Report what you did not read.

## Monthly pass

One area, then the next, then start over. Not the whole repo. The owner
names the area (the latest pass on #41 says which is next); if not, ask.

1. **Money.** `backend/services/transaction.py`,
   `backend/services/tax_time.py`, the account book
   (`backend/services/account.py`), the coins chosen
   (`backend/services/chosen_coins.py`, `transfer_coins.py`), the
   past-year question (`past_years.py`, `year_changes.py`,
   `past_year_writes.py`, `recalculated_by.py`),
   `backend/services/reports/form_8949.py`,
   `backend/services/reports/reporting_core.py`, and the reference ledger
   (`testdata/reference_ledger.json`, `scripts/independent_figures.py`).
   Check the tax invariants in `docs/TAX-INVARIANTS.md`. A recalculation must be
   rebuildable from the Transaction row and the coins it chose. Dates use the tax timezone.
   Nothing prices at $0.
2. **Doors.** `backend/session_auth.py`,
   `backend/services/login_throttle.py`,
   `backend/services/first_run.py`, `backend/services/backup.py`,
   `backend/services/ai_key.py`, `backend/body_limit.py`,
   `backend/security_headers.py`, and `get_current_user` in
   `backend/main.py`. Login, logout, a copied cookie, a password change,
   restore, the Mac AI key file, and request size. The Mac app answers
   only at `127.0.0.1`, `localhost`, or `[::1]`. The AI key is a bearer
   token on `AI_KEY_ROUTES` only.
3. **Prices and what leaves the machine.**
   `backend/services/hourly_prices.py`,
   `backend/services/price_history.py`, `backend/services/price_files.py`,
   `backend/services/outbound.py`, `backend/services/mempool_trust.py`.
   No request names a day or an hour. Nothing is asked until a price
   source is chosen. A stored day or hour never changes. A sub-cent or
   non-numeric price is not stored. Every outside request is in
   `docs/PRIVACY_AUDIT.md`'s first table, with the notes under it.
4. **StartOS.** `startos/`, including `instructions.md` and the release
   notes in `startos/startos/versions/current.ts`. Check them against
   Start9's published guide (`start-technologies` on `live-docs`, or
   <https://docs.start9.com/packaging>). The guide wins for the package.
   Do not describe the service as on Tor or the public internet. The user
   chooses where an interface is reachable.
5. **Imports and the connector.** `backend/services/csv_import.py`,
   `csv_choices.py`, `backend/services/river_import.py`, the import from
   any exchange (`exchange_import.py`, `exchange_mappings.py`,
   `exchange_cells.py`, `exchange_kraken.py`,
   `backend/routers/exchange_import.py`),
   `backend/services/entry_import.py`,
   `mcp_server/btctx_mcp/server.py`, `mcp_server/btctx_mcp/guide.py`,
   `AI_KEY_ROUTES`, and the CSV BitcoinTX writes
   (`backend/services/reports/safe_text.py`, `csv_text`). A CSV cell
   BitcoinTX writes never starts a formula. One transaction per row. The
   connector's tools and the routes the AI key may call have to match. The
   AI key's first edit, delete or recalculation in an hour is preceded by a
   copy (`_copy_before_ai_changes`, `backend/routers/transaction.py`), and
   so is an import holding a row dated before the ledger's latest, which
   recalculates it (#414); any other import makes none (the connector
   offers `backup_ledger`). A past-year change the AI key confirms makes a
   fresh copy first, whatever the hour (#352).

## How to report

In the chat, in plain words (or in the Pull-request review format above):
what is wrong, exact file and line, who it hits, how serious, the live
proof output, and what you did not check. The owner relays it to the
lead, who posts the review verbatim on the pull request and verifies
every finding in the code.

A confirmed bug becomes a public issue. A security problem is told to the
owner in the chat only. The lead files a private draft advisory. Do not
open a public issue or a pull-request comment for an unfixed security
problem.

## A small fix

Only when the owner names that job, and only outside the money path, the
doors, the database, and StartOS. One function and a test that fails on
the old code. Its own pull request into `develop`, then stop. Grok never
merges. The session that wrote the change does not approve it.

## Do not

- Scan all five areas in one session.
- Review a change you just wrote.
- Test on the real ledger.
- Put this checklist into `AGENTS.md`.
- Invent a price, a form rule, or a StartOS behavior you did not read.

The kind of miss this pass is for: a step that saves a new secret before
the file that holds it is written, so a failed write leaves the app
running with a secret the client no longer has; and a size check that
trusts a signed cookie without asking whether that session is still open.
