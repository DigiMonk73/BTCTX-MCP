"""
A server's optional list of the names it is served at (#1010):
BTCTX_ALLOWED_HOSTS, for Docker and a run from source. Set, a request asked
under any other name is refused (421) before login or anything else:
a page whose own name points at the server (DNS rebinding) then reaches
nothing, not even the routes that answer without a login. 127.0.0.1,
localhost and [::1] always pass. Unset, every name is answered, as before.

StartOS never sets it: StartOS itself refuses a name it doesn't serve.
The Mac app keeps its own, fixed rule (test_login_protection.py).
"""

import logging

import pytest
from fastapi.testclient import TestClient

from backend import security_headers
from backend.main import app
from backend.tests.conftest import default_login

SETTING = "BTCTX_ALLOWED_HOSTS"
LISTED = "ledger.lan, Books.Example.com:8443, [FD00::1], fd00:0::2, https://tax.example.org/, 192.168.1.20"
SERVED = ("ledger.lan", "ledger.lan:8080", "LEDGER.LAN:8080", "ledger.lan.", "ledger.lan.:8080",
          "books.example.com", "books.example.com:443", "[fd00::1]", "[fd00::1]:8080", "[FD00:0:0::1]:8080",
          "[fd00::2]:80", "tax.example.org", "192.168.1.20:8080")
THIS_COMPUTER = ("127.0.0.1", "127.0.0.1:8080", "localhost:8080", "LOCALHOST", "[::1]:8080")
OTHER = ("attacker.example", "attacker.example:8080", "ledger.lan.attacker.example", "xledger.lan",
         "ledger.lan:8080.attacker.example", "ledger.lan:abc", "ledger.lan..", "ledger.lan@attacker.example",
         "[fd00::3]:8080", "fd00::1", "192.168.1.21", "192.168.1.20.attacker.example", "", " ", "[",
         "[::1].attacker.example", "localhost.attacker.example")


def asked_at(name: str, method: str = "GET", path: str = "/api/health", **kwargs):
    return TestClient(app).request(method, path, headers={"Host": name}, **kwargs)


@pytest.fixture
def listed(monkeypatch):
    monkeypatch.delenv("BTCTX_DESKTOP", raising=False)
    monkeypatch.setenv(SETTING, LISTED)


def test_a_listed_name_is_answered_however_it_is_written(fresh_app, listed):
    for name in (*SERVED, *THIS_COMPUTER):
        assert asked_at(name).status_code == 200, name


def test_another_name_is_refused_before_anything_else(fresh_app, listed):
    """Every route and the page alike, the ones that answer without a login
    included, and nothing is tried: a refused login counts for no throttle."""
    for name in OTHER:
        assert asked_at(name).status_code == 421, name
    for method, path in (("GET", "/"), ("GET", "/api/users/setup-status"), ("GET", "/api/protected"),
                         ("POST", "/api/users/reset-account")):
        assert asked_at("attacker.example:8080", method, path).status_code == 421, path
    for _ in range(30):  # far past what the login throttle allows
        assert asked_at("attacker.example:8080", "POST", "/api/login", json=default_login()).status_code == 421
    assert asked_at("ledger.lan:8080", "POST", "/api/login", json=default_login()).status_code == 200


def test_the_refusal_says_which_name_was_asked_and_what_to_set(fresh_app, listed):
    refused = asked_at("Books.Example.org:8080")
    assert refused.status_code == 421 and refused.headers["x-content-type-options"] == "nosniff"
    assert refused.json()["detail"] == (
        'Refused: BitcoinTX isn\'t served at "books.example.org". If that is your address for it, '
        "add it to BTCTX_ALLOWED_HOSTS and restart BitcoinTX.")
    # What a name can't hold is never sent back, nor a name without end
    odd = asked_at('evil"<script>.example').json()["detail"]
    assert odd.startswith("Refused: BitcoinTX isn't served at that name. If that is your address")
    assert len(asked_at("a" * 5000 + ".example").json()["detail"]) < 250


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


@pytest.mark.parametrize("raw", ["ledger lan", "http://", "???, !!", "ledger.lan/tax ledger", "[fd00::zz]",
                                 "-ledger.lan", "ledger..lan", "*", "*.lan"])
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
    monkeypatch.delenv("BTCTX_DESKTOP", raising=False)
    monkeypatch.setenv(SETTING, "ledger.lan, tax ledger, ")
    security_headers.allowed_hosts.cache_clear()
    with caplog.at_level(logging.WARNING, logger="backend.security_headers"):
        assert asked_at("ledger.lan").status_code == 200
        assert asked_at("attacker.example").status_code == 421
    assert ['BTCTX_ALLOWED_HOSTS: "tax ledger" is not a name or an address, left out'] == [
        record.getMessage() for record in caplog.records]


@pytest.mark.parametrize("raw, names", [
    (None, set()), ("", set()), ("ledger.lan", {"ledger.lan"}),
    ("LEDGER.lan.:8080 ,ledger.lan", {"ledger.lan"}),
    ("http://ledger.lan:8080/path?x=1", {"ledger.lan"}),
    ("[::FFFF:192.168.1.20]:80, FD00::1, 10.0.0.5:8080", {"[::ffff:192.168.1.20]", "[fd00::1]", "10.0.0.5"}),
    ("xn--bcher-kva.example, a_b.example, 1.example", {"xn--bcher-kva.example", "a_b.example", "1.example"}),
])
def test_the_names_a_setting_lists(raw, names):
    assert security_headers.allowed_hosts(raw) == names


def test_the_mac_app_keeps_its_own_rule(fresh_app, monkeypatch):
    """The list never widens what the Mac app answers."""
    monkeypatch.setenv("BTCTX_DESKTOP", "1")
    monkeypatch.setenv(SETTING, "ledger.lan")
    assert asked_at("ledger.lan:8765").status_code == 421
    assert "Mac app" in asked_at("ledger.lan:8765").json()["detail"]
    assert asked_at("127.0.0.1:8765").status_code == 200
