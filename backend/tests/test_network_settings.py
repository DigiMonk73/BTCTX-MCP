"""
Settings -> Privacy & network (v1.1.0, owner decision 2026-09-27): a fresh
install asks nothing until the owner chooses a price source (off, public
sites, or their own mempool server, optionally falling back to the public
sites); older installs keep what they did; a proxy (e.g. Tor) carries every
request to a public site, and the own mempool server is reached directly
unless it's an .onion. services/outbound.py is the only place HTTP clients
for outside services are made.
"""

import ast
import re
import asyncio
import tempfile
from datetime import datetime, timezone
from pathlib import Path

import httpx
import pytest
from fastapi import HTTPException
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, text
from sqlalchemy.orm import sessionmaker

import backend.services.price_history as price_history
from backend.services import bitcoin, outbound, price_status
from backend.tests.conftest import MAC_APP_HOST, init_test_db

# The real functions, captured before the session fixture stubs them.
from backend.services.bitcoin import get_block_height as real_block_height
from backend.services.bitcoin import get_current_price as real_current_price
from backend.services.price_history import find_prices as real_find_prices

BACKEND = Path(__file__).resolve().parents[1]
NODE = "http://umbrel.local:3006"
BRIDGE = "http://10.0.3.1:32768"  # a StartOS bridge address to Mempool
PUBLIC = {"price_source": "public", "mempool_url": None, "mempool_fallback": False, "proxy_url": None}


@pytest.fixture(autouse=True)
def defaults_after(auth_client):
    yield
    auth_client.put("/api/settings/network", json=PUBLIC)
    bitcoin._price_cache.update(settings=None)
    bitcoin._height_cache.update(settings=None)


@pytest.fixture
def real_network_code(monkeypatch):
    monkeypatch.setattr("backend.services.bitcoin.get_current_price", real_current_price)
    monkeypatch.setattr("backend.services.bitcoin.get_block_height", real_block_height)
    monkeypatch.setattr(price_history, "find_prices", real_find_prices)
    bitcoin._price_cache.update(settings=None)
    bitcoin._height_cache.update(settings=None)


NODE_UP = {"up": True}


@pytest.fixture
def requests_seen(monkeypatch, real_network_code):
    """Every outside request, answered by a fake mempool server (while up) only."""
    seen = []
    NODE_UP["up"] = True

    def handler(request: httpx.Request) -> httpx.Response:
        url = str(request.url)
        seen.append(url)
        if NODE_UP["up"] and any(url.startswith(n + "/api/v1/prices") for n in (NODE, BRIDGE)):
            return httpx.Response(200, json={"time": 1, "USD": 61234})
        if NODE_UP["up"] and any(url.startswith(n + "/api/blocks/tip/height") for n in (NODE, BRIDGE)):
            return httpx.Response(200, text="912345")
        return httpx.Response(503)

    monkeypatch.setattr(outbound, "_transport", httpx.MockTransport(handler))
    return seen


def usd_and_source(price: dict) -> tuple:
    """A live price's USD and source, after checking its time is now (UTC, "Z")."""
    at = datetime.fromisoformat(price["at"].replace("Z", "+00:00"))
    assert price["at"].endswith("Z") and abs((datetime.now(timezone.utc) - at).total_seconds()) < 60
    assert set(price) == {"USD", "source", "at"}
    return price["USD"], price["source"]


def node_down():
    NODE_UP["up"] = False


def fresh_db(**settings) -> sessionmaker:
    tmp = tempfile.NamedTemporaryFile(suffix=".db", delete=False)
    engine = create_engine(f"sqlite:///{tmp.name}")
    init_test_db(engine)
    with engine.begin() as con:
        for key, value in settings.items():
            con.execute(text("INSERT INTO app_settings (key, value) VALUES (:k, :v)"), {"k": key, "v": value})
    return sessionmaker(bind=engine)


def test_a_fresh_install_asks_nothing_until_the_owner_chooses():
    with fresh_db()() as db:
        assert outbound.load(db).price_source == "unset"
        assert not outbound.current().public_allowed and outbound.current().own_node is None


OLDER_INSTALLS = [
    ({"live_data": "off"}, ("off", False)),
    ({"live_data": "on"}, ("public", False)),
    ({"live_data": "on", "mempool_url": NODE}, ("mempool", True)),
    ({"live_data": "off", "mempool_url": NODE}, ("mempool", False)),
    ({"mempool_url": NODE}, ("mempool", True)),
]


@pytest.mark.parametrize("old, expected", OLDER_INSTALLS)
def test_older_installs_keep_what_they_did(old, expected):
    Session = fresh_db(**old)
    with Session() as db:
        s = outbound.load(db)
        assert (s.price_source, s.mempool_fallback) == expected
    with Session() as db:  # written once, the old key gone
        assert db.execute(text("SELECT value FROM app_settings WHERE key='price_source'")).scalar() == expected[0]
        assert db.execute(text("SELECT count(*) FROM app_settings WHERE key='live_data'")).scalar() == 0


def _add_entry(db):
    db.execute(text(
        "INSERT INTO transactions (type, timestamp, amount, from_account_id, to_account_id, fee_amount, "
        "fee_currency) VALUES ('Deposit', '2024-01-01 00:00:00', 1, 99, 1, 0, 'USD')"))
    db.commit()


def test_an_older_install_that_never_touched_the_settings_keeps_public_prices():
    """Before v1.1.0, public sites were on by default and every downloaded
    day was stored: stored prices show the install used them."""
    Session = fresh_db()
    with Session() as db:
        _add_entry(db)
        db.execute(text("INSERT INTO btc_price_daily (day, usd, source) VALUES ('2024-01-01', 42000, 'bitstamp')"))
        db.commit()
        assert outbound.load(db).price_source == "public"


def test_entries_made_before_choosing_never_turn_public_sites_on():
    """Found on a StartOS VM (2026-09-28): a v1.1.0 install with entries but no
    price choice yet was switched to public sites at its next restart (the
    1.2.0 update), and asked CoinGecko. It stays unset: the owner is asked."""
    Session = fresh_db()
    with Session() as db:
        _add_entry(db)
        assert outbound.load(db).price_source == "unset"
    with Session() as db:  # the next restart
        assert outbound.load(db).price_source == "unset"
        assert not outbound.current().public_allowed
        assert db.execute(text("SELECT count(*) FROM app_settings WHERE key='price_source'")).scalar() == 0


