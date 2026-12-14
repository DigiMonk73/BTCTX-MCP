"""
Response headers that keep the browser from leaking or loading anything:
- Content-Security-Policy: the page loads scripts, styles, fonts, images and
  data only from BitcoinTX itself (prices and block height come through the
  backend), and can't be framed. Not in the Mac app, whose native bridge
  (pywebview) injects scripts; its page contains no outside URLs anyway
  (backend/tests/test_privacy.py).
- Referrer-Policy: no-referrer, X-Content-Type-Options: nosniff,
  X-Frame-Options: DENY.
- Cache-Control: no-store on every API answer (/api/), replacing any a
  route set: the backups, the CSV export, the reports and the ledger's own
  JSON stay out of the browser's disk cache (#204). The page's files keep
  their own (main.PAGE_NOT_CACHED).
- Every cookie the app sets (the session's, and the login throttle's device
  cookie: services/login_throttle.py) gets Secure when the request came over
  HTTPS (StartOS serves the app through its HTTPS proxy, which sets
  X-Forwarded-Proto), so the browser never sends it over plain HTTP.
  Plain-HTTP installs (the Mac app on 127.0.0.1, Docker on a LAN) keep
  working.

CrossSiteGuardMiddleware refuses a change (POST, PUT, PATCH, DELETE...) that
a browser sent from a page other than BitcoinTX's own. The cookie's
SameSite=Lax stops other sites, but not another app on the same host (a
different port on the StartOS server or LAN box counts as the same site),
whose page could otherwise post a restore or an import with the owner's
cookie. The browser's Sec-Fetch-Site decides when it is sent (same-origin,
or none for a request the user made); otherwise the Origin header must name
this server (Host or X-Forwarded-Host, and https when the request came over
HTTPS). Requests with neither header are not from a web page (the AI
connector, the CLI, curl, tests) and carry no browser cookie to abuse.

PageVersionMiddleware refuses a logged-in change that a browser sent (it
carries Sec-Fetch-Site or Origin) from a page older than this server: 409,
"BitcoinTX was updated: reload the page." The page says its version on every
request (X-BitcoinTX-Page, frontend/src/api.ts); a 1.x page left open over
the upgrade to 2.0 sends none, and would save a Buy or Sell into the first
exchange (2.0 spec 5.13). Any page of the server's major version is taken.
Requests with neither browser header (the AI connector, the CLI, scripts,
the tests' clients) and those without the session cookie (the routes before
login) aren't checked. A page CORS_ALLOW_ORIGINS allows must send it too.

LocalAddressOnlyMiddleware: the Mac app answers only requests addressed to
127.0.0.1, localhost or [::1] (421 otherwise), the names its window and the
AI connector use.

AllowedHostsMiddleware: a server (Docker, a run from source) answers only
the names its operator listed in BTCTX_ALLOWED_HOSTS, and those three (421
otherwise). Unset, it answers every name: it is reached at names of the
owner's choosing. StartOS's package sets it automatically from the service's
enabled Web UI addresses.
"""

from __future__ import annotations

import ipaddress
import logging
import os
import re
from collections.abc import Iterable
from functools import lru_cache
from urllib.parse import urlsplit

from starlette.responses import JSONResponse
from starlette.types import ASGIApp, Message, Receive, Scope, Send

from backend.services.desktop import is_desktop
from backend.version import app_version

logger = logging.getLogger(__name__)

CSP = "; ".join([
    "default-src 'self'",
    "script-src 'self'",
    "style-src 'self' 'unsafe-inline'",  # React style attributes
    "img-src 'self' data:",
    "font-src 'self' data:",
    "connect-src 'self'",
    "object-src 'none'",
    "base-uri 'self'",
    "form-action 'self'",
    "frame-ancestors 'none'",
])
NO_STORE_PREFIX = "/api/"


def _is_https(scope: Scope) -> bool:
    if scope.get("scheme") == "https":
        return True
    for name, value in scope.get("headers", []):
        if name == b"x-forwarded-proto":
            return value.split(b",")[0].strip().lower() == b"https"
    return False


