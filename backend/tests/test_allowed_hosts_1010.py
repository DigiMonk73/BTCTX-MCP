"""
A server's optional list of the names it is served at (#1010):
BTCTX_ALLOWED_HOSTS, for Docker and a run from source. Set, a request asked
under any other name is refused (421) before login or anything else:
a page whose own name points at the server (DNS rebinding) then reaches
nothing, not even the routes that answer without a login. 127.0.0.1,
localhost and [::1] always pass. Unset, every name is answered, as before.

On StartOS, the package sets it automatically from the service's enabled
StartOS addresses (test_startos_allowed_hosts.py).
The Mac app keeps its own, fixed rule (test_login_protection.py).
"""

import inspect
import logging

import pytest
from fastapi.testclient import TestClient

from backend import main, security_headers
from backend.main import app
from backend.tests.conftest import default_login

SETTING = "BTCTX_ALLOWED_HOSTS"
LISTED = "ledger.lan, Books.Example.com:8443, [FD00::1], fd00:0::2, https://tax.example.org/, 192.168.1.20"
SERVED = ("ledger.lan", "ledger.lan:8080", "LEDGER.LAN:8080", "ledger.lan.", "ledger.lan.:8080",
          "books.example.com", "books.example.com:443", "[fd00::1]", "[fd00::1]:8080", "[FD00:0:0::1]:8080",
          "[fd00::2]:80", "tax.example.org", "192.168.1.20:8080")
THIS_COMPUTER = ("127.0.0.1", "127.0.0.1:8080", "localhost:8080", "LOCALHOST", "[::1]:8080", "localhost.",
                 "localhost.:8080", "[0:0:0:0:0:0:0:1]:8080")
OTHER = ("attacker.example", "attacker.example:8080", "ledger.lan.attacker.example", "xledger.lan",
         "sub.ledger.lan", "a.b.ledger.lan:8080", "lan", "example.com", "[::ffff:192.168.1.20]",
         "ledger.lan:8080.attacker.example", "ledger.lan:abc", "ledger.lan..", "ledger.lan@attacker.example",
         "[fd00::3]:8080", "fd00::1", "192.168.1.21", "192.168.1.20.attacker.example", "", " ", "[",
         "[::1].attacker.example", "localhost.attacker.example", "[fd00::1%eth0]", "[fd00::1%25x]:8080",
         "[::ffff:127.0.0.1]", "127.1", "2130706433", "0.0.0.0", "ledger.lan:+80", "ledger.lan:80:80")


def asked_at(name: str, method: str = "GET", path: str = "/api/health", **kwargs):
    return TestClient(app).request(method, path, headers={"Host": name}, **kwargs)


@pytest.fixture
def listed(monkeypatch):
    monkeypatch.delenv("BTCTX_DESKTOP", raising=False)
    monkeypatch.delenv("BTCTX_HOST", raising=False)
    monkeypatch.setenv(SETTING, LISTED)


def test_a_listed_name_is_answered_however_it_is_written(fresh_app, listed):
    for name in (*SERVED, *THIS_COMPUTER):
        assert asked_at(name).status_code == 200, name


def test_another_name_is_refused_before_login_and_every_route(fresh_app, listed):
    """Every route and the page alike, the ones that answer without a login
    included, and nothing is tried: a refused login counts for no throttle,
    and a body's size is never looked at."""
    for name in OTHER:
        assert asked_at(name).status_code == 421, name
    for method, path in (("GET", "/"), ("GET", "/api/users/setup-status"), ("GET", "/api/protected"),
                         ("POST", "/api/users/reset-account")):
        assert asked_at("attacker.example:8080", method, path).status_code == 421, path
    for _ in range(30):  # far past what the login throttle allows
        assert asked_at("attacker.example:8080", "POST", "/api/login", json=default_login()).status_code == 421
    assert asked_at("ledger.lan:8080", "POST", "/api/login", json=default_login()).status_code == 200
    too_large = {"Host": "attacker.example", "Content-Length": str(6 * 1024 * 1024)}
    assert TestClient(app).post("/api/login", headers=too_large, content=b"{}").status_code == 421


