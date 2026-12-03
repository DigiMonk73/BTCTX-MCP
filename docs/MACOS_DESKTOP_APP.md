# macOS Desktop App

BitcoinTX can be packaged as a standalone macOS app with **PyInstaller** and
**pywebview**. The `.app` bundles the FastAPI backend, the built React frontend
and a Python runtime, so end users need nothing else installed. IRS Form 8949 /
Schedule D are filled in pure Python (pypdf), so there are no extra system
tools to install either.

Each GitHub release has a ready-made `BitcoinTX-macOS.dmg` and `.zip`
(unsigned; see Troubleshooting), for Macs with Apple silicon (see CI). Build
it yourself only to run unreleased code.
Quick start for building: [desktop/README.md](../desktop/README.md).

## Checking a download

The app isn't signed by Apple, so macOS can't say who made it; the release
can. Its `SHA256SUMS` holds the SHA-256 of each file, and GitHub keeps a
signed build provenance attestation of each, made by the release workflow.
Save `SHA256SUMS` next to the `.dmg` and, in that folder, before opening
the app (check the `.dmg`: Safari unzips a downloaded `.zip` by itself):

```bash
shasum -a 256 -c --ignore-missing SHA256SUMS   # BitcoinTX-macOS.dmg: OK
gh attestation verify BitcoinTX-macOS.dmg -R DigiMonk73/BTCTX-MCP \
  --signer-workflow DigiMonk73/BTCTX-MCP/.github/workflows/release.yml
```

The first says the file is the one the release lists (`--ignore-missing`
leaves out the release's other files, the ones you didn't download); the
second (the GitHub CLI, signed in) that this repository's release workflow
built it. If either reports a mismatch, don't open it: download it again
from the release page. A 2.0 pre-release's file is
`BitcoinTX-Preview-macOS.dmg` (or `.zip`), checked the same way.

## How it works

```
BitcoinTX.app
   └─ desktop/entrypoint.py
        ├─ sets DATABASE_FILE=~/Library/Application Support/BitcoinTX/btctx.db
        │    (BitcoinTX Preview: its own BitcoinTX Preview folder, never BitcoinTX's;
        │    or in BTCTX_DESKTOP_DATA_DIR, for a test run; desktop/desktop_paths.py)
        ├─ sets BTCTX_FRONTEND_DIST to the bundled frontend/dist (bundled app only)
        ├─ if a BitcoinTX already answers /api/health on 8765 (BitcoinTX Preview:
        │    8767): brings it forward
        │    (a test run only says so), exits
        ├─ binds 127.0.0.1:8765 or 8767 (SO_REUSEADDR, retried up to 10s; desktop/desktop_ports.py)
        ├─ starts Uvicorn (backend.main:app) on that socket in a daemon thread
        ├─ polls http://127.0.0.1:<port>/ until it answers (backoff 0.1s → 1s, 30s timeout)
        └─ opens a pywebview (WebKit) window on that URL
```

