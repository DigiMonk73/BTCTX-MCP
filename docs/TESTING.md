# Testing

Every layer runs **without internet and without a running server**: tests use a
temporary SQLite database, an in-process test client, and stubbed BTC prices
(set `BTCTX_LIVE_PRICES=1` to hit the real price APIs). Nothing ever touches
your real database.

## One-time setup

```bash
pip install --require-hashes -r backend/requirements.txt
pip install -r requirements-dev.txt ./mcp_server
cd frontend && npm ci && cd ..
make hooks          # installs the pre-push gate
```

## The layers

| Layer | Command | What it proves | Time |
|---|---|---|---|
| Lint | `make lint` | Python: ruff with all Pyflakes rules (undefined names, unused imports/variables), bare `except`, and in the app code modern syntax (`list[str]`, `X | None`) and a size limit per function (complexity 10, 12 branches, 50 statements, 6 returns; `docs/CODE_STYLE.md`). Frontend: ESLint with zero warnings and a size limit (complexity 15 per function, 400 lines per file; tests exempt) + TypeScript + Vitest unit tests (`src/**/*.test.ts`: form ↔ API mapping, local time, the AI setup prompt, River rows, dashboard totals, the transaction list's pages, server error messages; and in jsdom, `*.test.tsx` beside their components, mounted against a stubbed server with `src/test/`'s helpers: the transaction form, its account pickers and coin picker, Settings' accounts, the import from an exchange, the past-year question, the dashboard…) | secs |
| Unit + integration | `make test-fast` | Every test but the slow ones (backend and MCP server), on every core: FIFO lots, gains, fees, holding period, 1099-DA boxes, tax timezone, imports, IRS templates, the printed forms read back (`test_printed_forms.py`), auth, the AI key, MCP tools | ~3 min |
| Full suite | `make test` | Adds the slow tests (`@pytest.mark.slow`): 250-transaction stress tests, the property tests' long runs, and every reference row saved again (#352) | ~6 min |
| Smoke | `make smoke` | Starts the **real server** and walks it like a user: login → buy → move to cold storage → sell → MCP import → every report → logout | ~15 s |
| Click-through (e2e) | `make e2e` | Playwright drives the real UI in Chromium, in Chicago and Tokyo time: first run, login, every transaction type, edit/delete, the list, dashboard figures, River and CSV imports and the import from any exchange, every report download, Settings and its wallets, exchanges and banks, the past-year question, the coin picker, the widgets. Each test gets its own server on a temp database with stubbed prices | ~20 min (one worker) |
| Docker | `make docker-smoke` | Builds the image from this checkout and runs CI's container checks on it locally: each base image's tag against its digest's release (#1008), first-run setup code, smoke test, data on `/data`, the app as its own user `btctx`, health, maintenance CLI, and the timezone rules from the pinned `tzdata` alone, never Debian's beside it (#889). `scripts/docker_update_check.sh <image>` runs CI's update from the published 1.2.8 image, whose `/data` is root's (#202) | ~5 min |
| Dependency audit | `make audit-deps` | No known-vulnerable Python/npm packages | secs |
| Everything but e2e | `make check` | lint, test, smoke, audit-deps (run `make e2e` separately) | ~7 min |
| Agent release tests | `docs/AGENT-TESTS.md` | An AI agent (or a person) runs the packaged app on a StartOS VM, before each release: install, actions and tasks, the update from the last release, backups, price sources, TLS, a real MCP client, and the Mac app, against a 14-transaction ledger with every figure known | ~4 h |
| The gate's sign-in and password pages | `scripts/gate/pages.py <candidate image>` | The release gate's AUTH-1 to AUTH-3, BAK-2, BAK-3, SEC-8 and END-2 (#935), by Playwright against the candidate's own Docker image on `127.0.0.1`, set up as StartOS sets it up, with test logins: PASS or FAIL per step with what it saw. Refuses any other host; checks the owner's ports (8765, 8767) before and after; removes its container and volume. Not in CI: it needs the candidate's image | ~1 min |

## When they run

- **Before every `git push`** (`.githooks/pre-push`): first the branch
  rules (`.githooks/branch-rules.sh`: AGENTS.md, "Branches"), then lint, static
  Docker/StartOS checks (`backend/tests/pre_commit_tests.py`), fast tests
  (on every core, as `make test-fast`; the first failure stops them),
  smoke, frontend lint + type check + Vitest (if `frontend/node_modules`
  exists), StartOS package format check (`npm run format:check`), then type
  check, lint and bundle (the SDK's `make javascript/index.js`, which from
  start-sdk 3.1.0 formats instead of checking) and manifest check (if `startos/node_modules`
  exists and `start-cli` is on `PATH`). A failure blocks the push. Emergency bypass:
  `git push --no-verify`.
  In a Claude Code cloud session (root, git 2.43, npm's and Docker's
  `*_proxy` variables set) the hook passes as it does on a Mac; there,
  run `npm ci` in `frontend/` before pushing a change that touches
  `frontend/`, or the frontend checks are skipped. The cloud has no
  `start-cli`: the StartOS package checks run in CI and on the Mac mini,
  and the Mac-only tests on a Mac.
- **On GitHub, every pull request and every push to `develop`, `main` or `2.0`** (`.github/workflows/ci.yml`; once per change, not again for the branch push), the full set: the
  full Python suite on 3.13 (the server's everywhere it runs), split across
  three machines with a guard that every test ran once ("The Python suite
  across machines", below), the AI connector's tests on 3.11 (the oldest
  it accepts), the lint and the tests that read the docs, frontend build,
  smoke test, click-through tests (Chromium and WebKit), Docker image build
  + smoke test against the running container, dependency audit, StartOS
  package checks and an x86_64 `btctx.s9pk` packed from this commit's
  image.
  - **A pull request runs what its change needs** (#985,
    `scripts/ci_changes.py`, which `backend/tests/test_ci_changes_985.py`
    holds to its rules): one changing only docs (Markdown outside
    `backend/`, `frontend/`, `startos/`, `testdata/` and `desktop/`, or
    anything under `docs/`) runs the lint and the tests that read the docs
    in a few minutes, and skips the rest; one that changes nothing the
    click-through tests can see (docs, `startos/`, `mcp_server/`,
    `desktop/`, `.github/` but `ci.yml`) skips them. A path the script
    doesn't name runs every job (into `2.0`, all but the medium set's
    three), and a push runs everything. A file moved counts as both its
    paths, and the base branch's copy of the script decides. "CI passed"
    counts a skipped job as passed only when the script said this change
    may skip it.
  - A pull request into `2.0` (and only there) runs the
    **medium set**: all of that except the click-through tests, the
    Docker image and the StartOS pack, so a night's batch ran side by
    side. Every merge into `2.0` starts the full set on the result; a
    newer run there cancels the older, so the last run tests every change
    merged (a cancelled run's red "CI passed" isn't a failure). Every
    other pull request (into `develop`, `main` or any other branch) runs
    the full set, less what its change doesn't need. `staging`, which had the medium set too, is retired
    (#901). AGENTS.md, "Branches".
- **Weekly, on Mondays** (from `main`, since GitHub runs a schedule only
  from there): `start9-watch.yml`
  (`scripts/start9-watch.sh`) opens an issue for
  what Start9 changed that the StartOS package must follow: a newer start-sdk
  or start-cli, a StartOS or start-registry release, changes to their
  packaging guide or shared package workflows, a failed build on the mirror
  or their fork, changes on their fork not taken back (docs/STARTOS-PACKAGE.md,
  "Watching Start9"). Hours later `monday-report.yml` writes the week's one
  issue of what needs attention (docs/MAINTENANCE.md, "Scheduled checks").
- **Weekly, and daily in December and January:** `irs-forms-watch.yml`
  opens an issue when the IRS publishes new draft forms (to ship as the
  preview) or the final forms for a new year.
  Monthly, `price-history-watch.yml` checks that Bitstamp still gives every
  year of the hourly price history as fingerprinted, and opens an issue if not.
- **On the same runs** (or manually from the Actions tab), not a required check: builds the macOS
  app, launches it, checks its API answers on its own port (`127.0.0.1:8765`;
  a 2.0 pre-release's "BitcoinTX Preview" on one of its own) with its data in
  its own folder (`scripts/mac-app.sh`), and attaches the
  zipped `.app` and an unsigned `.dmg` to the run; `audit-macos` audits the
  Mac app's dependency locks.
  A Mac job that ends "cancelled" is one of two things, told apart by
  the note on the job's page (or
  `gh api repos/DigiMonk73/BTCTX-MCP/check-runs/<job id>/annotations`).
  With no note, or with "Canceling since a higher priority waiting
  request for ci-… exists", a newer run of the same pull request or
  branch took its place: our own rule, nothing to do. With "The job was
  not acquired by Runner of type hosted even after multiple attempts",
  after about 15 minutes and no step run, GitHub had no Mac runner for
  it (#1101): nothing in the change or in `ci.yml` causes that (the Mac
  jobs have no time limit of ours), and `gh run rerun <run id> --failed`
  runs again the jobs that failed or were cancelled, never one that
  passed. A session re-runs only its own pull request's newest run: a
  re-run of an older one takes a place in line and can cancel the
  newer.

## The Python suite across machines

CI runs each Python version's suite as three shards, each on a machine of
its own (#814):

- `pytest -n auto --dist loadgroup --shard 2/3` runs shard 2 of 3 here, as
  CI does. A shard runs whole test files, shared out by how long each took
  on CI (`backend/tests/test_durations.json`) so the shards end together; a
  file not timed yet counts as the average one (`backend/tests/shards.py`).
  It runs them in the order the whole suite does, so a test that leaves
  something behind still runs after the tests it would upset.
- Each shard also collects the whole suite in a run of its own, and records
  what it ran (`--ran-list`). The guard job (`scripts/check_test_shards.py`)
  fails "CI passed" unless every test collected ran in exactly one shard, so
  no test drops out unseen.
- Each run's guard hands out its timings as the artifact `test-durations`.
  When one shard takes much longer than the others, bring a full run's in by
  pull request: `gh run download <run id> -n test-durations -D backend/tests`.
- Keep each test under about a minute on CI, so no shard waits on one: split
  a long one into parts that run side by side, each checking its share
  (`test_saved_again_unchanged_352.py`'s rows, `test_invariants_property.py`'s
  examples). A module with a long setup can keep its tests on one worker,
  so the setup runs once (`pytestmark = pytest.mark.xdist_group(...)`, which
  `--dist loadgroup` honours: `test_printed_forms.py`).

## Writing a new test

Tests for a bug fix should fail on the old code and pass on the new one. Use
the shared fixtures in `backend/tests/conftest.py`:

```python
def test_my_fix(emptied_ledger):           # logged-in client, temp database, no transactions
    r = emptied_ledger.post("/api/transactions", json={...})
    assert r.status_code == 200
```

That database is one for every test a pytest-xdist worker runs, and the
worker is handed tests one by one, not file by file. So a test that saves
transactions takes `emptied_ledger` (the ledger emptied before it and
after it; `pytestmark = pytest.mark.usefixtures("emptied_ledger")` for a
whole file) or a database of its own (`fresh_app`); `auth_client` alone
is for a test that saves none, or whose file has a fixture of its own
that empties the ledger afterwards. A test that leaves transactions
behind fails by name (`_no_rows_left`, #1074).

Mark anything slower than ~5 s with `@pytest.mark.slow`.

"This tax year" is pinned to 2009 in the tests (`tax_time.current_tax_year`,
`conftest.py`), so no save meets the past-year warning by chance; a test of
the warning sets the year with the `tax_year` fixture (`tax_year(2026)`). A
click-through spec that writes into an earlier tax year meets its 409 and
confirms it: `createTx` and `sendConfirmed` for the API, `saveForm` for the
form (`e2e/fixtures.ts`).

## Property tests and golden years

- `backend/tests/test_invariants_property.py` (Hypothesis): random valid
  ledgers must keep the tax invariants (balances = lots, gain = proceeds −
  basis, basis conservation, holding periods, Form 8949 = Schedule D = the
  complete report, recalculation and entry order change nothing). 8 examples
  in the fast set, 120 in the slow set (six runs of 22 that go side by
  side: each starts from the simplest ledgers, which repeat); a second
  generator does the same over
  multiple wallets, exchanges and banks
  (`test_random_ledgers_over_multiple_accounts_keep_the_invariants`). A
  failure prints the smallest ledger that breaks it.
- `backend/tests/test_golden_years.py`: three tax years worked out by hand
  in the docstring, with the exact Form 8949 rows, boxes and Schedule D lines.
  If a change moves one of these numbers, it changes users' tax forms.

## Before/after equivalence check

For a change that must not change behaviour (a refactor, a cleanup, a type
hint pass), compare everything the app produces with a release:

```bash
python scripts/equivalence_check.py            # against the last release (5 to 20 min)
python scripts/equivalence_check.py --bench    # plus recalculation time (fails if >5% slower)
python scripts/equivalence_check.py --against origin/develop
python scripts/equivalence_check.py --against v2.0.3
```

`--against` takes any name git knows: a branch, a release, a rollback pin
(`pin/<next version>-before-<N>`, `docs/MAINTENANCE-LEAD.md`).

With no `--against` it compares with the last release: the highest version
tag (`v…`; a pre-release counts, below its release) in this checkout's
history, which it names as it starts (`git fetch --tags` if it finds
none, and `git fetch --unshallow` in a shallow clone). Never a fixed old release: the snapshot code comes to ask for what
an old one doesn't have (a build from before 2.0's coin choice, dc2cab07,
refuses the chosen-coins ledger below; v1.2.2-1, once the default, has no
table of hourly prices), and its snapshot stops running (#1064). A
snapshot that doesn't run is said in plain words and ends the check with
exit status 2, never the 1 of a difference found.

It checks out the release in a temporary git worktree and snapshots both
it and this checkout on the same inputs:
- **Ledgers:** 1.x's golden ledger and random generator, frozen in
  `scripts/equivalence_ledgers_1x.py` (so a release before 2.0 can take
  them), the reference test ledger's 1.x rows
  (`testdata/reference_ledger.json` without its `"since"` rows), 40 random
  ledgers from that generator (fixed seeds, in UTC, Chicago and Tokyo
  time), and a ledger whose wallet chooses its coins
  (`equivalence_inputs.CHOSEN_LEDGER`).
- **Bad inputs:** each invalid API payload, CSV row and file, and each
  exchange file (`EXCHANGE_BAD_FILES`, #1033), in
  `scripts/equivalence_inputs.py`.

Everything the app produces is compared:
- database rows
- every API answer (`/openapi.json` included)
- Form 8949 / Schedule D field values, sheet by sheet
- report PDFs: ReportLab's in invariant mode, compared byte for byte, plus
  their text
- CSV files and import previews
- River and entry imports
- every MCP tool's schema and output
- the CSV instructions PDF

The snapshots are JSON files in `.equivalence/` (gitignored). The release's
is reused while `scripts/equivalence_*.py` and the reference test ledger
are unchanged, the same Python, SQLite, zlib and libraries are installed
(#1064) and it's still the same day in
each of the ledgers' tax timezones (`equivalence_inputs.ZONES`, #630);
`--fresh` takes it again whatever is kept. Any difference is printed as a
short diff per item and makes it exit 1; so does a file only one of the
two snapshots holds. The API descriptions (text only the API docs show,
with DEBUG) are listed but not counted; MCP tool descriptions are, since
the AI reads them.

### A library update: the same code under two sets of libraries

The check above takes both snapshots with the libraries installed now, so
by itself it never sees what a library update changes (#571). For that,
keep one snapshot of the same checkout under each set of libraries and
compare the two (#1064). From the update's branch, two virtual
environments built the same way, one after the other, the first from
`develop`'s lock and the second from the branch's, in a new folder outside
the checkout:

```bash
work=$(mktemp -d)   # new each time: nothing of an earlier comparison in it
git show origin/develop:backend/requirements.txt > $work/requirements-before.txt
cp backend/requirements.txt $work/requirements-after.txt
for side in before after; do
  python3 -m venv $work/env-$side &&
  $work/env-$side/bin/pip install --require-hashes -r $work/requirements-$side.txt &&
  $work/env-$side/bin/pip install -r requirements-dev.txt ./mcp_server &&
  $work/env-$side/bin/python scripts/equivalence_check.py --keep $work/$side || break
done
python scripts/equivalence_check.py --compare-kept $work/before $work/after
```

`--compare-kept` first prints what each snapshot is of (its folder, its
commit, the date) and what the two were taken with that differs (`pypdf:
7.1.1 → 7.2.0`; the code, Python, SQLite, zlib and every installed package
are compared), then compares as above: "No difference." and exit 0, or
each difference and exit 1. Read those first lines before the verdict:
they should name today's commit and date, the update and nothing else.
The connector's libraries (`mcp_server/pyproject.toml`) and what they
bring are ranges in no lock, so one can move between two environments
built at different times, and an environment built another way (the one
the tests run in) differs in many. For an update of a development tool,
give the first environment `develop`'s `requirements-dev.txt` the same
way.

Take both before the next midnight in any of the ledgers' tax timezones
(New York, UTC, Chicago, Tokyo): a report prints its date, so
`--compare-kept` refuses (exit 2) two snapshots taken on different dates
in one of them. It also refuses two taken with different snapshot code or
test ledgers, one folder given twice, and a folder without a finished
snapshot. `--keep` takes a new or an empty folder, never one that holds
something.

For the frontend, `frontend/e2e/ui-snapshot.e2e.ts` records every page and
each variant of the transaction form, as the accessibility tree (the labels,
roles and text the click-through tests find elements by) and as HTML; it is
skipped unless `UI_SNAPSHOT_DIR` is set:

```bash
cd frontend
UI_SNAPSHOT_DIR=/tmp/ui-before npx playwright test ui-snapshot --project=chicago
# change the code; the run rebuilds frontend/dist
UI_SNAPSHOT_DIR=/tmp/ui-after npx playwright test ui-snapshot --project=chicago
diff -r /tmp/ui-before /tmp/ui-after
```

## Click-through tests (Playwright)

Specs live in `frontend/e2e/*.e2e.ts`; the config is
`frontend/playwright.config.ts`. `make e2e` rebuilds `frontend/dist`, then
each test starts `scripts/smoke_test.py --serve` on a fresh temp database
(historical price $50,000, current $60,000, block height 900,000).

- Find elements by role and visible label (`getByRole`, `getByLabel`), never
  by CSS class, so the UI polish can restyle freely. If a control has no
  accessible name, give it a `<label htmlFor>` or `aria-label`.
- Figures are read as numbers (`figure()`, `parseFigure()` in
  `e2e/fixtures.ts`), so thousands separators or a Unicode minus don't break
  them.
- The `tokyo` project reruns the create, edit, list, sidebar-matrix and chosen-coins specs
  in UTC+9. The `webkit` project (the Mac app's engine) runs only with
  `E2E_WEBKIT=1`, which CI sets; without it, it matches no test. Locally:
  `E2E_WEBKIT=1 npx playwright test --project=webkit` (once
  `npx playwright install webkit`). CI's WebKit runs on Linux: what only
  macOS's WebKit does (#456, a cleared date field that blocked Save) shows
  only in that command run on a Mac. On a Mac, two keyboard-focus checks in
  `settings-accounts-355.e2e.ts` (its tests at lines 48 and 374) fail with
  `toBeFocused` reading "inactive", on Playwright 1.64.1 and 1.65.1 alike
  (2026-11-24); they pass in CI's WebKit on Linux. Not yet explained: a
  failure there that matches is not the change under test.
- **Playwright's WebKit crashes ("Page crashed") at the next navigation
  after any reload of a signed-in page** (a second reload, or a `goto`),
  with or without the price card. Real Safari and Chrome reload normally,
  and the Mac app has no reload shortcut (#149). So a WebKit test reloads a
  signed-in page at most once (`settings.e2e.ts`, the first-run test, does
  its reload before choosing only in Chromium). Now and then it also fails
  the reload or `goto` that follows a price choice saved over the API,
  with "WebKit encountered an internal error" (#231). So a test saves one
  with `choosePriceSource()` (`e2e/fixtures.ts`), which then tells the open
  page as the price card does after its own save: the page asks again in
  place, with no page load.
- A failed test's report has the server's output attached (`server.log`).
  The click-through server writes there when each request starts and ends,
  in UTC, the times a test's trace gives its own requests (`RequestLog` in
  `scripts/smoke_test.py`, #1031): `12:16:42.767 → POST /api/import/execute`,
  then `12:16:42.807 ← POST /api/import/execute 200 41 ms`. A request with a
  start and no end was still running when the test gave up. The method and
  the path only: CI attaches the log to a public run, so never add a query,
  a header, a cookie or a body to it. `make smoke` checks the lines are
  there; `make preview` runs the same server, so its terminal shows them too.
- `test.use({ fakeInternet: true })` swaps the stubbed prices for a fake
  internet (`fake_internet` in `scripts/smoke_test.py`): the app's own
  choice of price source, fallback and proxy runs; each past day has its
  own price (`fakePastPrice()`: $50,000 plus the day's number mod 100), so
  a lookup of the wrong day shows; a host under `.invalid` never answers (a
  mempool server that's down, Tor stopped); a request the app's code never
  makes gets a 404; and `outsideRequests(app)` lists every request the
  server sent out, with its proxy. `e2e/sidebar-matrix.e2e.ts` uses it to
  run the sidebar's converter and calculator under every price-source
  state, checking that nothing is asked before a choice or while off and
  that no request names the day.
- A route handler that asks the network itself (`route.fetch()`, or a
  request context's call) fails once its test's page is closed, and
  Playwright blames whichever test runs next (#930). So the fixtures drop
  every test's routes as it ends, the page's and the context's
  (`unrouteAll({ behavior: "ignoreErrors" })` in `fixtures.ts`, #961):
  a spec needs nothing of its own. `e2e/unroute-at-teardown-961.e2e.ts`
  shows it.
- The specs' types are checked only in CI (`npx tsc -p e2e`, the frontend
  job, #944): `make lint` and the pre-push hook run `tsc -b`, which covers
  the app alone. Run `cd frontend && npx tsc -p e2e` after changing a spec.
- A `test.fail()` marks a known bug the test describes correctly, naming
  its `bug` issue; remove it with the fix.
- Install the browsers once per Playwright version: `npx playwright install
  chromium` (and `webkit` for its project). Claude Code's cloud sessions
  (claude.ai/code) aren't known to ship Playwright's browsers: Anthropic's
  list of their installed tools names none (checked 2026-10-21,
  <https://code.claude.com/docs/en/cloud-environments>, "Installed tools"),
  and Playwright's download hosts aren't on their default network
  allowlist. So in a cloud session, check first (`ls
  "${PLAYWRIGHT_BROWSERS_PATH:-$HOME/.cache/ms-playwright}"` against the
  builds `npx playwright install --dry-run chromium` names); with no
  matching build, try `npx playwright install chromium`, and if the
  network refuses it, leave the click-through tests to CI.
- Failures leave a trace and screenshot in `frontend/test-results/`
  (`npx playwright show-trace …`); CI uploads them as an artifact.

## Smoke-testing a live instance

```bash
python scripts/smoke_test.py --url http://127.0.0.1:8080 \
  --user NAME --password <12 characters or more> --setup-code XXXX-XXXX-XXXX
```

`--setup-code` claims a fresh install's default login first (the code is in
`docker logs` and `/data/setup-code.txt`); without it the smoke test logs in
as `admin` / `password`, which a fresh install refuses without the code.
Only against an **empty** instance (a fresh Docker container, never your real
data) — it creates transactions. `make docker-smoke` does this for an image
built from the checkout (`scripts/docker_smoke.sh --keep` leaves the container
running on 127.0.0.1:8778).

## The reference test ledger

One made-up ledger is the test data for everything that needs a full one:
`testdata/reference_ledger.json` (2023 to 2026, and a
deposit dated 2022 so 2023 starts holding coins). Every
year has every kind of transaction (each deposit source, Rebate included,
each withdrawal purpose, transfers both ways, cash moves, buys and sells;
the test takes the lists from the app, so a new kind fails it until the
ledger has one), it uses every account route the app offers,
every report has entries in each part (every Form 8949 box of 2024, 2025
and 2026, in any tax timezone), My BTC and Gift deposits carry a date
originally acquired, and inherited coins are sold within a year of the death. Every USD value a price lookup would fill is given, so
it loads with the price source Nobody, but in the rows marked `"priced"`
(#715): they leave their value to a price from the stored-price fixture
(`testdata/reference_prices.json`), so every year's report lists values from
a price and Ledger Review shows its price checks. Each row's `why` says what it is for.
From 2.0 it holds multiple wallets, exchanges or accounts: its `accounts`
list adds two of each kind (wallets Coldcard and Jade, exchanges Kraken and
Overseas, whose 1099-DA switch is off, banks Credit union and Savings) and
a fourth wallet, the Sparrow, and a fifth, the Trezor (only #715's rows use
it), which the seed makes through the account API
before the rows and, after them, names and hides as listed (Overseas is
made as "Offshore" and renamed; the Jade is hidden while it still holds
coins). The rows marked `"since": "2.0"` use them: B7a's in 2026, #702's
in 2022 and from 2024 to 2026, each filling its year's 2.0 dimensions, and #730's in
2025 and 2026, which choose which coins leave a wallet (#711). A row names
the coins it acquired with a `key`, and a later row chooses them by it
(`"chosen_coins": [{"key": …, "btc": …}]`): the seed sends each as the id
the server gave that row, never by position, and stops before sending
anything if a key is defined twice or chosen before its row.
`test_seed_ledger.py` fails if one empties: each deposit source and
withdrawal purpose in more than one wallet and exchange, each account
route between more than one pair of accounts, each exchange's sales in the
boxes its 1099-DA switch gives
(`SALES_BOXES`), every Broker form choice against each switch (a spend's
fee following it), gains and losses of both terms and inherited coins sold
in each forms year (2024 to 2026), holdings at each year's start, a hidden
and a renamed account on the dashboard, and each Ledger Review item a row
can show (it names the others, with why no row can); and chosen coins
for each withdrawal purpose and each move out of a wallet, choices in 2025
and 2026, inherited coins chosen, a spend's coins and a donation's of both
terms, one purchase chosen across two lots, and a choice equal to oldest
first beside choices that aren't. #715's, in the Trezor, take their
values from the stored-price fixture, so every year lists values from a
price; every other value is typed, so the rest loads with the price
source Off. The 2.0 rows go only into 2.0's accounts (the one exception is the last row,
the fee-less split of a pooled wallet, Wallet to the Coldcard), and
#702's (marked `"added": "#702"`) each after that account's last earlier
disposal (Kraken's and Overseas' bitcoin are emptied by the end of 2025);
#730's (`"added": "#730"`) live in the Sparrow, filled only from External,
and send chosen coins to the Jade and Kraken only after each one's last
earlier row; so no older row's figure moves. `test_reference_ledger_354.py`
proves it row by row, 1.x's beside every 2.0 row (the equivalence check's
ledgers leave those out), 1.x's and B7a's beside #702's and #730's, and
those and #702's beside #730's, and that the split moves only those two
wallets' year-end lots and balances.
Neither it nor any test data ships in a build (Docker copies only
`backend/` and `frontend/`; the Mac app leaves out `backend/tests/`).

**Load it into a server** (an empty one; never your real data):

```bash
python scripts/seed_ledger.py --url https://host:port --user NAME --password-stdin [--ca root-ca.crt] < password-file
```

Without `--with-prices` it leaves out the rows marked `"priced"` and says how
many, since a server has no stored price for them (a 422 otherwise); its
figures are then not `reference_figures.json`'s. To load every row, store
the fixture's prices in the test database's file before its server starts,
then seed with `--with-prices`:

```bash
python scripts/seed_ledger.py --store-prices path/to/test/btctx.db
```

It writes only those prices, asks nothing of the network, and refuses an
installed app's data folder however the path is written, a file that isn't
a BitcoinTX database and one holding transactions the seed didn't make.

It refuses a ledger that has transactions, and the Mac app's address
(`127.0.0.1:8765`) outright; the Mac test build's port 8766 is fine. It
stops if an account it makes doesn't get the id the ledger lists (an
install where accounts were added by hand); one a Delete All left is used
again.
`--setup-code` claims a fresh Docker install first. On the StartOS test VM,
the lab's `tools/vmtest seed` loads it and installs the next year's draft
forms (the app ships the IRS's drafts for the year after its newest final forms, as a
preview until it has that year's final forms; see
docs/IRS_FORM_GENERATION.md, "Draft forms: the preview, and test installs").
For a box: export it there as CSV (Settings) and import that.

**Its figures can't move unnoticed.** `testdata/reference_figures.json`
holds every figure the app computes from it: each year's Form 8949 rows and
Schedule D lines, the complete tax report's data (holdings at both ends of
the year, gains, income, rebates, gifts, each box) and the dashboard's
totals (`scripts/reference_figures.py`). `backend/tests/test_seed_ledger.py`
loads the ledger into the in-process app and compares, so CI fails on any
change in a figure and names where. After a change meant to move figures:

```bash
make reference-figures      # rewrites testdata/reference_figures.json
```

and the pull request shows the difference. Then the figures rule
(AGENTS.md, "Reviews"): a figure moved on purpose gets the owner's OK on a
plain-words before-and-after, never on code; a figure moved by mistake is
fixed, never accepted here. A change that moves no figure merges on the
independent review once every figures check is green.

**A second calculation checks them.** `scripts/independent_figures.py`
recomputes the ledger's figures (Form 8949 rows, Schedule D lines, box
totals, each exchange's Sells, the gains summary, income, rebates, gifts,
the lots held at each year's start and end) from the
IRS's and the ledger's documented rules, importing nothing of the app
(#150). `backend/tests/test_independent_figures.py` fails on any difference
in those from `reference_figures.json`, so a change meant to move figures
also changes the rule it follows there, or it was a bug. Three conventions
are shared on purpose (the script's docstring, AGENTS.md "Lot cost"): a
lot's cost claimed as a running total (#100), a disposal's proceeds shared
among its lots as a running total too (#297), and an exact half cent
rounded up:

```bash
python scripts/independent_figures.py --compare --years 2023 2024 2025 2026
```

**Each release's database is kept** in the test lab
(`~/code/btctx-vm-lab/ledgers/reference-vX.Y.Z.db`, with its figures in
`reference-vX.Y.Z.json`), made in the release tests (docs/AGENT-TESTS.md,
REF-2). The next release opens a copy of it and compares (REF-3):

```bash
DATABASE_FILE=<copy> python -m backend.cli migrate
python scripts/reference_figures.py --db <copy> --compare reference-vX.Y.Z.json
```

The stored figures must be identical after the upgrade (a figure the new
version adds, which the older file lacks, isn't counted). Then
`python -m backend.cli recalculate` on the copy, and compare again: what
moves must be what the CHANGELOG says a recalculation changes.

## Testing by hand: the test pack

[HAND-TEST.md](HAND-TEST.md) is for a person, in plain words, on a throwaway
install: which file, where to click, and what to expect. It takes the CSV
template, the made-up file of each exchange the import screen offers
(River's, of `testdata/exchange_files/`) and the whole reference ledger as a CSV
(`testdata/reference_ledger.csv`). [testdata/README.md](../testdata/README.md)
says what each file is.

An automatic test does the same import. `backend/tests/test_reference_csv_844.py`
exports the seeded reference ledger through the app and imports that CSV into
an empty install with the same accounts, then compares every figure of
`reference_figures.json`, every IRS form field of each forms year, Ledger
Review's counts and a second export, which must be the same to the byte.
Tests with a column left out show it checks.

The CSV and the guide's tables are never typed. `backend/tests/hand_test_tables.py`
works them out from the reference figures and the app's own previews, and a
test fails when one is stale. After a change to the reference ledger, to what
an import says or to a sample file:

```bash
make test-pack               # testdata/reference_ledger.csv and HAND-TEST.md's tables
```

The pull request shows the difference. A new sample file also needs its line in
`hand_test_tables.py`'s `EXCHANGE_FILES`; the guide has it once its mapping
is one the screen offers.

## The landing page's pictures

```bash
make site-shots              # into docs/images/ (or SITE_SHOTS_DIR=...)
```

`frontend/e2e/shots/site.ts` takes the four pictures the README
(`docs/images/`) and DigiMonk73/btctx-site (`img/`) show (`dashboard.png`,
`transactions.png`, `reports.png`, `settings.png`), into `docs/images/`, from
this checkout's app, at the site's size (1470 x 867 at 2x, dark), with the
e2e server's fixed prices ($60,000), so they change only when the app does.
Their ledger is `testdata/showcase_ledger.json`, a small typical portfolio
(the reference ledger's latest entries, built to cover every case, would
show no sales); the Settings picture is in Mac app mode, with the key
file's path shown as `~/Library/...`. The release tests take them (REF-1);
at the release's landing-page step, `make site-shots` in a branch, then the
changed pictures go into `docs/images/` by pull request (then `main` is
fast-forwarded to `develop`, docs only, since GitHub shows the README from
`main`) and into btctx-site's `img/` (shown to the owner first): the two
always match.

## Trying a branch in a browser

```bash
make preview PY=.venv/bin/python   # http://127.0.0.1:8777
```

`scripts/preview.py` builds the frontend and serves the checked-out code on
a throwaway database (deleted when it stops) with the smoke test's stubbed
offline prices, with the smoke test's login (`SMOKE_USER`,
`SMOKE_PASSWORD` in `scripts/smoke_test.py`), which you sign in with.
Claude's browser preview starts it from `.claude/launch.json` ("preview").

## Schema migrations

`backend/tests/test_migrations.py` checks that the migrations and the models
describe the same schema, and upgrades a database written by the real v0.7.0
code (`backend/tests/fixtures/v0_7_0.db`), including older variants and
restored backups. CI also starts the Docker image on that database and checks
the upgrade (`scripts/check_upgraded_instance.py`). Every test database is
built by the migrations, not `create_all()`.

2.0's migrations start at 0100 (`docs/MAINTENANCE.md`, "Database
migrations"), and two databases written by 1.x's own code test the way up
to them: `fixtures/old_accounts_1x.db` (`test_migrations.py`), and
`fixtures/reference_1x.db`, the reference test ledger as the last 1.x
release saved it, with 1.x's figures for it in `reference_1x_figures.json`
(`test_reference_1x.py`: migrated and recalculated, it must give the same
figures). `fixtures/make_reference_1x_db.py` makes it and its figures again for a new 1.x
release or new reference rows.

From 2.0.3 on, each 2.x release leaves its own: `fixtures/reference_v2_0_3.db`
is the reference test ledger as v2.0.3 saved it, with this code's figures
for it in `reference_v2_0_3_figures.json` (`test_reference_2x.py`, which
runs on every `reference_v2_*.db` there: migrated and recalculated, each
must give its figures). The next migration then has a 2.x ledger to
upgrade. `fixtures/make_reference_2x_db.py --release vX.Y.Z` makes a
release's pair once it is tagged. A reference row added after 2.0.3 is
marked `"since"` the version that adds it (`"since": "2.0.4"`, not
`"2.0"`): an earlier release's fixture then leaves it out, and its test
still counts the rows that release knew.

## Yearly IRS templates

`python scripts/irs_new_year.py YEAR --check` verifies an installed year's
templates; `backend/tests/test_irs_templates.py` runs the same checks for
every bundled year on each test run. See docs/IRS_ANNUAL_FORM_UPDATE.md.
`backend/tests/test_draft_forms.py` covers the draft forms (the shipped
preview, a test install's) with a stand-in draft made from
the newest bundled form, and checks the shipped draft itself;
`test_drafts_after_the_year_1114.py` pins that the preview stays after its
year, every page marked, with a test's clock on each side of 1 January.

## Testing: the rules every session keeps

Moved word for word from `AGENTS.md` on 2026-11-04 (#903); `AGENTS.md`
now keeps a map of where each part lives. Where the text below says
"this file", it means `AGENTS.md` and the files its map names, and a
section named in quotes ("Branches", "Reviews") is found through that
map.

```bash
make hooks       # once: pre-push gate
make test-fast   # every hermetic test but the slow ones (backend + MCP), on every core, ~3 min
make test        # + slow stress and property tests
make smoke       # real server, temp DB
make e2e         # Playwright click-through (Chromium, Chicago + Tokyo), ~20 min
make preview     # this checkout in a browser, 127.0.0.1:8777, throwaway data (launch.json "preview")
make site-shots  # the README's and landing page's pictures, into docs/images/ (each release)
make reference-figures  # accept moved figures of the reference test ledger (a figure moved on purpose: the owner's OK on the before-and-after)
make test-pack   # testdata/reference_ledger.csv and docs/HAND-TEST.md's tables, made again from the app's own answers
make prices      # the hourly price history's new hours (each release's bump PR; online)
make docker-smoke  # build the image here + CI's container checks
make check       # lint + test + smoke + audit-deps (CI adds e2e, StartOS, Docker, macOS)
```

Tests never touch a real database or the network (temp SQLite, stubbed BTC
prices). **Test data:** a check that needs a full ledger uses the reference
test ledger (`testdata/reference_ledger.json`, loaded by
`scripts/seed_ledger.py`), never a new one built for the occasion. When the
app gains a kind of transaction or a report part, add a row there (its
`why` says what for) and run `make reference-figures`. The coverage tests
in `test_seed_ledger.py` fail by themselves for a new transaction type,
deposit source, withdrawal purpose, broker-reporting choice or Ledger
Review item (they take the app's own lists; each new kind needs a row in
more than one account of each kind that holds it, #702); a new account
route or report part goes into their `ROUTES` or report-part checks too.

A bug fix gets a test that fails on the old code. Lint is ruff with
all Pyflakes rules, modern syntax and a size limit per function (app
code), and ESLint with zero warnings and a size limit per function and
file; `docs/CODE_STYLE.md` has the rest.

A command that waits for another command must not search for its own
text. `pgrep -f` can match the waiter's own command line (always on Linux)
or another waiter's, so the wait never ends and the session stalls. Wait on
the process you started, or read the log it writes. A poll on a local
command gives up after 20 minutes and then reads whatever log is there.
