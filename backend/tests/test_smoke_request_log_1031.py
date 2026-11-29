"""
The click-through tests' server says when each request starts and ends
(scripts/smoke_test.py, RequestLog), so a failed test's server.log shows
where a request was (#1031: an import that never answered left no line).
CI attaches that log to a public run: the method and the path only, never
a query, a cookie, a header or a body.
"""

import importlib.util
import re
from pathlib import Path

from starlette.applications import Starlette
from starlette.responses import PlainTextResponse
from starlette.routing import Route
from starlette.testclient import TestClient

SCRIPT = Path(__file__).resolve().parents[2] / "scripts" / "smoke_test.py"
START = r"\d\d:\d\d:\d\d\.\d{3} → "
END = r"\d\d:\d\d:\d\d\.\d{3} ← "


def _smoke_test():
    spec = importlib.util.spec_from_file_location("smoke_test", SCRIPT)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


smoke_test = _smoke_test()


def answered(request):
    return PlainTextResponse("an answer's own words", status_code=201)


def failed(request):
    raise RuntimeError("an error's own words")


def logged(capsys, method: str, url: str, **sent) -> list[str]:
    app = Starlette(routes=[Route("/api/import/execute", answered, methods=["POST"]),
                            Route("/api/broken", failed), Route("/api/a b", answered)])
    client = TestClient(smoke_test.RequestLog(app), raise_server_exceptions=False)
    client.request(method, url, **sent)
    return capsys.readouterr().out.splitlines()


def test_a_request_is_said_when_it_starts_and_when_it_ends(capsys):
    start, end = logged(capsys, "POST", "/api/import/execute")
    assert re.fullmatch(START + r"POST /api/import/execute", start)
    assert re.fullmatch(END + r"POST /api/import/execute 201 \d+ ms", end)


def test_only_the_method_and_the_path_are_said(capsys):
    lines = logged(capsys, "POST", "/api/import/execute?confirm=a-query", content=b"a-body",
                   headers={"Cookie": "session=a-cookie", "Authorization": "Bearer a-key"})
    said = "\n".join(lines)
    assert len(lines) == 2
    for kept_out in ("a-query", "a-body", "a-cookie", "a-key", "an answer's own words", "?"):
        assert kept_out not in said


def test_a_path_is_quoted_so_it_stays_on_one_line(capsys):
    start, end = logged(capsys, "GET", "/api/a%20b")
    assert start.endswith("→ GET /api/a%20b") and " 201 " in end


def test_a_request_that_fails_is_said_without_the_errors_words(capsys):
    """The app's own middleware answers an error; a server without it still gets the end line."""
    start, end = logged(capsys, "GET", "/api/broken")
    assert start.endswith("→ GET /api/broken")
    assert re.fullmatch(END + r"GET /api/broken (500|no answer) \d+ ms", end)
    assert "own words" not in end


def test_what_isnt_a_request_passes_through():
    """The server's start and stop (lifespan) reach the app untouched."""
    seen = []

    async def app(scope, receive, send):
        seen.append(scope["type"])

    import asyncio
    asyncio.run(smoke_test.RequestLog(app)({"type": "lifespan"}, None, None))
    assert seen == ["lifespan"]