@pytest.mark.parametrize("server, stored_from", [
    ({"BTCTX_PRICE_SOURCE": "off"}, "bitstamp"),  # stored while it was on Public, before Off
    ({"BTCTX_PRICE_SOURCE": "public"}, "bitstamp"),
    ({"BTCTX_PRICE_SOURCE": "mempool", "BTCTX_MEMPOOL_URL": BRIDGE}, "mempool"),
], ids=["off", "public", "mempool"])
def test_switching_to_choose_in_bitcointx_asks_the_owner(monkeypatch, server, stored_from):
    """#134, seen on StartOS: the Price Source & Privacy action set the source,
    so no choice was made in the app, and prices were stored. Switching the
    action to Decide in BitcoinTX instead restarts the app without BTCTX_PRICE_SOURCE,
    and it took those prices for a pre-1.1.0 install's public choice: it saved
    Public and asked public sites. It asks the owner instead."""
    Session = fresh_db()
    for key, value in server.items():
        monkeypatch.setenv(key, value)
    with Session() as db:  # the service runs with the action's choice
        assert outbound.load(db).managed
        db.execute(text("INSERT INTO btc_price_daily (day, usd, source) VALUES ('2024-01-01', 42000, :s)"),
                   {"s": stored_from})
        db.commit()
    for key in server:
        monkeypatch.delenv(key)
    for _ in range(2):  # the restart after the switch, and the next one
        with Session() as db:
            s = outbound.load(db)
            assert s.price_source == "unset" and not s.public_allowed and s.own_node is None
            assert db.execute(text("SELECT value FROM app_settings WHERE key='price_source'")).scalar() == "unset"


def test_the_server_settings_apply_even_if_that_note_cant_be_saved(monkeypatch):
    def fails(*_):
        raise RuntimeError("database is locked")

    monkeypatch.setenv("BTCTX_PRICE_SOURCE", "off")
    monkeypatch.setattr(outbound, "_set", fails)
    with fresh_db()() as db:
        assert outbound.load(db) == outbound.NetworkSettings(price_source="off", managed=True)


@pytest.mark.parametrize("old, expected", OLDER_INSTALLS)
def test_older_installs_keep_what_they_did_after_the_server_set_the_source(monkeypatch, old, expected):
    """A pre-1.1.0 install's own settings are its choice: once the server
    stops setting the source, they decide as before."""
    Session = fresh_db(**old)
    monkeypatch.setenv("BTCTX_PRICE_SOURCE", "off")
    with Session() as db:
        outbound.load(db)
    monkeypatch.delenv("BTCTX_PRICE_SOURCE")
    with Session() as db:
        s = outbound.load(db)
        assert (s.price_source, s.mempool_fallback) == expected


def test_changing_them_is_login_only_and_checked(auth_client, ai_key_headers):
    r = TestClient(auth_client.app).put("/api/settings/network", json={"price_source": "off"},
                                        headers=ai_key_headers)
    assert r.status_code == 403
    for bad in ({"price_source": "public", "proxy_url": "ftp://x:1"},
                {"price_source": "public", "proxy_url": "socks5h://user:pw@127.0.0.1:9050"},
                {"price_source": "mempool", "mempool_url": "umbrel.local"},
                {"price_source": "mempool"},  # no address
                {"price_source": "unset"}, {}):
        assert auth_client.put("/api/settings/network", json=bad).status_code == 422, bad
    r = auth_client.put("/api/settings/network", json={
        "price_source": "mempool", "mempool_url": NODE + "/", "mempool_fallback": True,
        "proxy_url": " socks5h://127.0.0.1:9050 "})
    assert r.status_code == 200
    saved = r.json()
    assert saved.pop("chosen_at").endswith("Z")
    assert saved == {"price_source": "mempool", "mempool_url": NODE, "mempool_fallback": True,
                     "proxy_url": "socks5h://127.0.0.1:9050", "managed": False, "invalid": False,
                     "waiting": False, "tor_from_server": False, "host": "server", "confirmed": True,
                     "chosen_via": "settings", "mempool_certificate": None, "mempool_trustable": False,
                     "history_without_tor": {"answer": None, "at": None, "via": None}}


def test_settings_survive_a_restart(auth_client, test_engine):
    auth_client.put("/api/settings/network", json={"price_source": "off", "proxy_url": "socks5h://127.0.0.1:9050"})
    outbound._current = outbound.NetworkSettings()  # as a fresh process starts
    with sessionmaker(bind=test_engine)() as db:
        outbound.load(db)
    assert outbound.current().price_source == "off"
    assert outbound.current().proxy_url == "socks5h://127.0.0.1:9050"


@pytest.mark.parametrize("source", ["off", "unset"])
def test_off_or_unchosen_asks_nobody(auth_client, requests_seen, source):
    if source == "off":
        auth_client.put("/api/settings/network", json={**PUBLIC, "price_source": "off"})
    else:
        outbound._current = outbound.NetworkSettings()
    for path in ("/api/bitcoin/price", "/api/bitcoin/blockheight"):
        r = auth_client.get(path)
        assert r.status_code == 503 and "Privacy & Network" in r.json()["detail"], path
    r = auth_client.post("/api/transactions", json=dict(
        type="Deposit", timestamp="2023-03-03T12:00:00Z", from_account_id=99, to_account_id=2,
        amount="0.01", source="Income", fee_amount="0", fee_currency="BTC"))
    assert r.status_code == 422 and "2023-03-03" in r.text
    assert requests_seen == []


def test_off_still_uses_stored_prices(auth_client, requests_seen, test_engine):
    with sessionmaker(bind=test_engine)() as db:
        price_history._store(db, {price_history.date(2023, 3, 3): (price_history.Decimal("22400.00"), "test")})
        db.commit()
    auth_client.put("/api/settings/network", json={**PUBLIC, "price_source": "off"})
    r = auth_client.get("/api/bitcoin/price/history", params={"date": "2023-03-03"})
    assert r.status_code == 200 and r.json() == {"USD": 22400.0, "source": "test"}
    assert requests_seen == []