class SecurityHeadersMiddleware:
    def __init__(self, app: ASGIApp):
        self.app = app

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return
        https = _is_https(scope)
        csp = not is_desktop()
        no_store = scope["path"].startswith(NO_STORE_PREFIX)

        async def send_with_headers(message: Message) -> None:
            if message["type"] == "http.response.start":
                headers = []
                for name, value in message.get("headers", []):
                    if https and name == b"set-cookie" and b"; secure" not in value.lower():
                        value += b"; Secure"
                    if no_store and name.lower() == b"cache-control":
                        continue  # replaced below
                    headers.append((name, value))
                present = {name.lower() for name, _ in headers}
                extra = [
                    (b"referrer-policy", b"no-referrer"),
                    (b"x-content-type-options", b"nosniff"),
                    (b"x-frame-options", b"DENY"),
                ]
                if csp:
                    extra.append((b"content-security-policy", CSP.encode()))
                if no_store:
                    extra.append((b"cache-control", b"no-store"))
                headers += [(n, v) for n, v in extra if n not in present]
                message["headers"] = headers
            await send(message)

        await self.app(scope, receive, send_with_headers)


SAFE_METHODS = {"GET", "HEAD", "OPTIONS"}
SAME_ORIGIN_SITES = {"same-origin", "none"}
CROSS_SITE_REFUSED = "Refused: this request came from another site's page."
DEFAULT_PORTS = {"http": "80", "https": "443"}


def _header(scope: Scope, name: bytes) -> str | None:
    for key, value in scope.get("headers", []):
        if key == name:
            return value.decode("latin-1").strip()
    return None


def _host_port(host: str, scheme: str) -> str:
    """host[:port] in lower case, without the scheme's default port."""
    host = host.strip().lower()
    default = DEFAULT_PORTS.get(scheme)
    if default and host.endswith(":" + default):
        host = host[: -len(default) - 1]
    return host


def _origin_is_this_server(origin: str, scope: Scope) -> bool:
    parts = urlsplit(origin)
    if parts.scheme not in DEFAULT_PORTS or not parts.netloc:
        return False  # "null" (sandboxed page, file://...) or garbage
    if _is_https(scope) and parts.scheme != "https":
        return False
    # A plain-HTTP request may still come from an https page (a TLS proxy
    # that doesn't say so), so then only host:port is compared.
    names = [_header(scope, b"host"), (_header(scope, b"x-forwarded-host") or "").split(",")[0]]
    wanted = _host_port(parts.netloc, parts.scheme)
    return any(name and _host_port(name, parts.scheme) == wanted for name in names)


class CrossSiteGuardMiddleware:
    def __init__(self, app: ASGIApp, trusted_origins: Iterable[str] = ()):
        self.app = app
        # CORS_ALLOW_ORIGINS: pages the operator allowed to use the API
        self.trusted = {o.rstrip("/").lower() for o in trusted_origins}

    def _refuse(self, scope: Scope) -> bool:
        site = _header(scope, b"sec-fetch-site")
        origin = _header(scope, b"origin")
        if origin is not None and origin.rstrip("/").lower() in self.trusted:
            return False
        if site is not None:
            return site.lower() not in SAME_ORIGIN_SITES
        return origin is not None and not _origin_is_this_server(origin, scope)

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] == "http" and scope["method"] not in SAFE_METHODS and self._refuse(scope):
            response = JSONResponse({"detail": CROSS_SITE_REFUSED}, status_code=403)
            await response(scope, receive, send)
            return
        await self.app(scope, receive, send)


PAGE_HEADER = b"x-bitcointx-page"
PAGE_OUTDATED = "BitcoinTX was updated: reload the page."
UNKNOWN_VERSION = "unknown"  # backend/version.py's, without its VERSION file


def _major(version: str) -> str:
    return version.strip().split(".")[0]


def _has_cookie(scope: Scope, name: str) -> bool:
    """Whether any Cookie header (HTTP/2 may send several) holds `name`."""
    cookies = (value.decode("latin-1") for key, value in scope.get("headers", []) if key == b"cookie")
    return any(part.strip().startswith(name + "=") for header in cookies for part in header.split(";"))