def test_the_check_stands_outside_the_body_limit_and_inside_the_headers():
    """Outermost first: the refusal carries the security headers, an error
    in it is answered as any unexpected one, and nothing behind it runs."""
    order = [added.cls.__name__ for added in app.user_middleware]
    at = order.index("AllowedHostsMiddleware")
    assert order.index("SecurityHeadersMiddleware") < order.index("UnexpectedErrorMiddleware") < at
    assert all(at < order.index(name) for name in (
        "BodyLimitMiddleware", "LocalAddressOnlyMiddleware", "CrossSiteGuardMiddleware", "PageVersionMiddleware",
        "SessionMiddleware"))


def test_the_refusal_says_which_name_was_asked_and_what_to_set(fresh_app, listed):
    refused = asked_at("Books.Example.org:8080")
    assert refused.status_code == 421 and refused.headers["x-content-type-options"] == "nosniff"
    assert refused.json()["detail"] == (
        'Refused: BitcoinTX isn\'t served at "books.example.org". If that is your address for it, '
        "add it to BTCTX_ALLOWED_HOSTS and restart BitcoinTX.")
    # Only a name or an address is sent back, and none without end
    for odd in ('evil"<script>.example', '[fd00::9%"><img src=x> sign in at evil.example]', "[fd00::9%eth0]"):
        said = asked_at(odd).json()["detail"]
        assert said.startswith("Refused: BitcoinTX isn't served at that name. If that is your address"), odd
    assert len(asked_at("a" * 5000 + ".example").json()["detail"]) < 250


@pytest.mark.parametrize("host", ["ledger.lan\xa0", "\x85ledger.lan", "ledger.lan:\xb2", "ledger.lan:\u0663",
                                  "ledger.lan\x1f", "led\u0261er.lan", "[fd00::1%eth0]", "[fd00::1", "fd00::1]"])
def test_only_a_browsers_own_writing_of_a_name_is_that_name(host):
    """Spaces and digits of other alphabets are no part of a Host header."""
    assert security_headers._served_name(host) is None


@pytest.mark.parametrize("host", [b"ledger.lan\x1f", b"ledger.lan\x0c", b"\x1cledger.lan", b"ledger.lan\xa0",
                                  b"\x85ledger.lan", b"ledger.lan:\xb2"])
def test_the_check_reads_the_host_header_as_sent(listed, host):
    """Its bytes, on a request made by hand: a client's library writes some
    of them another way."""
    import asyncio

    sent = []

    async def send(message):
        sent.append(message)

    async def receive():
        return {"type": "http.request", "body": b"", "more_body": False}

    async def reached(scope, receive, send):
        raise AssertionError("the request went past the check")

    scope = {"type": "http", "method": "GET", "path": "/api/health", "headers": [(b"host", host)]}
    asyncio.run(security_headers.AllowedHostsMiddleware(reached)(scope, receive, send))
    assert sent[0]["status"] == 421


def test_only_the_host_header_counts(fresh_app, listed):
    """A page chooses its X-Forwarded-Host, never its Host."""
    forged = {"Host": "attacker.example", "X-Forwarded-Host": "ledger.lan", "Forwarded": "host=ledger.lan"}
    assert TestClient(app).get("/api/health", headers=forged).status_code == 421
    kept = {"Host": "ledger.lan", "X-Forwarded-Host": "attacker.example"}
    assert TestClient(app).get("/api/health", headers=kept).status_code == 200


@pytest.mark.parametrize("raw", [None, "", "   ", " , ,"])
def test_unset_every_name_is_answered_as_before(fresh_app, monkeypatch, raw):
    """No answer changes: the same status and body under any name."""
    monkeypatch.delenv("BTCTX_DESKTOP", raising=False)
    if raw is None:
        monkeypatch.delenv(SETTING, raising=False)
    else:
        monkeypatch.setenv(SETTING, raw)
    for method, path in (("GET", "/api/health"), ("GET", "/"), ("GET", "/api/users/setup-status"),
                         ("GET", "/api/protected"), ("POST", "/api/login")):
        here = asked_at("localhost:8080", method, path)
        for name in OTHER:
            there = asked_at(name, method, path)
            assert (there.status_code, there.content) == (here.status_code, here.content), (name, path)


@pytest.mark.parametrize("raw", ["http://", "???, !!", "ledger.lan/", "[fd00::zz]", "-ledger.lan", "ledger..lan",
                                 "*", "*.lan", ".lan", "user@ledger.lan", "http://[192.168.1.20]:8080", "http://[",
                                 "https://[x]/", "http://ledger\u2100.lan", "b\u00fccher.example", '"', "[fd00::1%eth0]",
                                 "ledger lan", "ledger.lan books.example", "ledger.lan;books.example",
                                 "ledger.lan: 8080", "localhost # this computer"])
