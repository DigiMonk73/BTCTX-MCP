"""
StartOS allowed-hosts wiring (startos/startos/allowedHosts.ts + main.ts).

Runs the package's real TypeScript helper in Node and feeds its output into
backend.security_headers.allowed_hosts and AllowedHostsMiddleware, verifying
that every address type StartOS serves (.local, IPv4, IPv6, link-local,
public/private domains, IDN domains, Tor .onion, bridge) is accepted and any
unlisted Host header is refused with 421, while an empty host list fails open.
"""

import json
import re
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


def _run_helper(script: str, payload: object, *, capture_warns: bool = False) -> object:
    """Execute JS against the real startos/startos/allowedHosts.ts helper."""
    version = _node_version()
    if version is None:
        pytest.skip("node is not installed")
    if TS_PKG.is_file():
        warn_setup = (
            "const warnings = []; const mockConsole = { ...console, warn: (...a) => warnings.push(a.join(' ')) };"
            if capture_warns
            else "const mockConsole = console;"
        )
        out_expr = "{ result, warnings }" if capture_warns else "result"
        loader = f"""
const fs = require('fs');
const vm = require('vm');
const ts = require({json.dumps(str(TS_PKG))});
const src = fs.readFileSync({json.dumps(str(HELPER))}, 'utf8');
const compiled = ts.transpileModule(src, {{ compilerOptions: {{ module: ts.ModuleKind.CommonJS, target: ts.ScriptTarget.ES2022 }} }}).outputText;
const mod = {{ exports: {{}} }};
{warn_setup}
vm.runInNewContext(compiled, {{ module: mod, exports: mod.exports, URL, Set, console: mockConsole }});
const helper = mod.exports;
const payload = JSON.parse(process.argv[1]);
const result = (() => {{ {script} }})();
process.stdout.write(JSON.stringify({out_expr}));
"""
        cmd = ["node", "-e", loader, json.dumps(payload)]
    elif version >= (22, 18):
        warn_setup = (
            "const warnings = []; console.warn = (...a) => warnings.push(a.join(' '));"
            if capture_warns
            else ""
        )
        out_expr = "{ result, warnings }" if capture_warns else "result"
        loader = f"""
import * as helper from {json.dumps(HELPER.as_uri())};
{warn_setup}
const payload = JSON.parse(process.argv[1]);
const result = (() => {{ {script} }})();
process.stdout.write(JSON.stringify({out_expr}));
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


def test_allowed_hosts_from_host_selects_requested_port_interface_and_precedence():
    """With multiple bindings and interfaces, allowedHostsFromHost reads only
    the requested port and interface id, preferring interfaces[id].addressInfo
    over addresses.effective and falling back to effective when omitted."""
    multi = {
        "bindings": {
            80: {
                "interfaces": {
                    "webui": {"addressInfo": {"hostnames": [{"hostname": "webui.local"}]}},
                    "mcp": {"addressInfo": {"hostnames": [{"hostname": "mcp.local"}]}},
                },
                "addresses": {"effective": [{"hostname": "effective-80.local"}]},
            },
            8080: {
                "interfaces": {
                    "webui": {"addressInfo": {"hostnames": [{"hostname": "other-port-webui.local"}]}},
                },
                "addresses": {"effective": [{"hostname": "other-port-effective.local"}]},
            },
        },
    }
    fallback_80 = {
        "bindings": {
            80: {
                "interfaces": {
                    "mcp": {"addressInfo": {"hostnames": [{"hostname": "mcp.local"}]}},
                },
                "addresses": {"effective": [{"hostname": "effective-only.local"}]},
            },
            8080: {
                "addresses": {"effective": [{"hostname": "other-port-effective.local"}]},
            },
        },
    }
    got = _run_helper(
        """
        const [multi, fallback] = payload;
        return {
          webui80: helper.allowedHostsFromHost(multi, 80, 'webui'),
          mcp80: helper.allowedHostsFromHost(multi, 80, 'mcp'),
          webui8080: helper.allowedHostsFromHost(multi, 8080, 'webui'),
          fallback80: helper.allowedHostsFromHost(fallback, 80, 'webui'),
          missingPort: helper.allowedHostsFromHost(multi, 9999, 'webui'),
        };
        """,
        [multi, fallback_80],
    )
    assert got == {
        "webui80": "webui.local",
        "mcp80": "mcp.local",
        "webui8080": "other-port-webui.local",
        "fallback80": "effective-only.local",
        "missingPort": "",
    }


def test_allowed_hosts_from_host_with_empty_interface_host_list():
    """An interface present with an empty hostnames list yields an empty
    string rather than falling back to addresses.effective."""
    empty_iface = {
        "bindings": {
            80: {
                "interfaces": {
                    "webui": {"addressInfo": {"hostnames": []}},
                },
                "addresses": {"effective": [{"hostname": "effective-80.local"}]},
            },
        },
    }
    got = _run_helper(
        "return helper.allowedHostsFromHost(payload, 80, 'webui');",
        empty_iface,
    )
    assert got == ""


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


def test_allowed_hosts_env_sets_variable_only_when_non_empty():
    got = _run_helper(
        "return [...payload, undefined].map((raw) => helper.allowedHostsEnv(raw));",
        ["example-server.local,192.0.2.10", "", "   ", None, 123, {}, True, []],
    )
    assert got == [
        {"BTCTX_ALLOWED_HOSTS": "example-server.local,192.0.2.10"},
        {},
        {},
        {},
        {},
        {},
        {},
        {},
        {},
    ]


def test_allowed_hosts_env_says_when_startos_gave_no_list():
    """No list (the SDK's const() resolves undefined once its context has
    been left) isn't an empty list: the setting stays unset, and the log
    says the check is off. An empty list says nothing."""
    out = _run_helper(
        "return [...payload, undefined].map((raw) => helper.allowedHostsEnv(raw));",
        ["example-server.local", "", "   ", None, 123],
        capture_warns=True,
    )
    assert out["result"] == [{"BTCTX_ALLOWED_HOSTS": "example-server.local"}, {}, {}, {}, {}, {}]
    assert out["warnings"] == ["BTCTX_ALLOWED_HOSTS: no address list from StartOS: the address check is off"] * 3


def test_one_startos_row_gives_at_most_one_allowed_host():
    """URL parsing turns "%2C" and three other comma forms into a comma,
    which BitcoinTX reads as the end of an entry: such a name is dropped and
    said in the log, never split into two (Start9's review of 2.0.5:0)."""
    rows = [f"a{comma}b.example" for comma in (",", "%2C", "%2c", "\uff0c", "\ufe50", "\ufe10")]
    out = _run_helper(
        "return payload.map((h) => helper.allowedHostsFromHost(h, 80, 'webui'));",
        [_host_with([row]) for row in rows] + [_host_with([*rows, "example-server.local"])],
        capture_warns=True,
    )
    assert out["result"] == [""] * len(rows) + ["example-server.local"]
    assert len(out["warnings"]) == 4  # one for each way it is shown (non-ASCII as "?")


def test_every_allowed_host_the_package_writes_is_a_name_the_app_reads():
    """Any character inside a row: nothing written, or one entry the app reads as that same name."""
    rows = [f"a{chr(code)}b.example" for code in range(0x21, 0x250)]
    rows += [f"a%{code:02x}b.example" for code in range(0x100)]
    got = _run_helper(
        "return payload.map((h) => helper.allowedHostsFromHost(h, 80, 'webui'));",
        [_host_with([row]) for row in rows],
    )
    assert any(got)
    for row, value in zip(rows, got):
        assert security_headers.allowed_hosts(value) == ({value} if value else set()), (row, value)


def test_normalize_hostname_logs_dropped_unusable_names_once():
    long_bad = "a" * 80 + ":8080"
    long_non_ascii_bad = "\u00e9" * 80 + ":8080"
    non_ascii_bad = "odd\x7f\u0085\u2028\u2029\u202ehost.lan:8080"
    quoted_ctrl_bad = 'bad"\r\n\\x:8080'
    out = _run_helper(
        "return payload.map((raw) => helper.normalizeHostname(raw));",
        [
            "box.123",
            "box.123",
            "host.lan:8080",
            "%2e",
            "user:secret@host.lan",
            "other:pw@host.lan",
            "user\u202e:pw@host.lan",
            "evil\r\n\x1b[31mhost.lan",
            non_ascii_bad,
            quoted_ctrl_bad,
            long_bad,
            long_non_ascii_bad,
            "127.0.0.1",
            "localhost",
            "LOCALHOST.",
            "::1",
            "[::1]",
            "",
            "   ",
        ],
        capture_warns=True,
    )
    assert out["result"] == [None] * 19
    warnings = out["warnings"]
    assert len(warnings) == 9
    assert "BTCTX_ALLOWED_HOSTS" in warnings[0] and "box.123" in warnings[0]
    assert "host.lan:8080" in warnings[1]
    assert "%2e" in warnings[2]
    assert 'a value with "@" in it' in warnings[3]
    assert "secret" not in warnings[3] and "user" not in warnings[3] and "\u202e" not in warnings[3]
    assert "\r" not in warnings[4] and "\n" not in warnings[4] and "\x1b" not in warnings[4]
    assert "evil???[31mhost.lan" in warnings[4]
    for bad_ch in ("\x7f", "\u0085", "\u2028", "\u2029", "\u202e"):
        assert bad_ch not in warnings[5], repr(bad_ch)
    assert "odd?????host.lan:8080" in warnings[5]
    assert r'"bad\"??\\x:8080"' in warnings[6]
    assert ("a" * 60 + "…") in warnings[7] and ("a" * 61) not in warnings[7]
    assert ("?" * 60 + "…") in warnings[8] and ("?" * 61) not in warnings[8] and "\u00e9" not in warnings[8]


def test_normalize_hostname_caps_dropped_host_warnings():
    out = _run_helper(
        "return payload.map((raw) => helper.normalizeHostname(raw));",
        [f"bad-{i}.123" for i in range(70)],
        capture_warns=True,
    )
    assert out["result"] == [None] * 70
    assert len(out["warnings"]) == 64


def test_main_ts_watches_own_host_and_passes_allowed_hosts_to_webui():
    """Pin the exact main.ts wiring so .once(), a wrong port/host/interface id,
    a shadowed import, a constant or override value, or an omitted spread all
    fail this test."""
    text = MAIN_TS.read_text()
    no_comments = re.sub(r"/\*.*?\*/", "", text, flags=re.S)
    no_comments = re.sub(r"(?<!:)//.*", "", no_comments)
    code = " ".join(no_comments.split())

    assert re.search(r"import \{[^}]*\ballowedHostsEnv\b[^}]*\} from '\./allowedHosts'", code)
    assert re.search(r"import \{[^}]*\ballowedHostsFromHost\b[^}]*\} from '\./allowedHosts'", code)
    assert re.search(r"import \{[^}]*\bhostId\b[^}]*\} from '\./interfaces'", code)
    assert re.search(r"import \{[^}]*\bwebUiInterfaceId\b[^}]*\} from '\./interfaces'", code)
    assert re.search(r"import \{[^}]*\buiPort\b[^}]*\} from '\./utils'", code)

    setup_main = code[code.index("sdk.setupMain"):]
    for name in ("uiPort", "hostId", "webUiInterfaceId", "allowedHostsEnv", "allowedHostsFromHost"):
        assert not re.search(rf"\bas\s+{name}\b|\b{name}\s+as\b", code), (
            f"main.ts must not alias-import {name}"
        )
        assert not re.search(rf"\b(?:const|let|var|function)\s+{name}\b", code), (
            f"main.ts must not locally declare {name}"
        )
        assert len(re.findall(rf"\b{name}\b", setup_main)) == 1, (
            f"main.ts setupMain must reference {name} only once (no shadowing)"
        )

    watch = re.search(
        r"const (?P<var>\w+) = await sdk\.host\s*\.getOwn\(\s*effects,\s*hostId,\s*"
        r"\(\s*(?P<arg>\w+)\s*\)\s*=>\s*allowedHostsFromHost\(\s*(?P=arg),\s*uiPort,\s*webUiInterfaceId\s*\),?\s*\)\s*\.const\(\)",
        code,
    )
    assert watch is not None, "main.ts must watch hostId/uiPort/webUiInterfaceId with .const()"
    var = watch.group("var")

    assert code.count("const env =") == 1
    env_block = re.search(r"const env = \{(?P<body>[^}]+)\}", code)
    assert env_block is not None, "main.ts must build a shared env object"
    assert f"...allowedHostsEnv({var})" in env_block.group("body")
    assert re.search(rf"\.\.\.allowedHostsEnv\({var}\),?\s*$", env_block.group("body")), (
        "the helper's spread must be the last entry of env: a later one could replace its value"
    )
    assert "BTCTX_ALLOWED_HOSTS" not in env_block.group("body")

    migrate = re.search(r"\.addOneshot\(\s*['\"]migrate['\"]\s*,\s*\{(?P<body>.*?)\}\s*\)", code)
    assert migrate is not None, "main.ts must register the migrate oneshot"
    webui = re.search(r"\.addDaemon\(\s*['\"]webui['\"]\s*,\s*\{(?P<body>.*?)\}\s*\)", code)
    assert webui is not None, "main.ts must register the webui daemon"
    assert watch.end() < env_block.start() < migrate.start() < webui.start()
    assert not re.search(rf"\b{var}\b", code[watch.end():env_block.start()]), (
        f"main.ts must not touch {var} between .const() and const env"
    )
    assert not re.search(r"\benv\b", code[env_block.end():migrate.start()]), (
        "main.ts must not reference or mutate env between its literal and migrate"
    )
    assert re.search(r"exec:\s*\{[^{}]*,\s*env\s*,?\s*\}", migrate.group("body")), (
        "migrate must pass env shorthand to exec"
    )
    # After const env = { ... }, env is referenced only as shorthand in migrate and webui exec
    # (no post-literal Object.assign, delete, or property mutation).
    assert len(re.findall(r"\benv\b", code[env_block.end():])) == 2, (
        "env should appear only in migrate and webui exec after its literal; "
        "update this count intentionally if another step shares env"
    )
    assert "exec: { command: sdk.useEntrypoint(), env }" in webui.group("body")


def test_startos_docs_list_allowed_hosts_env():
    readme = (STARTOS / "README.md").read_text()
    compat = (ROOT / "docs" / "STARTOS_COMPATIBILITY.md").read_text()
    assert "| Environment" in readme
    env_row = next(line for line in readme.splitlines() if line.startswith("| Environment"))
    assert "BTCTX_ALLOWED_HOSTS" in env_row
    assert "the app's words name the action" not in env_row
    assert "its start-up line gives the count of enabled addresses, not their names" in env_row
    yaml_block = readme.split("startos_managed_env_vars:", 1)[1].split("dependencies:", 1)[0]
    assert "- BTCTX_ALLOWED_HOSTS" in yaml_block
    assert "BTCTX_ALLOWED_HOSTS" in compat.split("## Quick reference", 1)[1]