def test_your_own_mempool_server_only(auth_client, requests_seen):
    auth_client.put("/api/settings/network", json={**PUBLIC, "price_source": "mempool", "mempool_url": NODE})
    assert usd_and_source(auth_client.get("/api/bitcoin/price").json()) == (61234.0, "mempool")
    assert auth_client.get("/api/bitcoin/blockheight").json() == {"height": 912345}
    assert requests_seen == [NODE + "/api/v1/prices", NODE + "/api/blocks/tip/height"]
    node_down()
    bitcoin._height_cache.update(settings=None)  # a minute later
    r = auth_client.get("/api/bitcoin/blockheight")
    # 502, an error: the owner chose a source and it failed. 503 means prices
    # are off by choice, which the Dashboard shows as "Prices off".
    assert r.status_code == 502 and "the backup (public price sites) is off" in r.json()["detail"]
    assert all(u.startswith(NODE) for u in requests_seen)  # never a public site


def test_your_mempool_with_fallback_asks_the_public_sites_when_it_is_down(auth_client, requests_seen):
    auth_client.put("/api/settings/network", json={
        **PUBLIC, "price_source": "mempool", "mempool_url": NODE, "mempool_fallback": True})
    node_down()
    assert auth_client.get("/api/bitcoin/blockheight").status_code == 502  # asked, all "down"
    assert any("blockchain.info" in u for u in requests_seen)


def test_the_live_price_is_asked_once_a_minute(auth_client, requests_seen):
    auth_client.put("/api/settings/network", json={**PUBLIC, "price_source": "mempool", "mempool_url": NODE})
    for _ in range(5):
        assert usd_and_source(auth_client.get("/api/bitcoin/price").json()) == (61234.0, "mempool")
    assert requests_seen.count(NODE + "/api/v1/prices") == 1


def test_the_dashboard_and_sidebar_asking_at_once_make_one_request(auth_client, monkeypatch):
    """Both ask for the live price as a page loads; with an empty cache both
    requests went out (seen on StartOS: two per page load)."""
    asked = []

    async def slow_node(request: httpx.Request) -> httpx.Response:
        asked.append(str(request.url))
        await asyncio.sleep(0.05)
        return httpx.Response(200, json={"time": 1, "USD": 61234})

    monkeypatch.setattr(outbound, "_transport", httpx.MockTransport(slow_node))
    auth_client.put("/api/settings/network", json={**PUBLIC, "price_source": "mempool", "mempool_url": NODE})
    bitcoin._price_cache.update(settings=None)

    async def page_load():
        return await asyncio.gather(real_current_price(), real_current_price())

    first, second = asyncio.run(page_load())
    assert first == second and usd_and_source(first) == (61234.0, "mempool")
    assert asked == [NODE + "/api/v1/prices"]


