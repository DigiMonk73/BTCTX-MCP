#!/usr/bin/env python3
"""
The release gate's sign-in and password page checks, in one command (#935,
for #924): docs/AGENT-TESTS.md's AUTH-1 to AUTH-3, BAK-2, BAK-3, SEC-8 and
END-2, driven in a browser (scripts/gate/pages.mjs), PASS or FAIL per step
with what it saw.

    scripts/gate/pages.py IMAGE [OUT_DIR]
    scripts/gate/pages.py btctx:ci

The candidate's own image, as the StartOS package runs it: a new volume; the
login made while the app is stopped by Set Login Credentials' own command
(INS-3: `admin` and a new random password); the schema step; then the server,
with the package's settings and the price source left to the app (INS-4's
"Decide in BitcoinTX instead"). On 127.0.0.1 only, port $PORT (9553): this
script runs only against the local candidate container on this computer
(never against another host; VM test logins follow docs/AGENT-TESTS.md,
#924). The owner's BitcoinTX (8765) and Preview (8767) are checked before
and after and must answer the same. The container and its volume are
removed at the end; what each step saw, a screenshot of each FAIL and the
server's log stay in OUT_DIR (a new temp folder by default).

Needs Docker, the repository's .venv (for the golden loader) and the
frontend's Playwright with Chromium (`cd frontend && npm ci && npx playwright
install chromium`). Only ever a throwaway install: never a real ledger.
"""

import json
import os
import secrets
import signal
import socket
import string
import subprocess
import sys
import tempfile
import time
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
# The steps, in the order pages.mjs runs them: each one docs/AGENT-TESTS.md's
STEPS = ("AUTH-1", "AUTH-2", "AUTH-3", "BAK-2", "BAK-3", "SEC-8", "END-2")
OWNER_PORTS = (8765, 8767)  # the owner's BitcoinTX and BitcoinTX Preview
THIS_COMPUTER = ("127.0.0.1", "localhost")
# What the StartOS package gives the app (startos/startos/utils.ts, appEnv),
# with no price settings: INS-4 leaves the choice to the app
STARTOS_ENV = {"DATABASE_FILE": "/data/btctx.db", "LOG_LEVEL": "INFO", "BTCTX_HOST": "startos"}
WAIT_LIMIT = 300  # seconds for the server to answer; it usually takes under 30
# Set Login Credentials' passwords: 24 of a-z, A-Z and 0-9 (startos/startos/utils.ts)
PASSWORD_LETTERS, PASSWORD_LENGTH = string.ascii_letters + string.digits, 24


def say(text):
    print(time.strftime("%H:%M:%SZ", time.gmtime()), text, flush=True)


def local_url(url):
    """The URL without its last slash, if it's a page on this computer; else refused.
    This script runs only against the local candidate container on 127.0.0.1 or
    localhost (#924), never against another host."""
    try:
        parts = urllib.parse.urlsplit(url)
        _ = parts.port
    except ValueError:
        parts = None
    if (
        parts is None
        or parts.scheme not in ("http", "https")
        or parts.hostname not in THIS_COMPUTER
        or "@" in parts.netloc
    ):
        raise SystemExit(
            f"refused: {url}: this script runs only against a page on this computer, "
            f"{' or '.join(THIS_COMPUTER)}; for the test VM see docs/AGENT-TESTS.md"
        )
    return url.rstrip("/")


def health(port):
    """What /api/health answers on 127.0.0.1:port: its body, an error's code and
    body (as docker-update.sh's curl records it), or "none"."""
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
    try:
        with opener.open(f"http://127.0.0.1:{port}/api/health", timeout=2) as answer:
            return answer.read().decode()
    except urllib.error.HTTPError as error:
        return f"{error.code} {error.read().decode(errors='replace')}"
    except (urllib.error.URLError, OSError):
        return "none"


def owners():
    return " ".join(f"{port}={health(port)}" for port in OWNER_PORTS)


def guard(before):
    """Stops the run if the owner's apps answer differently than at its start."""
    now = owners()
    if now != before:
        raise SystemExit(f"FAIL the owner's ports changed: {before} -> {now}")


def port_taken(port):
    with socket.socket() as s:
        return s.connect_ex(("127.0.0.1", port)) == 0


def docker(*args, stdin=None, check=True):
    """A docker command's result; with check, a failure stops the run saying what docker said."""
    done = subprocess.run(["docker", *args], input=stdin, capture_output=True, text=True)
    if check and done.returncode:
        raise SystemExit(f"FAIL docker {args[0]}: {(done.stderr or done.stdout).strip()[-600:]}")
    return done


def env_args(env):
    return [arg for name, value in env.items() for arg in ("-e", f"{name}={value}")]


def app_command(image, volume, *command, stdin=None):
    """A BitcoinTX command in a container of its own on the volume, as the
    package's actions run one while the service is stopped."""
    docker("run", "--rm", "-i", "-v", f"{volume}:/data", *env_args(STARTOS_ENV), image, *command, stdin=stdin)