- **Port:** fixed at `127.0.0.1:8765` (BitcoinTX Preview's: 8767) so
  external clients (e.g. the MCP server) can find the app. Override with the `BTCTX_DESKTOP_PORT` environment
  variable. The listening socket itself is bound (with `SO_REUSEADDR`, like
  Uvicorn) and passed to Uvicorn, so connections left in TIME_WAIT by the
  previous run don't block it (the v0.9.1 bug: a probe without
  `SO_REUSEADDR` said "busy" and the app silently took a random port). If
  another program really holds the port for 10 seconds, a dialog offers
  Retry, Use Another Port (this session only; a banner says AI assistants
  can't connect) or Quit. It never switches ports silently.
- **One copy:** a second launch finds the first on the port, brings it
  forward (a test run only says "already open", see "Testing a build") and
  exits instead of starting a second backend.
- **Log file:** `~/Library/Logs/BitcoinTX/BitcoinTX.log` (rotating, 1 MB × 3),
  including every port decision and its errno.
- **Localhost only:** the server binds to `127.0.0.1`, never to the network,
  and answers only requests addressed to `127.0.0.1`, `localhost` or `[::1]`
  (421 for any other `Host`: `backend/security_headers.py`,
  `LocalAddressOnlyMiddleware`). Uvicorn runs with `proxy_headers=False`, so
  a client's own `X-Forwarded-For` never passes for its address. The app's
  own checks of that address (`/api/health` at launch, the start-up poll)
  take no proxy, even one set for the whole Mac (`HTTP_PROXY`, the system
  proxy, #474: `desktop_ports.open_here`).
- **The window's API:** `entrypoint.py` gives the window `DesktopAPI`
  (`desktop/desktop_api.py`) through pywebview's `js_api`, as
  `window.pywebview.api`. Only the app's own window has it: a browser or
  another program reaching `127.0.0.1` doesn't.
  - `save_file()`: the native Save dialog. The frontend
    (`frontend/src/utils/desktopDownload.ts`) uses it for PDF, CSV and `.btx`
    backup downloads, because WebKit in pywebview doesn't handle browser
    downloads.
  - `setup_code()`: the first-run setup code ("First start" below).

  Both answer only while the window shows one of the app's own pages
  (pywebview gives the API to whatever page its window shows).

## First start

A new install has the login every BitcoinTX starts with (`admin` /
`password`). While the account has it, logging in with it and claiming it
need the one-time **setup code**, as on Docker
(`backend/services/first_run.py`), which only the Mac account that runs
BitcoinTX can read:

- The backend makes the code at startup and keeps it in `setup-code.txt` in
  the data folder (mode 600, in the 0700 folder), and deletes it once the
  login is changed. The Mac app never writes it to its log, which a
  problem report may attach.
- In the app's window, the Sign in page is replaced by **Choose your
  username and password**: a username, and a new password (12 or more
  characters) typed twice. The window supplies the code
  (`DesktopAPI.setup_code()`), and the page logs in with the default login
  and changes it to the chosen one (`PATCH /api/users/{id}`), so every
  transaction is kept (`frontend/src/utils/ownLogin.ts`). Then it opens the
  Dashboard, as a first login does. It appears whenever the login is still
  the default one, an older install's included.
- From a browser at `http://127.0.0.1:8765/`, `admin` / `password` is
  refused without the code typed in (from `setup-code.txt` in the data
  folder).

## Data and secrets

Everything lives in `~/Library/Application Support/BitcoinTX/`:

| File | What it is |
|------|------------|
| `btctx.db` | SQLite database (all your data) |
| `.btctx_secret_key` | Per-install session signing key, generated on first launch, mode 600 |
| `mcp.json` | The app's address and AI key for the MCP server, mode 600 |
| `setup-code.txt` | The one-time first-run setup code, mode 600, only while the login is still `admin` / `password` ("First start") |
| `btc-prices/` | The hourly BTC price history (one `YYYY.csv` per year, about 3 MB), downloaded once from Bitstamp when your price choice allows public price sites, each year checked against a fingerprint; deleting it only means it's downloaded again |
| `backups/` | Copies of `btctx.db` (mode 600): taken automatically before a schema upgrade or a restore (newest 5 kept), before Ledger Review's hourly prices are applied (newest 5 kept, apart), before every transaction is deleted, by Delete All or by Create account on a ledger with transactions (`btctx-before-delete-all-….db`, newest 5 kept, apart), before a change to an earlier tax year you confirmed with **Save anyway** or **Delete anyway** (`btctx-pre-change-past-year-….db`, newest 5 kept, plus, for a week, the first of each day), the copy of a 1.x database made when 2.0 first opened it (`btctx-pre-2.0-from-….db`, never deleted by BitcoinTX: the way back to 1.x, README "Going back to 1.x"), and the AI copies: those the AI connector's `backup_ledger` asks for, one before each change to an earlier tax year it confirms, and one before the AI key's first change in an hour, an edit, a deletion, a recalculation or an import holding an entry dated before the latest entry (newest 3 kept, plus, for a week, the oldest and the first copy of each day made before the AI changed anything that day, and, for a day, the first copy of each hour made before a change: at most 35) |

A new app version upgrades the database schema on first launch (after copying
it into `backups/`). Opening an older app version on a database a newer one
already upgraded is refused with an error instead of risking your data: 1.x
can't open a database 2.0 upgraded, nor restore a 2.0 backup. The way back
from 2.0 to 1.x, with the copy above, is the README's
[Going back to 1.x](../README.md#going-back-to-1x).

The desktop app does not hardcode a secret key. `backend/secret_key.py` uses
`SECRET_KEY` from the environment if set (and not a known public default or
shorter than 32 characters),
otherwise generates a random key once and stores it next to the database.
Deleting the key file only logs everyone out; a new one is generated.

```bash
open ~/Library/Application\ Support/BitcoinTX/            # open in Finder
sqlite3 ~/Library/Application\ Support/BitcoinTX/btctx.db  # inspect
```

**Backups:** use the encrypted backup/restore in the app's Settings page, or
quit the app and copy the whole `BitcoinTX` folder.

### BitcoinTX Preview (a 2.0 alpha or beta)

A build whose `VERSION` is a 2.0 pre-release, an alpha or a beta
(`2.0.0-alpha.N`, `2.0.0-beta.N`), is another app, **BitcoinTX Preview**
(`BitcoinTX Preview.app`, bundle id `org.bitcointx.desktop.preview`), the
same app for every alpha and beta, installed beside BitcoinTX, never in its
place. It keeps everything in `~/Library/Application Support/BitcoinTX
Preview/`, logs to `~/Library/Logs/BitcoinTX Preview/`, and answers on
`127.0.0.1:8767`, so it never opens or upgrades BitcoinTX's ledger, and a
tester's test ledger carries from one pre-release to the next. The 1.x
connector never reaches it, nor the pre-release connector
(`btctx-mcp==2.0.0aN` or `2.0.0bN`) BitcoinTX: each reads its own app's key
file. It refuses a data folder that is BitcoinTX's, however written
(another case, a link), and says so. It starts empty: to try your records,
download a backup in BitcoinTX and restore it in BitcoinTX Preview's
Settings, which copies the data and leaves BitcoinTX's file as it is. So
that it can't be taken for BitcoinTX (#670), its icon is BitcoinTX's with
a red "PREVIEW" band (`desktop/resources/icon-preview.icns`, "App icon"
below), its executable is `BitcoinTX Preview` too (the name crash reports,
Console and `ps` show; the Dock, Activity Monitor and Force Quit show the
app's), a banner above every page names the pre-release ("BitcoinTX
Preview · 2.0.0-alpha.N: a test version, apart from your BitcoinTX"; on
StartOS and Docker, where the pre-release is BitcoinTX itself, "a test
version, not a release"), and its first page says that it starts empty and
BitcoinTX and its ledger are still there. Its names, icon, folders and port
come from `desktop/desktop_paths.py` and `desktop_ports.py` (`is_preview()`,
from `VERSION`), which `BitcoinTX.spec` reads too. To test a pre-release
build on a Mac where BitcoinTX is installed, run it only through
`desktop/run-test-build.sh`, as any build ("Testing a build").

## Building

Requirements: macOS, Python 3.13, Node.js 22.13+ with npm (the frontend's
build tools need it; CI builds with Node 24).

```bash
./desktop/build-mac.sh
```

The script:

1. Finds a Python 3.13 interpreter: the one `BTCTX_BUILD_PYTHON` names
   (CI passes the Python 3.13 it sets up), else `python3.13`, else
   `python3` if it is 3.13. A `desktop/.venv` made earlier with another
   Python is refused: delete it and run again
2. Creates/reuses `desktop/.venv` and installs the locks
   `backend/requirements.txt` plus `desktop/requirements.txt` (PyInstaller,
   pywebview), each package checked against its hash
3. Builds the frontend (`npm ci && npm run build` in `frontend/`)
4. Checks the icons in `desktop/resources/` (BitcoinTX's `icon.icns`,
   BitcoinTX Preview's `icon-preview.icns`) and
   `backend/assets/irs_templates/` (fails if one is missing)
5. Runs `pyinstaller --clean --noconfirm BitcoinTX.spec`
6. Creates `desktop/dist/BitcoinTX.dmg` (`BitcoinTX-Preview.dmg` for a pre-release) if `create-dmg` is installed
   (`brew install create-dmg`)

Output: `desktop/dist/BitcoinTX.app`, or `BitcoinTX Preview.app` (and
`BitcoinTX-Preview.dmg`) for a 2.0 alpha or beta. The build empties
`desktop/dist` first, so it holds only the app just built.

### Testing a build

**On a Mac where BitcoinTX is installed, never `open` a build, and never
run its binary by itself:** either opens the real ledger in
`~/Library/Application Support/BitcoinTX/` (and its newer schema would lock
the installed app out). Run it with the script instead, for every launch:

```bash
desktop/run-test-build.sh                    # the one app in desktop/dist
desktop/run-test-build.sh --app PATH         # another build, e.g. a CI artifact
desktop/run-test-build.sh --fresh            # start again with an empty ledger (the price history stays)
desktop/run-test-build.sh --background       # detached (for an agent's shell)
```

It sets `BTCTX_DESKTOP_DATA_DIR` to one test folder (`btctx-test-build` in the
user's temp folder, or `$BTCTX_TEST_DATA_DIR`) and `BTCTX_DESKTOP_PORT` to
8766, the same on every launch from any shell, so a reopen or a second
launch finds the same data. It uses only a folder that is empty or that it
marked as its own (`.btctx-test-folder`), never an installed app's folder
(BitcoinTX's, or BitcoinTX Preview's) however it is spelled; `--fresh` is refused while a test run answers on
8766. That folder holds everything the app would keep in Application
Support (`btctx.db`, the session key, `mcp.json`, `setup-code.txt`,
`btc-prices/`, `backups/`) and its log
(`logs/BitcoinTX.log`); the log line "Test data folder from
BTCTX_DESKTOP_DATA_DIR" confirms it's in use. The app also runs with
`HOME=<folder>/home`: a build older than `BTCTX_DESKTOP_DATA_DIR` (every
release up to 1.2.5) ignores the variable and keeps its data under
`~/Library/Application Support`, which is then inside the test folder
too.

It runs a copy of the build, made in that folder (`test-app/`), with a
bundle id of its own: the build's with `.test-build` after it
(`org.bitcointx.desktop.test-build`), re-signed ad hoc. WebKit keeps a
window's storage by bundle id, and the app opens its window in pywebview's
private mode, which clears that store at each open. So a build run under
the installed app's id logged the installed app out (#924). The copy is
made again at each launch while no test run answers. While one answers,
or its copy is still starting, the copy is kept, and only that copy may
answer: a test run from another build is refused.

- **MCP server:** it looks for the installed app's `mcp.json` unless
  `BTCTX_MCP_FILE=<folder>/mcp.json` (`desktop/run-test-build.sh --where`
  prints the folder) is in **the MCP server's own environment**: the MCP
  Inspector's `-e`, or a client's `env` block. Exported in a shell, it may
  not reach the server: the Inspector passes it only through `-e`.
- **A build from 1.2.8 on calls itself "BitcoinTX Test"** on a test run
  ("BitcoinTX Preview Test" for a 2.0 pre-release):
  the window title and its messages (a second launch, a busy port) say
  so. The menu bar, the Dock and the page inside the window still say
  BitcoinTX (the first two come from the bundle), and an older build run
  with `--app` says BitcoinTX everywhere. Whatever a message says during a
  test run, act only on the test copy, and leave the installed app alone.
- **A second launch** on the same port says "BitcoinTX Test is already
  open" but doesn't bring a window forward: AppleScript finds the app by
  its bundle id, which a build run by itself shares with the installed
  app. The script's copy has an id of its own, but the app can't tell how
  it was started.

### Manual build

```bash
cd desktop
python3 -m venv .venv && source .venv/bin/activate
# then run step 2 of build-mac.sh (the setuptools extraction and the two installs)
(cd ../frontend && npm ci && npm run build)
rm -rf dist   # as build-mac.sh does: run-test-build.sh wants one app there
pyinstaller --clean --noconfirm BitcoinTX.spec
```

### Run without bundling

With the venv active and `frontend/dist` built, from the repo root:

```bash
D="$(desktop/run-test-build.sh --where)" && \
  BTCTX_DESKTOP_DATA_DIR="$D" BTCTX_DESKTOP_PORT=8766 PYTHONPATH=. python desktop/entrypoint.py
```

(`PYTHONPATH=.` is needed so Uvicorn can import `backend.main`.) The
backend serves `frontend/dist` from the repo. Without `BTCTX_DESKTOP_DATA_DIR`
it would use the Application Support database, the real ledger on a Mac
with BitcoinTX installed: keep the `&&`, so a failed `--where` starts
nothing.

## BitcoinTX.spec

- **Datas:** the `backend/` package (including `assets/irs_templates/`),
  but not `backend/tests/` (tests, fixtures, test ledgers) nor what a dev
  run leaves there (a `*.db`, `backups/`, `setup-code.txt`, hidden files
  such as `.btctx_secret_key`); `frontend/dist/` and `VERSION`.
- **Hidden imports:** FastAPI/Starlette/Uvicorn internals, pydantic,
  SQLAlchemy SQLite dialect, httpx, bcrypt, cryptography, pypdf, reportlab,
  tzdata, pywebview, and the `backend.*` router/service/model modules.
  **When you add a backend module or a dependency, add it here** or the bundled
  app may fail at import time even though dev runs work.
- **Excludes:** pytest, tkinter, matplotlib, numpy, scipy, pandas.
- **Bundle:** `org.bitcointx.desktop` (BitcoinTX Preview's:
  `org.bitcointx.desktop.preview`; the name, id and icon come from
  `desktop/desktop_paths.py`), its version typed into `BitcoinTX.spec`
  (`CFBundleVersion` / `CFBundleShortVersionString`: `VERSION`'s X.Y.Z, so
  a 2.0.0-beta.N's is 2.0.0, since Apple takes only numbers; bump both on
  release; `backend/tests/test_versions_agree.py` checks them), minimum macOS 11.0,
  dark mode supported.

## Using the MCP server with the Mac app

**Settings → Connect an AI Assistant** in the app has a setup prompt to paste
into your AI app and one-line commands with no password, username or port.
At startup the backend writes `~/Library/Application Support/BitcoinTX/mcp.json`
(0600, in a 0700 folder): the app's URL, port, pid, version and the **AI
key** (`backend/services/ai_key.py`). The MCP server reads it and sends the
key as `Authorization: Bearer …`. Only a SHA-256 of the key is in the
database (`app_settings`). Every start writes a new key, so a key lasts one
run of the app; an AI app left open across a restart carries on by itself,
since the MCP server rereads the file when its key is refused. A restore
keeps the key in use. It's accepted only from 127.0.0.1, only while AI access is on (off
until the owner turns it on in Settings), and only on the routes the MCP
tools use (`AI_KEY_ROUTES`; login, backup/restore, file imports (CSV, River, any exchange's), delete-all, the
key and switch settings and every other route answer 403). Settings can turn access off or reset the key. The app must be
running while the AI uses it. See [mcp_server/README.md](../mcp_server/README.md).

## CI

On every pull request, every push to `develop`, `main` or `2.0`,
or manually from the Actions tab, `.github/workflows/ci.yml`
runs `./desktop/build-mac.sh` on `macos-latest` with the Python 3.13 the job
sets up (`BTCTX_BUILD_PYTHON`, #284). The Mac app runs 3.13 on purpose, the
newest in the test matrix, which tests it; Docker and StartOS run 3.13 too. It
never takes whichever Python the runner has. `scripts/mac-app.sh check`
launches the bundled binary, finds the port it listens on, and checks it
answers there and that `/api/import/entries/preview` returns 401 without a
login; that the app is BitcoinTX (`org.bitcointx.desktop`) on 8765, or, for
a 2.0 pre-release, never the installed app's name, bundle id or port; and
that its data went into its own folder (a pre-release's never into
BitcoinTX's). `scripts/mac-app.sh package` then makes the zipped `.app`
and an unsigned `.dmg`, named after the app, uploaded as a build artifact.
The `.dmg` must pass `hdiutil verify`: tried five times, since right after
it is made another process can still hold the file ("Resource temporarily
unavailable", #946), and then on a fresh copy, which takes its place when
it passes (#1096). A `.dmg` that never verified is never uploaded.
Both run only on GitHub's own runners: they open the build on its own data
folder, which for a 1.x build is the installed app's.

Releases (`.github/workflows/release.yml`, on a `release/vX.Y.Z` branch) build
the app the same way, on `macos-latest`'s Apple silicon, so the app is arm64
only (`lipo -info` on 1.2.9's binary): it runs on Macs with Apple silicon,
not on Intel Macs. They attach `BitcoinTX-macOS.dmg` (made with `hdiutil`,
drag-to-Applications) and `BitcoinTX-macOS.zip` to the GitHub release (a
2.0 pre-release, an alpha or a beta from `prerelease/`,
`BitcoinTX-Preview-macOS.dmg` and `.zip`). Both
are unsigned and not notarized. Before it creates the release, the release
job writes `SHA256SUMS` for these two files and `btctx.s9pk` (uploaded with
them) and attests the three (`actions/attest-build-provenance`); see
"Checking a download" above.

## Troubleshooting

**App won't open (Gatekeeper).** The app is unsigned: check the download
first ("Checking a download" above). The first time,
right-click (Control-click) it in Applications and choose **Open**. On macOS 15
or later that no longer offers Open: try to open it once, then go to
**System Settings → Privacy & Security** and click **Open Anyway**. Or clear
the quarantine flag:
```bash
xattr -cr /path/to/BitcoinTX.app
```

**Crashes or blank window.** Read `~/Library/Logs/BitcoinTX/BitcoinTX.log`, or
run the installed app from Terminal to see the same output:
```bash
/Applications/BitcoinTX.app/Contents/MacOS/BitcoinTX
```
A build you made runs only through `desktop/run-test-build.sh`, whose output
shows in Terminal the same way.
If the backend doesn't answer within 30 seconds the app logs
"Backend failed to start" and exits. A missing hidden import in
`BitcoinTX.spec` is the usual cause after adding a module.

**MCP client can't connect.** If the app shows the "running on port N this
session" banner, another program had port 8765 when it started: quit
BitcoinTX, close that program (`lsof -nP -iTCP:8765 -sTCP:LISTEN` names it) and
reopen. The log records each attempt ("Port 8765 unavailable … EADDRINUSE").

**BitcoinTX Preview.** The same, with its own names: its log is
`~/Library/Logs/BitcoinTX Preview/BitcoinTX.log`, its port is 8767, and it
runs from Terminal as
```bash
"/Applications/BitcoinTX Preview.app/Contents/MacOS/BitcoinTX Preview"
```
Its empty ledger is its own, not your BitcoinTX reset: BitcoinTX and its
ledger are as they were ("BitcoinTX Preview" above).

**Debugging PyInstaller:** `pyinstaller --debug=imports BitcoinTX.spec`.

## App icon

`desktop/resources/icon.icns` is checked in. To regenerate it from a
1024×1024 PNG:

```bash
mkdir icon.iconset
for s in 16 32 128 256 512; do
  sips -z $s $s icon.png --out icon.iconset/icon_${s}x${s}.png
  sips -z $((s*2)) $((s*2)) icon.png --out icon.iconset/icon_${s}x${s}@2x.png
done
iconutil -c icns icon.iconset -o desktop/resources/icon.icns
```

Nothing is painted outside its rounded square (#680): a dark Dock or Finder
window shows through the corners. A new picture with its corners painted
white gets them cut by `scripts/icon_corners.py`, which rewrites
`icon.icns`, every size made from its 1024-pixel image:

```bash
.venv/bin/python scripts/icon_corners.py
```

BitcoinTX Preview's `desktop/resources/icon-preview.icns` (#670) is checked
in too: the same icon with a red "PREVIEW" band across its lower part (a
plain stripe at 16 and 32 pixels, where the word would blur). After a new
`icon.icns`, make it again on a Mac and commit both:

```bash
.venv/bin/python scripts/preview_icon.py
```

`backend/tests/test_preview_look_670.py` checks it is `icon.icns` with the
band, at every size, and that both icons' corners are transparent.