def test_a_setting_with_no_usable_name_checks_nothing_and_says_so(fresh_app, monkeypatch, caplog, raw):
    """A typo must not lock the operator out: with nothing to compare a
    request with, every name is answered, and the log says the check is off."""
    monkeypatch.delenv("BTCTX_DESKTOP", raising=False)
    monkeypatch.setenv(SETTING, raw)
    security_headers.allowed_hosts.cache_clear()
    with caplog.at_level(logging.WARNING, logger="backend.security_headers"):
        assert asked_at("attacker.example").status_code == 200
        assert asked_at("attacker.example").status_code == 200
    said = [record.getMessage() for record in caplog.records]
    assert len([line for line in said if "the address check is off" in line]) == 1, said  # once, not per request


def test_a_part_that_is_no_name_is_left_out_and_said(fresh_app, monkeypatch, caplog):
    """The rest of the list still counts, and no part can fail a request,
    this computer's own included. What is logged of a part is never a
    URL's sign-in, nor longer than a line."""
    monkeypatch.delenv("BTCTX_DESKTOP", raising=False)
    monkeypatch.setenv(SETTING, "ledger.lan, tax/ledger, http://[192.168.1.20]:8080, b\u00fccher.example, "
                                "http://owner:s3cret@books.example, " + "x" * 5000 + "!")
    security_headers.allowed_hosts.cache_clear()
    with caplog.at_level(logging.WARNING, logger="backend.security_headers"):
        assert asked_at("ledger.lan").status_code == 200
        assert asked_at("127.0.0.1:8080").status_code == 200
        assert asked_at("attacker.example").status_code == 421
    assert [record.getMessage() for record in caplog.records] == [
        'BTCTX_ALLOWED_HOSTS: "tax/ledger" is not a name or an address, left out',
        'BTCTX_ALLOWED_HOSTS: "http://[192.168.1.20]:8080" is not a name or an address, left out',
        'BTCTX_ALLOWED_HOSTS: "b\u00fccher.example" is left out: write a name with other than ASCII letters as the '
        "address bar's xn-- form",
        'BTCTX_ALLOWED_HOSTS: a part with "@" in it is not a name or an address, left out',
        'BTCTX_ALLOWED_HOSTS: "' + "x" * 60 + '"… is not a name or an address, left out']


def test_the_start_says_what_the_setting_does(monkeypatch, caplog):
    """Read at the first request only, a check that fell off would go
    unseen while the operator's own browser works."""
    monkeypatch.delenv("BTCTX_DESKTOP", raising=False)
    monkeypatch.delenv("BTCTX_HOST", raising=False)
    assert "say_allowed_hosts()" in inspect.getsource(main.lifespan)

    def said(raw):
        security_headers.allowed_hosts.cache_clear()
        caplog.clear()
        monkeypatch.setenv(SETTING, raw)
        with caplog.at_level(logging.INFO, logger="backend.security_headers"):
            security_headers.say_allowed_hosts()
        return [(record.levelname, record.getMessage()) for record in caplog.records]

    assert said("Ledger.lan, [fd00::1]") == [("INFO", "BTCTX_ALLOWED_HOSTS: BitcoinTX answers only at [fd00::1], "
                                                      "ledger.lan, 127.0.0.1, localhost and [::1]")]
    assert said("ledger.lan/") == [
        ("WARNING", 'BTCTX_ALLOWED_HOSTS: "ledger.lan/" is not a name or an address, left out'),
        ("WARNING", "BTCTX_ALLOWED_HOSTS names no address: the address check is off")]
    assert said("  ") == []
    monkeypatch.setenv("BTCTX_DESKTOP", "1")
    assert said("ledger.lan") == []


@pytest.mark.parametrize("raw, names", [
    (None, set()), ("", set()), ("ledger.lan", {"ledger.lan"}),
    ("LEDGER.lan.:8080 ,ledger.lan", {"ledger.lan"}),
    ("ledger.lan ,\tbooks.example\n", {"ledger.lan", "books.example"}),
    ('"ledger.lan"', {"ledger.lan"}), ("'ledger.lan', 'books.example:8443'", {"ledger.lan", "books.example"}),
    ("ledger.lan: 8080, localhost # this computer, a;b, books.example evil.example", set()),
    ("http://ledger.lan/my path;x", {"ledger.lan"}),
    ("http://ledger.lan:8080/path?x=1", {"ledger.lan"}),
    ("[::FFFF:192.168.1.20]:80, FD00::1, 10.0.0.5:8080", {"[::ffff:192.168.1.20]", "[fd00::1]", "10.0.0.5"}),
    ("xn--bcher-kva.example, a_b.example, 1.example", {"xn--bcher-kva.example", "a_b.example", "1.example"}),
])
def test_the_names_a_setting_lists(raw, names):
    assert security_headers.allowed_hosts(raw) == names