def wait_for(port):
    began, report = time.monotonic(), 30
    while health(port) == "none":
        waited = time.monotonic() - began
        if waited >= WAIT_LIMIT:
            raise SystemExit(f"FAIL the candidate didn't answer in {WAIT_LIMIT // 60} minutes")
        if waited >= report:
            say(f"still waiting for the candidate ({int(waited)} s; it usually takes under 30)")
            report += 30
        time.sleep(1)


def prepare(image, run, password):
    """The volume, set up as StartOS sets it up before the service starts."""
    docker("volume", "create", run)
    say("Set Login Credentials' own command, while the app is stopped (INS-3)")
    app_command(image, run, "python", "-m", "backend.cli", "set-password", "--username", "admin",
                "--password-stdin", stdin=password + "\n")
    app_command(image, run, "python", "-m", "backend.cli", "migrate")


def serve(image, run, port):
    """The candidate's server on the volume, on this computer only."""
    docker("run", "-d", "--name", run, "-p", f"127.0.0.1:{port}:80", "-v", f"{run}:/data",
           *env_args(STARTOS_ENV), image)


def remove(run):
    docker("rm", "-fv", run, check=False)
    docker("volume", "rm", run, check=False)


def browser_steps(url, out, run, password):
    """pages.mjs's run: its exit code, and what it reported per step."""
    python = ROOT / ".venv" / "bin" / "python"
    env = {**os.environ, "GATE_PASSWORD": password, "GATE_CONTAINER": run,
           "GATE_PY": str(python if python.exists() else sys.executable)}
    results = out / "results.json"
    results.unlink(missing_ok=True)  # never an earlier run's, in a folder used again
    code = subprocess.run(["node", str(ROOT / "scripts" / "gate" / "pages.mjs"), url, str(out)], env=env).returncode
    return code, json.loads(results.read_text()) if results.exists() else []


def verdict(reported, code, ports_kept):
    """The run's last line, PASS only when every step ran once and passed, the
    browser script ended well and the owner's ports answered the same."""
    seen = [r["id"] for r in reported]
    failed = [r["id"] for r in reported if r["verdict"] != "PASS"]
    missing = [step for step in STEPS if step not in seen]
    unknown = [step for step in seen if step not in STEPS]
    for step in missing:
        say(f"FAIL {step}: never reported")
    for step in unknown:
        say(f"FAIL {step}: not one of this script's steps")
    if code and not failed:
        say(f"FAIL pages.mjs stopped with exit code {code}")
    ok = not (failed or missing or unknown or code) and len(seen) == len(STEPS) and ports_kept
    passed = len(STEPS) - len(set(failed + missing))
    say(f"{'PASS' if ok else 'FAIL'} {passed} of {len(STEPS)} steps passed"
        + ("" if ports_kept else "; the owner's ports changed"))
    return ok


def main(argv):
    if len(argv) not in (2, 3):
        print(__doc__.split("\n\n")[1])
        return 2
    image = argv[1]
    out = Path(argv[2]) if len(argv) == 3 else Path(tempfile.mkdtemp(prefix="btctx-pages."))
    out.mkdir(parents=True, exist_ok=True)
    port = int(os.environ.get("PORT", "9553"))
    url = local_url(f"http://127.0.0.1:{port}")
    if port in OWNER_PORTS:
        raise SystemExit(f"FAIL port {port} is the owner's: choose another")
    if port_taken(port):
        raise SystemExit(f"FAIL port {port} is in use: stop what runs there, or set PORT")
    before = owners()
    say("needs from you: nothing (Docker and a browser on this computer; under a minute)")
    say(f"the owner's ports before: {before}")
    run = f"btctx-pages-{os.getpid()}"
    password = "".join(secrets.choice(PASSWORD_LETTERS) for _ in range(PASSWORD_LENGTH))
    # A stopped run removes its container too: `finally` runs on these, not on SIGTERM's default
    for stop in (signal.SIGTERM, signal.SIGHUP):
        signal.signal(stop, lambda number, _frame: sys.exit(128 + number))
    try:
        prepare(image, run, password)
        guard(before)
        serve(image, run, port)
        wait_for(port)
        say(f"{image} answers on {url}: {health(port)} (container and volume {run})")
        code, reported = browser_steps(url, out, run, password)
        log = docker("logs", run, check=False)
        (out / "server.log").write_text((log.stdout + log.stderr).replace(password, "<the test login>"))
    finally:
        remove(run)
    after = owners()
    say(f"the owner's ports after: {after}")
    if after != before:
        say(f"FAIL the owner's ports changed: {before} -> {after}")
    say(f"what each step saw, the screenshots and the server's log: {out}")
    return 0 if verdict(reported, code, after == before) else 1


if __name__ == "__main__":
    sys.exit(main(sys.argv))