class PageVersionMiddleware:
    def __init__(self, app: ASGIApp, session_cookie: str, version: str | None = None):
        self.app = app
        self.session_cookie = session_cookie
        # The server's own; the tests give another
        self.version = version or app_version()

    def _refuse(self, scope: Scope) -> bool:
        from_a_page = _header(scope, b"sec-fetch-site") is not None or _header(scope, b"origin") is not None
        if not from_a_page or not _has_cookie(scope, self.session_cookie):
            return False
        page = _header(scope, PAGE_HEADER)
        if page is None:
            return True
        # An install that can't read its version takes any page that says one
        return self.version != UNKNOWN_VERSION and _major(page) != _major(self.version)

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if (scope["type"] == "http" and scope["method"] not in SAFE_METHODS
                and scope["path"].startswith(NO_STORE_PREFIX) and self._refuse(scope)):
            response = JSONResponse({"detail": PAGE_OUTDATED}, status_code=409)
            await response(scope, receive, send)
            return
        await self.app(scope, receive, send)


LOCAL_NAMES = {"127.0.0.1", "localhost", "[::1]"}
NOT_LOCAL_REFUSED = "Refused: the Mac app answers only at 127.0.0.1 or localhost."


def _host_name(host: str) -> str:
    """A Host header's name in lower case, without a numeric port ("[::1]:8765"
    is "[::1]"); anything else after the name is kept, so it matches nothing."""
    host = host.strip().lower()
    name, colon, port = host.rpartition(":")
    return name if colon and port.isdigit() else host


class LocalAddressOnlyMiddleware:
    def __init__(self, app: ASGIApp):
        self.app = app

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] == "http" and is_desktop() and _host_name(_header(scope, b"host") or "") not in LOCAL_NAMES:
            response = JSONResponse({"detail": NOT_LOCAL_REFUSED}, status_code=421)
            await response(scope, receive, send)
            return
        await self.app(scope, receive, send)


HOST_SETTING = "BTCTX_HOST"
ALLOWED_HOSTS_SETTING = "BTCTX_ALLOWED_HOSTS"
NOT_SERVED_HERE = ("Refused: BitcoinTX isn't served at {name}. If that is your address for it, "
                   "add it to BTCTX_ALLOWED_HOSTS and restart BitcoinTX.")
NOT_SERVED_HERE_STARTOS = ("Refused: BitcoinTX isn't served at {name}. Open BitcoinTX from "
                           "Interfaces > Web UI in StartOS, or enable or add that address on "
                           "BitcoinTX's Web UI interface in StartOS.")
LONGEST_NAME_SAID = 100
LONGEST_PART_LOGGED = 60
# A Host header: a name or an address, a last dot or none (the same host in
# DNS), a port or none. ASCII only: a browser sends another alphabet's name
# in its xn-- form. In brackets only an IPv6 address's own characters, so no
# zone id ("%eth0", or any text after the %).
HOST = re.compile(r"(?P<name>\[[0-9a-f:.]+\]|[a-z0-9_.-]*?)\.?(:[0-9]+)?")
# A DNS name or an IPv4 address: letters, digits, "-" and "_" in parts joined by single dots
DNS_NAME = re.compile(r"[a-z0-9_]([a-z0-9_-]*[a-z0-9_])?(\.[a-z0-9_]([a-z0-9_-]*[a-z0-9_])?)*")


def _is_startos() -> bool:
    """StartOS's package sets BTCTX_HOST=startos (words and log detail only)."""
    return os.environ.get(HOST_SETTING, "").strip().lower() == "startos"


def _served_name(host: str) -> str | None:
    """A Host header's name as the list holds names: lower case, without its
    port or last dot, an IPv6 address in brackets in its shortest writing.
    None when it is no name or address."""
    found = HOST.fullmatch(host.strip(" \t").lower())
    name = found.group("name") if found else ""
    if name.startswith("["):
        try:
            return f"[{ipaddress.IPv6Address(name[1:-1])}]"
        except ValueError:
            return None
    return name if DNS_NAME.fullmatch(name) else None