@pytest.mark.parametrize("raw", ["ledger.lan", "http://[192.168.1.20]"])
def test_the_mac_app_keeps_its_own_rule(fresh_app, monkeypatch, raw):
    """The list never widens what the Mac app answers, nor is it read there:
    the refusal is the Mac app's own, for a listed name and any other."""
    monkeypatch.setenv("BTCTX_DESKTOP", "1")
    monkeypatch.setenv(SETTING, raw)
    security_headers.allowed_hosts.cache_clear()
    for name in ("ledger.lan:8765", "attacker.example:8765"):
        refused = asked_at(name)
        assert refused.status_code == 421 and "Mac app" in refused.json()["detail"], name
    assert asked_at("127.0.0.1:8765").status_code == 200


@pytest.mark.parametrize("host_env", ["startos", " StartOS "])
def test_startos_changes_the_words_never_which_names_are_answered(fresh_app, listed, monkeypatch, host_env):
    monkeypatch.setenv("BTCTX_HOST", host_env)
    for name in (*SERVED, *THIS_COMPUTER):
        assert asked_at(name).status_code == 200, name
    for name in (
        *OTHER,
        "other-server.local",
        "other-server.local:8080",
        "unlisted.onion",
        "192.168.1.21:8080",
        "10.0.3.9",
        "[fe80::9]:8080",
        "other.internal",
        "xn--bcher-kva.example",
        "other-server",
    ):
        assert asked_at(name).status_code == 421, name
    assert "_is_startos" not in inspect.getsource(security_headers.AllowedHostsMiddleware._refuse)


def test_is_startos_delegates_to_outbound_host(monkeypatch):
    """BTCTX_HOST has one reader (outbound.host()); _is_startos() delegates to it."""
    from backend.services import outbound

    src = inspect.getsource(security_headers._is_startos)
    assert "outbound.host()" in src and "os.environ" not in src
    for env, expected in (
        ({}, False),
        ({"BTCTX_DESKTOP": "1"}, False),
        ({"BTCTX_HOST": "startos"}, True),
        ({"BTCTX_HOST": " StartOS "}, True),
        ({"BTCTX_HOST": "startos", "BTCTX_DESKTOP": "1"}, True),
        ({"BTCTX_HOST": "server"}, False),
        ({"BTCTX_HOST": "mac"}, False),
        ({"BTCTX_HOST": "somewhere", "BTCTX_DESKTOP": "1"}, False),
        ({"BTCTX_HOST": "startos2"}, False),
        ({"BTCTX_HOST": "not-startos"}, False),
        ({"BTCTX_HOST": "start os"}, False),
    ):
        monkeypatch.delenv("BTCTX_HOST", raising=False)
        monkeypatch.delenv("BTCTX_DESKTOP", raising=False)
        for k, v in env.items():
            monkeypatch.setenv(k, v)
        assert security_headers._is_startos() is expected, env
        assert (outbound.host() == "startos") is expected, env

    monkeypatch.setattr(outbound, "host", lambda: "startos")
    assert security_headers._is_startos() is True
    monkeypatch.setattr(outbound, "host", lambda: "server")
    assert security_headers._is_startos() is False


@pytest.mark.parametrize("host_env", ["startos", " StartOS "])
def test_startos_refusal_points_to_interfaces_instead_of_env_var(fresh_app, listed, monkeypatch, host_env):
    """On StartOS, a 421 names the Interfaces tab rather than BTCTX_ALLOWED_HOSTS."""
    monkeypatch.setenv("BTCTX_HOST", host_env)
    refused = asked_at("Books.Example.org:8080")
    assert refused.status_code == 421 and refused.headers["x-content-type-options"] == "nosniff"
    detail = refused.json()["detail"]
    assert detail == (
        'Refused: BitcoinTX isn\'t served at "books.example.org". Open BitcoinTX from '
        "Interfaces > Web UI in StartOS, or enable or add that address on BitcoinTX's Web UI interface in StartOS.")
    assert "BTCTX_ALLOWED_HOSTS" not in detail

    odd = asked_at('evil"<script>.example')
    assert odd.status_code == 421
    assert odd.json()["detail"].startswith(
        "Refused: BitcoinTX isn't served at that name. Open BitcoinTX from Interfaces > Web UI")
    long_refused = asked_at("a" * 5000 + ".example")
    assert long_refused.status_code == 421 and len(long_refused.json()["detail"]) < 300


