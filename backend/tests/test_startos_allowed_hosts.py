"""
StartOS allowed-hosts wiring (startos/startos/allowedHosts.ts + main.ts).

Runs the package's real TypeScript helper in Node and feeds its output into
backend.security_headers.allowed_hosts and AllowedHostsMiddleware, verifying
that every address type StartOS serves (.local, IPv4, IPv6, link-local,
public/private domains, IDN domains, Tor .onion, bridge) is accepted and any
unlisted Host header is refused with 421, while an empty host list fails open.
"""

import json
import shutil
import subprocess
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from backend import security_headers
from backend.main import app

ROOT = Path(__file__).resolve().parents[2]
STARTOS = ROOT / "startos"
HELPER = STARTOS / "startos" / "allowedHosts.ts"
MAIN_TS = STARTOS / "startos" / "main.ts"
TS_PKG = STARTOS / "node_modules" / "typescript" / "lib" / "typescript.js"

ONION = "abcdefghijklmnopqrstuvwxyz234567abcdefghijklmnopqrstuvwx.onion"


def _node_version() -> tuple[int, int] | None:
    if not shutil.which("node"):
        return None
    out = subprocess.run(["node", "-p", "process.versions.node"], capture_output=True, text=True, check=True).stdout
    major, minor, *_ = out.strip().split(".")
    return int(major), int(minor)


def _run_helper(script: str, payload: object) -> object:
    """Execute JS against the real startos/startos/allowedHosts.ts helper."""
    version = _node_version()
    if version is None:
        pytest.skip("node is not installed")
    if TS_PKG.is_file():
        loader = f"""
const fs = require('fs');
const vm = require('vm');
const ts = require({json.dumps(str(TS_PKG))});
const src = fs.readFileSync({json.dumps(str(HELPER))}, 'utf8');
const compiled = ts.transpileModule(src, {{ compilerOptions: {{ module: ts.ModuleKind.CommonJS, target: ts.ScriptTarget.ES2022 }} }}).outputText;
const mod = {{ exports: {{}} }};
vm.runInNewContext(compiled, {{ module: mod, exports: mod.exports, URL, Set, console }});
const helper = mod.exports;
const payload = JSON.parse(process.argv[1]);
const result = (() => {{ {script} }})();
process.stdout.write(JSON.stringify(result));
"""
        cmd = ["node", "-e", loader, json.dumps(payload)]
    elif version >= (22, 18):
        loader = f"""
import * as helper from {json.dumps(HELPER.as_uri())};
const payload = JSON.parse(process.argv[1]);
const result = (() => {{ {script} }})();
process.stdout.write(JSON.stringify(result));
"""
        cmd = ["node", "--no-warnings", "--input-type=module", "-e", loader, json.dumps(payload)]
    else:
        pytest.skip("Node 22.18+ or startos/node_modules/typescript is required")
    res = subprocess.run(cmd, capture_output=True, text=True, check=True)
    return json.loads(res.stdout)


def _host_with(entries: list[str], *, via_interface: bool = True) -> dict:
    rows = [{"hostname": name} for name in entries]
    if via_interface:
        return {"bindings": {80: {"interfaces": {"webui": {"addressInfo": {"hostnames": rows}}}}}}
    return {"bindings": {80: {"addresses": {"effective": rows}}}}


def test_normalize_hostname_handles_all_startos_address_forms():
    cases = {
        "example-server.local": "example-server.local",
        "EXAMPLE-SERVER.LOCAL.": "example-server.local",
        "192.0.2.10": "192.0.2.10",
        "startos.internal": "startos.internal",
        "10.0.3.1": "10.0.3.1",
        "fe80::1": "[fe80::1]",
        "fe80::1%en0": "[fe80::1]",
        "[FD00:0000::1]": "[fd00::1]",
        "[fe80::2%eth0]": "[fe80::2]",
        "B\u00fccher.Example.": "xn--bcher-kva.example",
        ONION: ONION,
        # Loopback names are always allowed by backend/security_headers.py
        "127.0.0.1": None,
        "localhost": None,
        "LOCALHOST.": None,
        "::1": None,
        "[::1]": None,
        # Non-host junk is skipped
        "": None,
        "   ": None,
        "bad/host": None,
        "user@host.lan": None,
        "host.lan:8080": None,
        "a,b": None,
    }
    got = _run_helper(
        "return Object.fromEntries(payload.map((raw) => [raw, helper.normalizeHostname(raw)]));",
        list(cases.keys()),
    )
    assert got == cases