def _listed_name(part: str) -> str | None:
    """One part of the setting as a name: a name, an address or a whole URL,
    with or without a port; an IPv6 address with or without its brackets.
    None, never an error, for anything else."""
    part = part.strip("\"'").lower()
    if "://" in part:
        try:
            part = urlsplit(part).netloc
        except ValueError:  # brackets around what is no IPv6 address
            return None
    if part.count(":") > 1 and not part.startswith("["):
        part = f"[{part}]"
    return _served_name(part)


def _part_to_log(part: str) -> str:
    """A part of the setting that is no name, for the log: never a URL's
    sign-in, and no longer than a line."""
    if "@" in part:
        return 'a part with "@" in it'
    return f'"{part[:LONGEST_PART_LOGGED]}"' + ("…" if len(part) > LONGEST_PART_LOGGED else "")


@lru_cache(maxsize=8)
def allowed_hosts(raw: str | None) -> frozenset[str]:
    """The names BTCTX_ALLOWED_HOSTS lists, between commas only: read with
    spaces as separators too, the rest of a mistyped part ("ledger.lan #
    this computer") would be listed as names nobody wrote. Empty when it is
    unset or nothing in it is a name: every name is then answered. A setting
    that names nothing can't be told from a typo, and refusing every name
    for one would shut the operator out of their own ledger, so the check
    stays off and the log says so, once for each setting (the cache)."""
    parts = [part.strip() for part in (raw or "").split(",") if part.strip()]
    names = set()
    for part in parts:
        name = _listed_name(part)
        if name is not None:
            names.add(name)
        elif part.isascii():
            logger.warning("%s: %s is not a name or an address, left out", ALLOWED_HOSTS_SETTING, _part_to_log(part))
        else:
            logger.warning("%s: %s is left out: write a name with other than ASCII letters as the "
                           "address bar's xn-- form", ALLOWED_HOSTS_SETTING, _part_to_log(part))
    if parts and not names:
        logger.warning("%s names no address: the address check is off", ALLOWED_HOSTS_SETTING)
    return frozenset(names)


def say_allowed_hosts() -> None:
    """At a server's start, one line on what the setting does: read at the
    first request only, a check that fell off would go unseen while the
    operator's own browser works."""
    raw = os.environ.get(ALLOWED_HOSTS_SETTING)
    if is_desktop() or not (raw or "").strip():
        return
    names = allowed_hosts(raw)
    if not names:
        return
    if _is_startos():
        # Count only on StartOS so enabled server addresses stay out of the start-up log line.
        count = len(names - LOCAL_NAMES)
        noun = "address" if count == 1 else "addresses"
        logger.info("%s: BitcoinTX answers only at %d enabled StartOS %s (plus 127.0.0.1, localhost and [::1])",
                    ALLOWED_HOSTS_SETTING, count, noun)
        return
    logger.info("%s: BitcoinTX answers only at %s, 127.0.0.1, localhost and [::1]",
                ALLOWED_HOSTS_SETTING, ", ".join(sorted(names)))


def _name_to_say(host: str) -> str:
    """The name asked, in quotes, to send back: only when it is a name or
    an address, and no longer than one is."""
    name = _served_name(host)
    return f'"{name[:LONGEST_NAME_SAID]}"' if name else "that name"


class AllowedHostsMiddleware:
    def __init__(self, app: ASGIApp):
        self.app = app

    def _refuse(self, scope: Scope) -> bool:
        if is_desktop():  # the Mac app keeps its own, fixed rule (LocalAddressOnlyMiddleware)
            return False
        allowed = allowed_hosts(os.environ.get(ALLOWED_HOSTS_SETTING))
        name = _served_name(_raw_host(scope))
        return bool(allowed) and name not in allowed and name not in LOCAL_NAMES

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] == "http" and self._refuse(scope):
            template = NOT_SERVED_HERE_STARTOS if _is_startos() else NOT_SERVED_HERE
            detail = template.format(name=_name_to_say(_raw_host(scope)))
            response = JSONResponse({"detail": detail}, status_code=421)
            await response(scope, receive, send)
            return
        await self.app(scope, receive, send)


def _raw_host(scope: Scope) -> str:
    """The Host header as sent: _header's strip() also takes off spaces of
    other alphabets, which are no part of a header's own padding."""
    for key, value in scope.get("headers", []):
        if key == b"host":
            return value.decode("latin-1")
    return ""