def test_non_startos_and_mac_refusals_keep_their_own_wording(fresh_app, listed, monkeypatch):
    """Docker/source keep the env-var wording; the Mac app keeps its own rule even if BTCTX_HOST=startos."""
    for other_host in (None, "server", "mac", "startos2", "not-startos", "start os"):
        if other_host is None:
            monkeypatch.delenv("BTCTX_HOST", raising=False)
        else:
            monkeypatch.setenv("BTCTX_HOST", other_host)
        refused = asked_at("attacker.example")
        assert refused.status_code == 421
        assert "add it to BTCTX_ALLOWED_HOSTS" in refused.json()["detail"]

    monkeypatch.setenv("BTCTX_HOST", "startos")
    monkeypatch.setenv("BTCTX_DESKTOP", "1")
    mac_refused = asked_at("attacker.example:8765")
    assert mac_refused.status_code == 421 and "Mac app" in mac_refused.json()["detail"]


def test_startos_startup_log_counts_addresses_without_listing_them(monkeypatch, caplog):
    """On StartOS, the startup INFO line logs only the count so .local, LAN IPs,
    .onion addresses and custom domains stay out of the start-up log line."""
    monkeypatch.delenv("BTCTX_DESKTOP", raising=False)
    monkeypatch.setenv("BTCTX_HOST", " StartOS ")

    def said(raw):
        security_headers.allowed_hosts.cache_clear()
        caplog.clear()
        if raw is None:
            monkeypatch.delenv(SETTING, raising=False)
        else:
            monkeypatch.setenv(SETTING, raw)
        with caplog.at_level(logging.INFO, logger="backend.security_headers"):
            security_headers.say_allowed_hosts()
        return [(record.levelname, record.getMessage()) for record in caplog.records]

    assert said("example-server.local") == [(
        "INFO",
        "BTCTX_ALLOWED_HOSTS: BitcoinTX answers only at 1 enabled StartOS address "
        "(plus 127.0.0.1, localhost and [::1])",
    )]
    onion = "abcdefghijklmnopqrstuvwxyz234567abcdefghijklmnopqrstuvwx.onion"
    plural = said(f"example-server.local, EXAMPLE-SERVER.LOCAL., 192.0.2.10, {onion}, 127.0.0.1, [::1]")
    assert plural == [(
        "INFO",
        "BTCTX_ALLOWED_HOSTS: BitcoinTX answers only at 3 enabled StartOS addresses "
        "(plus 127.0.0.1, localhost and [::1])",
    )]
    for secret_addr in ("example-server.local", "192.0.2.10", onion):
        assert secret_addr not in plural[0][1]

    assert said("127.0.0.1, localhost") == [(
        "INFO",
        "BTCTX_ALLOWED_HOSTS: BitcoinTX answers only at 0 enabled StartOS addresses "
        "(plus 127.0.0.1, localhost and [::1])",
    )]
    assert said("ledger.lan/") == [
        ("WARNING", 'BTCTX_ALLOWED_HOSTS: "ledger.lan/" is not a name or an address, left out'),
        ("WARNING", "BTCTX_ALLOWED_HOSTS names no address: the address check is off"),
    ]
    assert said(None) == []
    assert said("   ") == []

    monkeypatch.setenv("BTCTX_DESKTOP", "1")
    assert said("example-server.local") == []

    monkeypatch.delenv("BTCTX_DESKTOP", raising=False)
    for other_host in ("server", "startos2", "not-startos", "start os"):
        monkeypatch.setenv("BTCTX_HOST", other_host)
        assert said("Ledger.lan, [fd00::1]") == [(
            "INFO",
            "BTCTX_ALLOWED_HOSTS: BitcoinTX answers only at [fd00::1], ledger.lan, 127.0.0.1, localhost and [::1]",
        )]


def test_security_headers_docstring_covers_startos_allowed_hosts():
    assert "StartOS's package never sets it" not in (security_headers.__doc__ or "")
    assert "enabled Web UI addresses" in (security_headers.__doc__ or "")
