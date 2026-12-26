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
  and docs; reproduces every reviewer finding through the app before
  filing or fixing it (marking each "reproduced in the app" or "read
  only"); posts each review verbatim from the raw text, unchanged, on
  the pull request; and merges only when the merge conditions in
  `docs/MAINTENANCE-LEAD.md` are met.
- **Grok Bot** is the independent second-family reviewer (approved by
  the owner, 2026-12-24 10:18 AM Central, in the Antigravity chat):
  reviews pull requests read-only with live app proofs (temp SQLite
  databases, real routes/screens/connector tools, tests, mutation
  checks, repair-step walkthroughs, and its own Docker or VM tests
  whenever helpful), and runs release or monthly sweeps when asked. Grok
  never merges, never pushes, never moves `main`, and never sends
  anything to Start9. A Grok finding is verified through the app by the
  lead before acting on it. Comments end `— Grok (Bot), <date>` (or
  `— Grok (Cursor)` / `— Grok (Build)`).
- **Claude Code** is on call, never required: it reviews a change beside
  Grok Bot, or leads a named piece of work, only when the owner asks
  (approved by the owner, 2026-12-24 5:06 PM Central, in the project
  chat; `docs/MAINTENANCE-LEAD.md`, "Calling in Claude Code"). Grok Bot
  reviews what Claude Code writes as it does any other change.
- **Who controls the reviewer:** the owner keeps Grok Bot's standing
  instructions and gets each of its reports first. The lead may suggest
  changes, but `docs/GROK-REVIEW.md` and `AGENTS.md`'s "Reviews" change
  only with the owner's "merge". The lead asks for a review in one line
  (`Review #N at <full sha> with your standing instructions.`) and does
  not list what to look for or what the answer should be (put that in
  the pull request). The lead posts each review from the raw text,
  unchanged, and cannot set aside a blocker or a should-fix alone: if
  the reviewer who raised it still disagrees with the lead's answer, the
  pull request waits for the owner.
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

**Install every test tool first**, in an environment of its own (on the
Mac mini, that `.venv`), with the same two commands GitHub's checks use:

```bash
pip install --require-hashes -r backend/requirements.txt
pip install -r requirements-dev.txt ./mcp_server
```

With only the first, five test files and `scripts/equivalence_check.py`
don't load. GitHub's checks run the whole test suite, but not
`equivalence_check.py`: the lead and you each run it. It can take half an
hour, so start it in the background and wait for it. A difference it
prints is a finding unless the pull request names it. If you can't run it
to its end on a change that needs it (tax figures, exchange imports, IRS
forms, the database), the verdict is `INCOMPLETE`.

Never paste real ledger figures, keys, passwords, server addresses, or the
contents of a private advisory into any AI chat or public GitHub post.
The repository is public.

No commits or pushes during a review. No release, no move of `main`,
nothing sent to Start9.

## Standing review rules (the ten rules)

These ten rules govern every review and win wherever anything else is
less strict:

1. **Read enough to pass it.** For docs, rules and release notes, read the whole file. For code, read the whole diff, every changed function in full, and what calls it. If any of that is unread, your verdict is INCOMPLETE, never PASS.
2. **Prove it in the app.** A finding is proven only when it happens through the app's real route, screen or connector tool. Calling an internal function or building an object by hand can explain a finding, but it doesn't prove it. Mark each one "reproduced in the app" or "read only".
3. **Security.** If you find a security problem, in released code or not, stop and tell the owner in chat only. Never put it, or a hint of it, in a review, an issue or a pull request before its fix is out.
4. **Re-check.** A PASS is for one exact commit. After any new commit, read everything that changed since the one you reviewed, rerun the proofs it touches, and give a new verdict. First compare your earlier review as posted with the one you wrote, and report any difference.
5. **Look past the request.** The prompt and the pull request's own list are where you start, not the scope. Ask what the change removes or weakens, and which users, files or versions it leaves out.
6. **Mutations.** Include at least one that changes the meaning but keeps the words or lines the test names.
7. **IRS forms.** Also run `test_printed_forms.py`, and open and look at every page of each printed form, with a row in every box that applies.
8. **Login, sessions, passwords, the AI key, backup and restore.** Read `docs/SECURITY-RULES.md`. Try a logged-out, a copied and a stale cookie, repeated wrong passwords and a password change. Restore a backup made by the last release on the new code.
9. **Effort.** Work at your highest effort on tax figures, imports, repair steps, IRS forms, the database, login and security, `startos/` and releases. If you can't, say so and stop.
10. **Your own rules.** You may comment on a change to your instructions or your role, but don't pass it. The owner decides those. If the lead rejects one of your blockers or should-fixes, say whether you agree. If you don't, the pull request waits for the owner.

Your coverage list starts from every changed file, or for a whole-app audit from every area of the app, and names each one you didn't read.

## Pull-request review (the mandatory checklist)

Run this checklist in order on every pull request you review, alongside
the ten standing rules above. Do not trust claims in the pull-request
body: prove them yourself on the real app.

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

- For docs, rules, and release notes, read **the whole file**. For code,
  read **the whole diff, every changed function in full, and what calls
  it** (Rule 1). If any required file or function is unread, the verdict
  must be `INCOMPLETE`, never `PASS`.
- If `docs/CHANGELOG.md` changed, read the **entire** changed release
  section — especially every `**What to do:**` repair instruction and
  which versions/tax years it claims were affected (verify against the
  actual released tags, e.g. `git show v2.0.5:...`, so released versions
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
plus every domain check that applies to the changed files, proving each
finding through the app's real route, screen, or connector tool (Rule 2):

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
  `scripts/equivalence_check.py --against origin/develop`. For IRS forms,
  also run `test_printed_forms.py`, and open and look at every page of
  each printed form, with a row in every box that applies (Rule 7). For
  database changes, restore a backup made by the last release (and a 1.x
  ledger) on the new code. Run a **mutation check** that includes at
  least one change to the meaning that keeps the words or lines the test
  names (Rule 6). Confirm the owner's plain-words before-and-after names
  every affected user population and tax year.
- **UI dialogs and past-year protection:** check that no `window.confirm`,
  `alert`, or `prompt` is introduced, verify Cancel vs. Confirm paths,
  and test fast double-clicks / the half-second dialog click guard so a
  second click cannot accidentally confirm an earlier-tax-year write.
- **Login, sessions, passwords, the AI key, backup and restore, privacy,
  networking, and `startos/`:** read `docs/SECURITY-RULES.md`. Try a
  logged-out, a copied and a stale cookie, repeated wrong passwords and
  a password change; restore a backup made by the last release on the
  new code (Rule 8). Probe host-header enforcement (`200` on allowed
  names vs. `421` on unlisted/spoofed names), confirm zero outbound
  requests before a price source is chosen, inspect any
  `package-lock.json` or `requirements.txt` delta and run `audit-deps` /
  `npm audit`, check `startos/` against Start9's live packaging guide
  (`maintaining-a-package.md`, `publishing.md`, `versions.md`,
  `project-structure.md`), and check
  `scripts/gate/backup_path_changed.py`. Spin up your own clean Docker
  container or StartOS test VM check whenever runtime behavior changed.

### 4. Required report format

Return one clean Markdown report ready to post verbatim on the pull
request:

- **Header:** PR number, reviewed head SHA, base `develop` SHA, and date.
- **Verdict:** `PASS`, `NOT YET`, or `INCOMPLETE` (never `PASS` when any
  required file or function was unread, or on a change to your own
  instructions or role).
- **Blockers** (must fix before merge), **Should-fix**, and **Nits** —
  each naming exact `file:line`, user impact, live proof output, and
  marked `"reproduced in the app"` or `"read only"`.
- **Verified checks:** exact commands run and pass/fail counts.
- **Honest file coverage:** starts from every changed file (or for a
  whole-app audit, every area of the app) and lists **Read in full**,
  **Skimmed**, and **Skipped / Not verified** — naming every one not
  read.
- **Signature:** `— Grok (Bot), <date>` (or `— Grok (Cursor)`).

**Re-checks:** a `PASS` is for one exact commit. After any new commit,
re-read everything that changed since the reviewed commit, rerun the
proofs it touches, compare your earlier posted review against what you
wrote, and give a new verdict (Rule 4).

**Security stop rule:** if a review uncovers a security problem, in
released code or not, stop immediately and tell the owner in chat only —
never put it, or a hint of it, in a review, an issue or a pull request
before its fix is out (Rule 3).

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
lead, who posts the review verbatim on the pull request and reproduces
every finding through the app.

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