def test_allowed_hosts_from_host_dedupes_sorts_and_falls_back_to_effective():
    # Duplicate hostnames on the same binding (for example two ports on the
    # same .local or IP) must produce the same string so StartOS does not
    # needlessly restart main.
    single_leg = _host_with([
        "127.0.0.1",
        "::1",
        "example-server.local",
        "192.0.2.10",
        "fe80::1",
        "startos.internal",
        "10.0.3.1",
        "btc.example.com",
        "B\u00fccher.Example",
        ONION,
    ])
    duplicate_legs = _host_with([
        "example-server.local",
        "example-server.local",
        "192.0.2.10",
        "192.0.2.10",
        "fe80::1",
        "startos.internal",
        "10.0.3.1",
        "btc.example.com",
        "b\u00fccher.example.",
        ONION,
    ])
    via_effective = _host_with(
        ["example-server.local", "192.0.2.10", "startos.internal"],
        via_interface=False,
    )
    got = _run_helper(
        "return payload.map((h) => helper.allowedHostsFromHost(h, 80, 'webui'));",
        [single_leg, duplicate_legs, via_effective, None, {}, _host_with(["127.0.0.1", "::1"])],
    )
    assert got[0] == got[1]
    assert got[0] == ",".join(sorted([
        "10.0.3.1",
        "192.0.2.10",
        "[fe80::1]",
        ONION,
        "btc.example.com",
        "example-server.local",
        "startos.internal",
        "xn--bcher-kva.example",
    ]))
    assert got[2] == "192.0.2.10,example-server.local,startos.internal"
    # Null, missing bindings, or loopback-only returns empty string (fail-open).
    assert got[3:] == ["", "", ""]


def test_startos_helper_output_matches_backend_allowed_hosts_middleware(fresh_app, monkeypatch):
    """End-to-end parity between allowedHosts.ts and backend/security_headers.py."""
    host = _host_with([
        "127.0.0.1",
        "::1",
        "example-server.local",
        "192.0.2.10",
        "fe80::1",
        "startos.internal",
        "10.0.3.1",
        "btc.example.com",
        "B\u00fccher.Example",
        ONION,
    ])
    raw_env = _run_helper("return helper.allowedHostsFromHost(payload, 80, 'webui');", host)
    assert isinstance(raw_env, str) and raw_env

    monkeypatch.delenv("BTCTX_DESKTOP", raising=False)
    monkeypatch.setenv("BTCTX_ALLOWED_HOSTS", raw_env)
    security_headers.allowed_hosts.cache_clear()

    client = TestClient(app)
    for ok_host in (
        "example-server.local:52130",
        "example-server.local:59359",
        "192.0.2.10:59359",
        "[fe80::1]:59359",
        "startos.internal:59359",
        "10.0.3.1:59359",
        "btc.example.com",
        "xn--bcher-kva.example:59359",
        f"{ONION}:80",
        "127.0.0.1:80",
        "localhost:80",
        "[::1]:80",
    ):
        assert client.get("/api/health", headers={"Host": ok_host}).status_code == 200, ok_host

    for bad_host in ("unlisted.example", "unlisted.example:59359", "other.local:59359", "192.0.2.99:59359"):
        assert client.get("/api/health", headers={"Host": bad_host}).status_code == 421, bad_host


def test_main_ts_watches_own_host_and_passes_allowed_hosts_to_webui():
    text = MAIN_TS.read_text()
    assert "allowedHostsFromHost" in text
    assert "sdk.host" in text and ".getOwn(" in text
    assert "BTCTX_ALLOWED_HOSTS" in text
    assert "exec: { command: sdk.useEntrypoint(), env }" in text