@pytest.mark.parametrize("proxy", [None, "socks5h://127.0.0.1:9050"])
def test_a_proxy_that_is_down_is_named(auth_client, monkeypatch, proxy):
    """Seen on StartOS with Tor stopped: every public request failed to
    connect, and the error said only "No public site answered"."""
    def down(request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("All connection attempts failed")

    monkeypatch.setattr(outbound, "_transport", httpx.MockTransport(down))
    auth_client.put("/api/settings/network", json={**PUBLIC, "proxy_url": proxy})
    bitcoin._price_cache.update(settings=None)
    for call in (real_current_price, real_block_height):
        with pytest.raises(HTTPException) as e:
            asyncio.run(call())
        assert e.value.status_code == 502
        assert ("Tor, is it running?" in e.value.detail) == (proxy is not None), e.value.detail
        # The words the sidebar asks "Is Tor running?" on (frontend/src/utils/dashboard.ts, noPriceReason)
        assert ("could be reached through the proxy" in e.value.detail) == (proxy is not None), e.value.detail


@pytest.mark.parametrize("refusal", [httpx.Response(403, text="Request unsuccessful. Incapsula incident ID"),
                                     httpx.Response(302, headers={"Location": "https://www.bitstamp.net/loading"})])
def test_a_site_refusing_tor_is_not_a_proxy_that_is_down(auth_client, monkeypatch, refusal):
    """#241: through Tor, Kraken unreachable and Bitstamp refusing (a block
    page, or its challenge) is the plain 502, so neither the status line nor
    the sidebar (noPriceReason) asks whether Tor is running: one site was reached."""
    def kraken_down_bitstamp_refuses(request: httpx.Request) -> httpx.Response:
        if request.url.host == "api.kraken.com":
            raise httpx.ConnectError("All connection attempts failed")
        return refusal

    monkeypatch.setattr(outbound, "_transport", httpx.MockTransport(kraken_down_bitstamp_refuses))
    auth_client.put("/api/settings/network", json={**PUBLIC, "proxy_url": "socks5h://127.0.0.1:9050"})
    bitcoin._price_cache.update(settings=None)
    price_status.reset()
    with pytest.raises(HTTPException) as e:
        asyncio.run(real_current_price())
    assert e.value.status_code == 502
    assert "could be reached through the proxy" not in e.value.detail and "Tor" not in e.value.detail
    assert price_status.status()["last_problem"]["what"] == price_status.PUBLIC_NO_ANSWER


def test_the_proxy_carries_public_requests_and_skips_a_local_mempool(auth_client, real_network_code, monkeypatch):
    made = []

    class Recording:
        def __init__(self, **kwargs):
            made.append(kwargs)

        async def __aenter__(self):
            return self

        async def __aexit__(self, *a):
            return False

        def stream(self, method, url, *a, **k):  # outbound.BoundedClient reads each answer as a stream
            made[-1]["url"] = url
            raise httpx.ConnectError("offline in tests")

    monkeypatch.setattr(outbound.httpx, "AsyncClient", Recording)
    proxy = "socks5h://127.0.0.1:9050"
    auth_client.put("/api/settings/network", json={
        "price_source": "mempool", "mempool_url": NODE, "mempool_fallback": True, "proxy_url": proxy})
    for call in (bitcoin.get_current_price(), bitcoin.get_block_height()):
        with pytest.raises(HTTPException):
            asyncio.run(call)
    price_history.reset_state()
    assert asyncio.run(price_history.find_prices(price_history.date(2023, 3, 3), full=True)) == ({}, False)
    to_node = [m for m in made if m.get("url", "").startswith(NODE)]
    public = [m for m in made if not m.get("url", "").startswith(NODE)]
    assert to_node and all(m.get("proxy") is None for m in to_node)
    assert public and all(m.get("proxy") == proxy for m in public)

    made.clear()
    onion = "http://abcdefghijklmnop.onion"
    auth_client.put("/api/settings/network", json={
        "price_source": "mempool", "mempool_url": onion, "mempool_fallback": False, "proxy_url": proxy})
    with pytest.raises(HTTPException):
        asyncio.run(bitcoin.get_block_height())
    assert made and all(m.get("proxy") == proxy for m in made)


# ---------------------------------------------------------------------------
# Set by the server (v1.2.0): the StartOS package passes BTCTX_PRICE_SOURCE and
# co. from its Price Source & Privacy action; they win over Settings, which
# shows them read-only, and the stored settings come back once they're gone.
# ---------------------------------------------------------------------------
@pytest.fixture
def server_env(monkeypatch, test_engine):
    def set_env(**env):
        for key, value in env.items():
            monkeypatch.setenv(key, value)
        with sessionmaker(bind=test_engine)() as db:
            return outbound.load(db)

    yield set_env
    outbound._current = outbound.NetworkSettings()  # before the autouse PUT


def test_the_server_settings_win_and_settings_shows_them_read_only(auth_client, server_env, test_engine):
    auth_client.put("/api/settings/network", json={**PUBLIC, "proxy_url": "socks5h://127.0.0.1:9050"})
    server_env(BTCTX_PRICE_SOURCE="mempool", BTCTX_MEMPOOL_URL=BRIDGE + "/", BTCTX_MEMPOOL_FALLBACK="off")
    assert auth_client.get("/api/settings/network").json() == {
        "price_source": "mempool", "mempool_url": BRIDGE, "mempool_fallback": False, "proxy_url": None,
        "managed": True, "invalid": False, "waiting": False, "tor_from_server": False, "host": "server",
        "confirmed": True,
        "chosen_at": None, "chosen_via": None, "mempool_certificate": None, "mempool_trustable": False,
        "history_without_tor": {"answer": None, "at": None, "via": None}}
    r = auth_client.put("/api/settings/network", json={**PUBLIC, "price_source": "off"})
    assert r.status_code == 409 and "on StartOS: the Price Source & Privacy action" in r.json()["detail"]
    # The stored settings are untouched, and back once the server stops setting them
    server_env(BTCTX_PRICE_SOURCE="")
    assert outbound.current() == outbound.NetworkSettings(
        price_source="public", proxy_url="socks5h://127.0.0.1:9050")


@pytest.mark.parametrize("env", [
    {"BTCTX_PRICE_SOURCE": "coingecko"},
    {"BTCTX_PRICE_SOURCE": "public", "BTCTX_MEMPOOL_FALLBACK": "maybe"},
    {"BTCTX_PRICE_SOURCE": "public", "BTCTX_PROXY_URL": "ftp://x:1"},
    {"BTCTX_PRICE_SOURCE": "mempool", "BTCTX_MEMPOOL_URL": "umbrel.local"},
])
def test_invalid_server_settings_turn_lookups_off(auth_client, server_env, requests_seen, env):
    assert server_env(**env) == outbound.NetworkSettings(price_source="off", managed=True, invalid=True)
    r = auth_client.get("/api/bitcoin/blockheight")
    assert r.status_code == 503 and "price settings aren't valid, so nothing is asked" in r.json()["detail"]
    assert auth_client.get("/api/settings/network").json()["invalid"] is True
    assert requests_seen == []


def test_server_settings_accept_on_and_off_spellings(server_env):
    for word, on in (("on", True), ("TRUE", True), ("1", True), ("off", False), ("false", False), ("", False)):
        assert server_env(BTCTX_PRICE_SOURCE="Public", BTCTX_MEMPOOL_FALLBACK=word).mempool_fallback is on


def test_mempool_on_startos_through_the_bridge_address(auth_client, server_env, requests_seen):
    server_env(BTCTX_PRICE_SOURCE="mempool", BTCTX_MEMPOOL_URL=BRIDGE,
               BTCTX_PROXY_URL="socks5h://10.0.3.1:9050")
    assert auth_client.get("/api/bitcoin/blockheight").json() == {"height": 912345}
    assert requests_seen == [BRIDGE + "/api/blocks/tip/height"]


def test_startos_internal_domain_bridge_addresses_are_accepted(auth_client, server_env, real_network_code, monkeypatch):
    """start-sdk 5.0.0 / StartOS 0.4.3: sdk.host.getBridgeAddress returns
    startos.internal:<port> for Mempool and Tor."""
    mempool = "http://startos.internal:32768"
    tor = "socks5h://startos.internal:9050"
    seen = []

    def fake_bridge(request: httpx.Request) -> httpx.Response:
        seen.append(str(request.url))
        assert request.extensions[outbound.PROXY_TAG] is None
        if str(request.url) == mempool + "/api/blocks/tip/height":
            return httpx.Response(200, text="912345")
        return httpx.Response(503)

    monkeypatch.setattr(outbound, "_transport", httpx.MockTransport(fake_bridge))
    s = server_env(BTCTX_PRICE_SOURCE="mempool", BTCTX_MEMPOOL_URL=mempool, BTCTX_PROXY_URL=tor)
    assert outbound.from_env() == s
    assert s.managed and not s.invalid
    assert (s.price_source, s.mempool_url, s.own_node, s.proxy_url) == ("mempool", mempool, mempool, tor)
    shown = auth_client.get("/api/settings/network").json()
    assert shown["invalid"] is False and shown["mempool_url"] == mempool and shown["proxy_url"] == tor
    assert auth_client.get("/api/bitcoin/blockheight").json() == {"height": 912345}
    assert seen == [mempool + "/api/blocks/tip/height"]


def test_startos_internal_bridge_bypasses_machine_proxy_on_blockheight_route(
    auth_client, server_env, real_network_code, monkeypatch
):
    """#1201: with a machine-wide proxy set in the container, GET /api/bitcoin/blockheight
    talking to Mempool at http://startos.internal:<port> builds a direct client."""
    from backend.tests.test_machine_proxy_474 import CORP, route, set_machine

    mempool = "http://startos.internal:32768"
    tor = "socks5h://startos.internal:9050"
    set_machine(monkeypatch, {"HTTP_PROXY": CORP, "HTTPS_PROXY": CORP, "ALL_PROXY": CORP}, None)
    server_env(BTCTX_PRICE_SOURCE="mempool", BTCTX_MEMPOOL_URL=mempool, BTCTX_PROXY_URL=tor)

    routes_built = []
    real_own_node_client = outbound.own_node_client

    def fake_bridge(request: httpx.Request) -> httpx.Response:
        if str(request.url) == mempool + "/api/blocks/tip/height":
            return httpx.Response(200, text="912345")
        return httpx.Response(503)

    def inspect_then_stub(timeout=None):
        monkeypatch.setattr(outbound, "_transport", None)
        real_client = real_own_node_client(timeout)
        routes_built.append(route(real_client, mempool + "/api/blocks/tip/height"))
        monkeypatch.setattr(outbound, "_transport", httpx.MockTransport(fake_bridge))
        return real_own_node_client(timeout)

    monkeypatch.setattr(outbound, "own_node_client", inspect_then_stub)
    assert auth_client.get("/api/bitcoin/blockheight").json() == {"height": 912345}
    assert routes_built == ["direct"]

    # Confirm through the real settings route that https://startos.internal is not offered for cert pinning.
    server_env(BTCTX_PRICE_SOURCE="mempool", BTCTX_MEMPOOL_URL="https://startos.internal:32768")
    shown = auth_client.get("/api/settings/network").json()
    assert shown["mempool_trustable"] is False


def test_servers_tor_accepts_startos_internal_domain_bridge(auth_client, test_engine, monkeypatch):
    """start-sdk 5.0.0 / StartOS 0.4.3: BTCTX_TOR_PROXY_URL carries startos.internal:<port>."""
    tor = "socks5h://startos.internal:9050"
    monkeypatch.setenv("BTCTX_TOR_PROXY_URL", tor)
    assert outbound.server_tor() == tor
    with sessionmaker(bind=test_engine)() as db:
        s = outbound.load(db)
    assert not s.invalid and not s.managed and s.tor_from_server and s.proxy_url == tor
    shown = auth_client.get("/api/settings/network").json()
    assert shown["invalid"] is False and shown["tor_from_server"] is True and shown["proxy_url"] == tor
    monkeypatch.delenv("BTCTX_TOR_PROXY_URL")
    with sessionmaker(bind=test_engine)() as db:
        outbound.load(db)


ONION = "http://mempoolabcdefghijklmnopqrstuvwxyz234567abcdefghijklmnop.onion"


# An .onion address as typed: with a dot at its end, or full stops the
# address's IDNA makes dots, it names the same host (the review of #443: it
# was taken for another address and asked directly, its name to the resolver)
ONIONS = pytest.mark.parametrize("onion", [
    ONION, ONION + ".", ONION[:-len(".onion")] + "\u3002onion", ONION[:-len(".onion")] + "\uff0eonion",
    ONION + "\u3002"], ids=["onion", "a dot at its end", "an ideographic full stop", "a fullwidth full stop",
                             "a full stop at its end"])


@ONIONS
def test_an_onion_mempool_address_needs_the_proxy(auth_client, onion):
    """Privacy audit 2026-09-29 (1h): saved without a proxy, the .onion name
    went to the system's DNS resolver on every price lookup."""
    r = auth_client.put("/api/settings/network", json={**PUBLIC, "price_source": "mempool", "mempool_url": onion})
    assert r.status_code == 422 and ".onion" in r.json()["detail"]
    r = auth_client.put("/api/settings/network", json={
        **PUBLIC, "price_source": "mempool", "mempool_url": onion, "proxy_url": "socks5h://127.0.0.1:9050"})
    assert r.status_code == 200, r.text
    # Switching to Nobody or public sites keeps the .onion address for later, without Tor (#145)
    r = auth_client.put("/api/settings/network", json={**PUBLIC, "price_source": "off", "mempool_url": onion})
    assert r.status_code == 200 and r.json()["mempool_url"] == onion, r.text
    assert outbound.current().own_node is None


# A host httpx keeps as typed (a backslash, a percent escape) isn't judged
# the way it's resolved: such an .onion went around Tor even with it set (the
# review of #443), so no address may have one
ODD_HOSTS = [ONION + "\\", ONION + "\\x", ONION + "%2e", ONION[:-len(".onion")] + "%2eonion"]


@pytest.mark.parametrize("odd", ODD_HOSTS)
def test_an_address_whose_host_isnt_an_ordinary_name_is_refused(auth_client, server_env, requests_seen, odd):
    TOR = "socks5h://127.0.0.1:9050"
    r = auth_client.put("/api/settings/network", json={
        **PUBLIC, "price_source": "mempool", "mempool_url": odd, "proxy_url": TOR})
    assert r.status_code == 422 and "letters, digits, dots, dashes and underscores" in r.json()["detail"], r.text
    r = auth_client.put("/api/settings/network", json={**PUBLIC, "proxy_url": odd.replace("http://", "socks5h://")})
    assert r.status_code == 422, r.text
    server_env(BTCTX_PRICE_SOURCE="mempool", BTCTX_MEMPOOL_URL=odd, BTCTX_PROXY_URL=TOR)
    assert outbound.current().invalid  # the server's: nothing is asked
    assert auth_client.get("/api/bitcoin/price").status_code == 503
    assert requests_seen == []


@pytest.mark.parametrize("field, value", [
    ("mempool_url", "http://[abc.onion"), ("proxy_url", "socks5h://[127.0.0.1:9050")])
def test_an_address_with_a_bracket_left_open_is_refused_not_a_server_error(auth_client, field, value):
    """The third re-check of #443: urlparse raised, a 500."""
    r = auth_client.put("/api/settings/network", json={**PUBLIC, "price_source": "mempool",
                                                       "mempool_url": "http://umbrel.local:3006", field: value})
    assert r.status_code == 422 and "must look like" in r.json()["detail"], r.text


@pytest.mark.parametrize("ordinary", [
    "http://[::1]:3006", "http://mempool_web_1:8080", "http://b\u00fccher.local", "http://10.0.3.1:32768/mempool"])
def test_ordinary_addresses_are_kept(auth_client, ordinary):
    """IPv6, an underscore (a Docker name), an international name, a path."""
    r = auth_client.put("/api/settings/network", json={**PUBLIC, "price_source": "mempool", "mempool_url": ordinary})
    assert r.status_code == 200 and r.json()["mempool_url"] == ordinary, r.text


@ONIONS
def test_a_server_set_onion_without_a_proxy_is_never_asked(auth_client, server_env, requests_seen, onion):
    server_env(BTCTX_PRICE_SOURCE="mempool", BTCTX_MEMPOOL_URL=onion, BTCTX_PROXY_URL="")
    assert auth_client.get("/api/bitcoin/price").status_code == 502
    assert requests_seen == []


def test_mempool_chosen_on_startos_before_it_is_installed(auth_client, server_env, requests_seen):
    """StartOS passes no address while Mempool is missing: nothing is asked, and the reason says so."""
    server_env(BTCTX_PRICE_SOURCE="mempool", BTCTX_MEMPOOL_URL="")
    assert outbound.current().own_node is None
    r = auth_client.get("/api/bitcoin/blockheight")
    # VM test 2026-09-29 (F6): the Dashboard said "Prices off" for this; and
    # one pair of brackets, not "(… (on StartOS: …))".
    assert r.status_code == 502 and "Install and start Mempool" in r.json()["detail"]
    assert "))" not in r.json()["detail"]
    r = auth_client.post("/api/transactions", json=dict(
        type="Deposit", timestamp="2023-03-03T12:00:00Z", from_account_id=99, to_account_id=2,
        amount="0.01", source="Income", fee_amount="0", fee_currency="BTC"))
    assert r.status_code == 422 and "Install and start Mempool" in r.text
    assert requests_seen == []


# Not the app: the admin command that fetches a test install's IRS draft
# forms (outbound.py's docstring, docs/IRS_FORM_GENERATION.md)
OWN_REQUESTS_ALLOWED = {"services/reports/draft_forms.py"}


# #188: a raw connection (a TLS handshake) is an outside request too
RAW_CONNECTIONS = ("open_connection", "create_connection", "wrap_socket", "wrap_bio", "start_tls",
                   "get_server_certificate", "HTTPConnection", "HTTPSConnection")


def test_no_other_module_makes_its_own_http_client():
    """Every outside request goes through services/outbound.py, so the
    settings above can't be bypassed. Review of #52: urllib.request
    (stdlib) wasn't caught."""
    offenders = []
    for path in BACKEND.rglob("*.py"):
        if "tests" in path.parts or path.name == "outbound.py":
            continue
        where = str(path.relative_to(BACKEND))
        tree = ast.parse(path.read_text(), filename=str(path))
        for node in ast.walk(tree):
            if isinstance(node, ast.Attribute) and node.attr in ("AsyncClient", "Client", "get", "post", "request") \
                    and isinstance(node.value, ast.Name) and node.value.id in ("httpx", "requests", "urllib"):
                offenders.append(f"{where}:{node.lineno} {node.value.id}.{node.attr}")
            if isinstance(node, ast.Attribute) and (node.attr in RAW_CONNECTIONS or (
                    node.attr == "socket" and isinstance(node.value, ast.Name) and node.value.id == "socket")):
                offenders.append(f"{where}:{node.lineno} .{node.attr}")
            if isinstance(node, ast.ImportFrom) and any(a.name in RAW_CONNECTIONS for a in node.names):
                offenders.append(f"{where}:{node.lineno} imports {[a.name for a in node.names]}")
            if isinstance(node, (ast.Import, ast.ImportFrom)):
                names = [a.name for a in node.names] + [getattr(node, "module", None) or ""]
                if any(n.split(".")[0] in ("httpx", "requests", "aiohttp", "urllib3") or n.startswith("urllib.request")
                       or n == "http.client" or (getattr(node, "module", None) == "socket" and n == "socket")
                       or (getattr(node, "module", None) == "urllib" and n == "request") for n in names):
                    offenders.append(f"{where}:{node.lineno} imports {names}")
    assert [o for o in offenders if o.split(":")[0] not in OWN_REQUESTS_ALLOWED] == []
    assert {o.split(":")[0] for o in offenders} == OWN_REQUESTS_ALLOWED  # the exception is still needed


def test_the_startos_package_passes_the_names_the_app_reads():
    """startos/startos/priceSource.ts sets exactly these; a rename on one side would silently drop the choice."""
    package = (BACKEND.parent / "startos" / "startos" / "priceSource.ts").read_text()
    passed = set(re.findall(r"\b(BTCTX_[A-Z_]+)\b", package))
    assert passed == {outbound.ENV_SOURCE, outbound.ENV_FALLBACK, outbound.ENV_MEMPOOL, outbound.ENV_PROXY,
                      outbound.ENV_TOR}
    # ...and says where BitcoinTX runs, for the words (#145)
    utils = (BACKEND.parent / "startos" / "startos" / "utils.ts").read_text()
    assert f"{outbound.ENV_HOST}: 'startos'" in utils and "startos" in outbound.HOSTS
    for source in ("off", "public", "mempool"):
        assert source in outbound.SOURCES and f"'{source}'" in package


def test_the_live_price_asks_kraken_first_then_bitstamp(auth_client, monkeypatch):
    """Privacy audit 2026-09-29 (1k), owner decision: CoinGecko was asked
    first and refuses VPN and Tor users, so each refresh contacted two
    sites; Kraken came first. #161 (owner, 2026-10-12): CoinGecko is never
    asked (its terms ask for a credit and discourage storing its data); the
    fallback is Bitstamp, which the price history already asks."""
    asked = []

    def sites(request: httpx.Request) -> httpx.Response:
        asked.append(request.url.host)
        if request.url.host == "api.kraken.com" and "kraken-down" in asked_mode:
            return httpx.Response(503)
        if request.url.host == "api.kraken.com":
            return httpx.Response(200, json={"error": [], "result": {"XXBTZUSD": {"c": ["61000.5", "1"]}}})
        if str(request.url) == bitcoin.BITSTAMP_TICKER_URL:
            return httpx.Response(200, json={"timestamp": "1", "last": "60999.25", "open": "60000"})
        return httpx.Response(404)

    asked_mode: list = []
    monkeypatch.setattr(outbound, "_transport", httpx.MockTransport(sites))
    auth_client.put("/api/settings/network", json=PUBLIC)
    bitcoin._price_cache.update(settings=None)
    assert usd_and_source(asyncio.run(real_current_price())) == (61000.5, "kraken")
    assert asked == ["api.kraken.com"]

    asked.clear(); asked_mode.append("kraken-down")
    bitcoin._price_cache.update(settings=None)
    assert usd_and_source(asyncio.run(real_current_price())) == (60999.25, "bitstamp")
    assert asked == ["api.kraken.com", "www.bitstamp.net"]


@pytest.mark.parametrize("kraken, bitstamp", [("0", "0"), ("-1", "Infinity"), ("NaN", "nan")])
def test_a_live_price_that_isnt_positive_and_finite_is_no_price(auth_client, monkeypatch, kraken, bitstamp):
    """Review of #166: a price of 0, below 0, NaN or infinite is never
    shown (infinity would break the JSON answer); the plain 502."""
    def sites(request: httpx.Request) -> httpx.Response:
        if request.url.host == "api.kraken.com":
            return httpx.Response(200, json={"error": [], "result": {"XXBTZUSD": {"c": [kraken, "1"]}}})
        return httpx.Response(200, json={"last": bitstamp})

    monkeypatch.setattr(outbound, "_transport", httpx.MockTransport(sites))
    auth_client.put("/api/settings/network", json=PUBLIC)
    bitcoin._price_cache.update(settings=None)
    with pytest.raises(HTTPException) as exc:
        asyncio.run(real_current_price())
    assert exc.value.status_code == 502


def test_a_mempool_server_without_a_price_yet_leaves_it_to_the_fallback(auth_client, monkeypatch):
    """Re-check of #166: a mempool server answers USD -1 until its first good
    fetch (its price updater's empty prices). That's no price: the public
    fallback answers, never a negative price."""
    asked = []

    def sites(request: httpx.Request) -> httpx.Response:
        asked.append(request.url.host)
        if request.url.host == "umbrel.local":
            return httpx.Response(200, json={"time": 1, "USD": -1})
        return httpx.Response(200, json={"error": [], "result": {"XXBTZUSD": {"c": ["61000.5", "1"]}}})

    monkeypatch.setattr(outbound, "_transport", httpx.MockTransport(sites))
    auth_client.put("/api/settings/network", json={
        **PUBLIC, "price_source": "mempool", "mempool_url": NODE, "mempool_fallback": True})
    bitcoin._price_cache.update(settings=None)
    assert usd_and_source(asyncio.run(real_current_price())) == (61000.5, "kraken")
    assert asked == ["umbrel.local", "api.kraken.com"]


def test_the_block_height_is_asked_at_most_once_a_minute(auth_client, requests_seen):
    """Privacy audit 2026-09-29 (1d): every Dashboard visit asked for it."""
    auth_client.put("/api/settings/network", json={**PUBLIC, "price_source": "mempool", "mempool_url": NODE})
    bitcoin._height_cache.update(settings=None)
    assert asyncio.run(real_block_height()) == {"height": 912345}
    assert asyncio.run(real_block_height()) == {"height": 912345}
    assert requests_seen == [NODE + "/api/blocks/tip/height"]


# ---------------------------------------------------------------------------
# Where BitcoinTX runs (#145): the words say where a server-set choice is
# changed, and Nobody is called Nobody.
# ---------------------------------------------------------------------------
@pytest.mark.parametrize("env, host", [
    ({}, "server"),
    ({"BTCTX_DESKTOP": "1"}, "mac"),
    ({"BTCTX_HOST": "startos"}, "startos"),
    ({"BTCTX_HOST": " StartOS "}, "startos"),
    ({"BTCTX_HOST": "somewhere", "BTCTX_DESKTOP": "1"}, "mac"),  # an unknown name is ignored
])
def test_where_bitcointx_runs(auth_client, monkeypatch, env, host):
    monkeypatch.delenv("BTCTX_HOST", raising=False)
    monkeypatch.delenv("BTCTX_DESKTOP", raising=False)
    for key, value in env.items():
        monkeypatch.setenv(key, value)
    assert outbound.host() == host
    assert auth_client.get("/api/settings/network", headers=MAC_APP_HOST).json()["host"] == host


@pytest.mark.parametrize("host, where", [
    ("startos", "StartOS's Price Source & Privacy action"),
    # Docker, or StartOS before its package says so: words that fit both
    ("server", "the server's price settings (on StartOS: the Price Source & Privacy action)"),
])
def test_a_server_set_choice_says_where_it_is_changed(auth_client, server_env, requests_seen, monkeypatch,
                                                       host, where):
    monkeypatch.setenv("BTCTX_HOST", host)
    server_env(BTCTX_PRICE_SOURCE="off")
    r = auth_client.put("/api/settings/network", json=PUBLIC)
    assert r.status_code == 409 and r.json()["detail"] == f"The price choice is set in {where}, so it can't be changed here."
    r = auth_client.get("/api/bitcoin/price")
    assert r.status_code == 503 and r.json()["detail"] == (
        f"You chose Nobody for prices, so none is asked. To change that: {where}.")
    r = auth_client.get("/api/bitcoin/price/history", params={"date": "2023-03-03"})
    assert r.status_code == 422 and "))" not in r.json()["detail"]  # no brackets inside brackets (#143)
    server_env(BTCTX_PRICE_SOURCE="mempool", BTCTX_MEMPOOL_URL="")
    r = auth_client.get("/api/bitcoin/price")
    assert r.status_code == 502 and r.json()["detail"] == (
        "Mempool isn't available, and the backup (public price sites) is off. Install and start Mempool, "
        f"or change the choice in {where}.")
    assert requests_seen == []


@pytest.mark.parametrize("host, fix", [
    ("startos", "Fix them in StartOS's Price Source & Privacy action; the log says which."),
    ("server", "Fix them in the server's price settings (on StartOS: the Price Source & Privacy action); "
               "the log says which."),
])
def test_invalid_server_settings_say_where_to_fix_them(auth_client, server_env, requests_seen, monkeypatch,
                                                         host, fix):
    """Review of #179: an invalid BTCTX_MEMPOOL_URL was blamed on BTCTX_PRICE_SOURCE."""
    monkeypatch.setenv("BTCTX_HOST", host)
    server_env(BTCTX_PRICE_SOURCE="mempool", BTCTX_MEMPOOL_URL="umbrel.local")
    assert auth_client.get("/api/bitcoin/price").json()["detail"] == (
        f"This server's price settings aren't valid, so nothing is asked. {fix}")
    assert requests_seen == []


def test_your_mempool_not_answering_without_the_backup_says_so(auth_client, requests_seen):
    auth_client.put("/api/settings/network", json={
        **PUBLIC, "price_source": "mempool", "mempool_url": NODE, "mempool_fallback": False})
    node_down()
    r = auth_client.get("/api/bitcoin/price")
    assert r.status_code == 502 and r.json()["detail"] == (
        "Your Mempool didn't answer, and the backup (public price sites) is off. "
        "Change that in Settings → Privacy & Network.")


def test_the_messages_name_nobody_and_not_chosen(auth_client, requests_seen):
    """The redesign's words (#145): "Nobody" is the choice once called Off,
    and no message nests brackets (VM note, #143)."""
    outbound._current = outbound.NetworkSettings()
    r = auth_client.get("/api/bitcoin/price")
    assert r.json()["detail"] == (
        "Prices: not chosen yet. Choose where BitcoinTX gets them in Settings → Privacy & Network.")
    auth_client.put("/api/settings/network", json={**PUBLIC, "price_source": "off"})
    r = auth_client.get("/api/bitcoin/price/history", params={"date": "2023-03-03"})
    assert r.status_code == 422 and r.json()["detail"] == (
        "No BTC price is stored for 2023-03-03. You chose Nobody for prices, so none is asked. "
        "To change that: Settings → Privacy & Network. Enter the USD value yourself.")
    assert "))" not in r.json()["detail"] and requests_seen == []


# ---------------------------------------------------------------------------
# Tor on the server with a choice made in the app (#145, the amendment's C):
# StartOS's "Use Tor" with Decide in BitcoinTX instead passes BTCTX_TOR_PROXY_URL
# ---------------------------------------------------------------------------
STARTOS_TOR = "socks5h://10.0.3.1:9050"


def test_the_servers_tor_carries_an_in_app_choice_and_is_locked_on(auth_client, test_engine, monkeypatch):
    auth_client.put("/api/settings/network", json={**PUBLIC, "proxy_url": "socks5h://127.0.0.1:9150"})
    monkeypatch.setenv("BTCTX_TOR_PROXY_URL", STARTOS_TOR)
    with sessionmaker(bind=test_engine)() as db:
        s = outbound.load(db)
    assert (s.proxy_url, s.tor_from_server, s.managed) == (STARTOS_TOR, True, False)
    shown = auth_client.get("/api/settings/network").json()
    assert (shown["proxy_url"], shown["tor_from_server"]) == (STARTOS_TOR, True)
    # The rest stays the owner's: a change of choice keeps the server's Tor, and the
    # owner's own proxy setting underneath stays as it was
    r = auth_client.put("/api/settings/network", json={**PUBLIC, "price_source": "mempool", "mempool_url": ONION})
    assert r.status_code == 200, r.text  # an .onion needs Tor: the server's is there
    assert r.json()["proxy_url"] == STARTOS_TOR and outbound.current().own_node == ONION
    monkeypatch.delenv("BTCTX_TOR_PROXY_URL")
    with sessionmaker(bind=test_engine)() as db:
        assert outbound.load(db).proxy_url == "socks5h://127.0.0.1:9150"


def test_a_bad_server_tor_asks_nobody_and_a_server_set_choice_ignores_it(auth_client, server_env, test_engine,
                                                                          monkeypatch, requests_seen):
    """Review of #186: an invalid BTCTX_TOR_PROXY_URL never lets requests go
    around Tor (the owner asked StartOS for it): nothing is asked."""
    auth_client.put("/api/settings/network", json=PUBLIC)
    monkeypatch.setenv("BTCTX_TOR_PROXY_URL", "ftp://nope:1")
    with sessionmaker(bind=test_engine)() as db:
        s = outbound.load(db)
    assert s.invalid and not s.public_allowed and not s.tor_from_server
    r = auth_client.get("/api/bitcoin/blockheight")
    assert r.status_code == 503 and "aren't valid, so nothing is asked" in r.json()["detail"]
    # ...with a Mempool and its backup too: the reason is the server's settings, never
    # "your Mempool didn't answer" (re-check of #186)
    auth_client.put("/api/settings/network", json={**PUBLIC, "price_source": "mempool", "mempool_url": NODE,
                                                   "mempool_fallback": True})
    for path in ("/api/bitcoin/blockheight", "/api/bitcoin/price/history?date=2026-01-05"):
        r = auth_client.get(path)
        assert "aren't valid, so nothing is asked" in r.json()["detail"] and "Mempool" not in r.json()["detail"], path
    assert requests_seen == []
    monkeypatch.setenv("BTCTX_TOR_PROXY_URL", STARTOS_TOR)
    s = server_env(BTCTX_PRICE_SOURCE="public", BTCTX_PROXY_URL="")
    assert s.managed and s.proxy_url is None and not s.tor_from_server  # the action's own Tor setting decides
