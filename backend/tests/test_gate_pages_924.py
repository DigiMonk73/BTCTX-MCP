"""
The release gate's sign-in and password page checks by script (#935, for
#924): scripts/gate/pages.py runs AUTH-1 to AUTH-3, BAK-2, BAK-3, SEC-8 and
END-2 against the candidate's own image on 127.0.0.1, with test logins, so
they no longer wait for a person. It types those logins only into a page on
127.0.0.1 or localhost; every step it reports is one of docs/AGENT-TESTS.md's;
and the guide gives those steps to the script, not to a person.
"""

import importlib.util
import re
import shutil
import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
GATE = ROOT / "scripts" / "gate"
GUIDE = ROOT / "docs" / "AGENT-TESTS.md"
PAGE_STEPS = ("AUTH-1", "AUTH-2", "AUTH-3", "BAK-2", "BAK-3", "SEC-8", "END-2")


def _pages():
    spec = importlib.util.spec_from_file_location("pages", GATE / "pages.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


# Hosts this local-only script must refuse: a .local VM address, another
# machine, and names or URLs that only look local (VM test logins follow
# docs/AGENT-TESTS.md, #924)
ELSEWHERE = [
    "https://adjective-noun.local",
    "http://192.168.1.20:8080",
    "http://127.0.0.1.example.com",
    "http://localhost.example.com",
    "http://127.0.0.1@example.com",
    "http://example.com/127.0.0.1",
    "http://[::1]:9553",
    "file:///tmp/index.html",
    "ftp://127.0.0.1:9553",
    "http://0.0.0.0:9553",
    "http://user:pw@127.0.0.1:9553",
    "http://127.0.0.1:99999",
    "http://127.0.0.1:abc",
    "http://[127.0.0.1]:9553",
    "http://[127.0.0.1:9553",
]
HERE = ["http://127.0.0.1:9553", "http://localhost:9553", "https://127.0.0.1:9553/"]


@pytest.mark.parametrize("url", ELSEWHERE)
def test_a_host_other_than_this_computer_is_refused(url):
    with pytest.raises(SystemExit) as exc:
        _pages().local_url(url)
    message = str(exc.value)
    assert f"refused: {url}" in message
    assert "this script runs only against a page on this computer" in message
    assert "127.0.0.1" in message
    assert "; for the test VM see docs/AGENT-TESTS.md" in message


@pytest.mark.parametrize("url", HERE)
def test_this_computer_is_taken(url):
    assert _pages().local_url(url) == url.rstrip("/")


@pytest.mark.skipif(shutil.which("node") is None, reason="needs node")
@pytest.mark.parametrize("url", ELSEWHERE)
def test_the_browser_script_refuses_another_host_itself(url, tmp_path):
    # The script that types the logins takes its URL from whoever runs it:
    # it checks on its own, before it loads Playwright or writes anything
    out = tmp_path / "out"
    run = subprocess.run(["node", str(GATE / "pages.mjs"), url, str(out)],
                         capture_output=True, text=True, timeout=60)
    assert run.returncode == 2
    assert f"refused: {url}" in run.stderr
    assert "this script runs only against a page on this computer" in run.stderr
    assert "127.0.0.1" in run.stderr
    assert "; for the test VM see docs/AGENT-TESTS.md" in run.stderr
    assert not out.exists()


def test_gate_scripts_keep_local_lock_without_stale_vm_ban_wording():
    # #924 / #1185: scripts/gate/pages.py and pages.mjs still stay on 127.0.0.1 /
    # localhost, point to docs/AGENT-TESTS.md for VM runs, and must not keep the
    # pre-2026-12-04 claim that test logins can never go to the test VM.
    for name in ("pages.py", "pages.mjs"):
        raw = re.sub(r"\n\s*(?://\s?|#\s|\*\s?)", "\n", (GATE / name).read_text())
        text = " ".join(raw.split()).lower()
        assert "this script runs only against a page on this computer" in text, name
        assert "vm test logins follow docs/agent-tests.md, #924" in text, name
        assert "for the test vm see docs/agent-tests.md" in text, name
        for stale in (
            "test logins go only to a page on this computer",
            "typed only into a page on this computer",
            "never into the test vm",
            "a test login goes only to 127.0.0.1 or localhost",
            "never the vm's name",
        ):
            assert stale not in text, (name, stale)


def test_pages_py_wires_local_url_and_loopback_docker_publish(monkeypatch, tmp_path):
    # #1185: main() validates its URL via local_url() before touching Docker or
    # ports, and serve() publishes the candidate container on 127.0.0.1 only.
    pages = _pages()
    monkeypatch.setenv("PORT", "99999")
    with pytest.raises(SystemExit) as exc:
        pages.main(["pages.py", "btctx:test", str(tmp_path / "out")])
    assert "refused: http://127.0.0.1:99999" in str(exc.value)
    assert "; for the test VM see docs/AGENT-TESTS.md" in str(exc.value)

    seen = []
    monkeypatch.setattr(pages, "docker", lambda *args, **kwargs: seen.append(args))
    pages.serve("btctx:test", "btctx-pages-test", 9553)
    assert len(seen) == 1
    args = seen[0]
    p_idx = args.index("-p")
    assert args[p_idx + 1] == "127.0.0.1:9553:80"


def test_every_step_reported_is_the_guides_and_both_scripts_agree():
    steps = _pages().STEPS
    assert tuple(steps) == PAGE_STEPS
    in_browser = re.findall(r"""\bstep\(\s*["']([A-Z]+-\d+[a-z]?)["']""", (GATE / "pages.mjs").read_text())
    assert in_browser == list(steps)
    guide = GUIDE.read_text()
    for step in steps:
        assert f"- **{step}**" in guide, step


def _step_text(guide, step):
    begin = guide.index(f"- **{step}**")
    end = guide.find("\n- **", begin + 1)
    return guide[begin:end]


def test_the_page_steps_are_the_scripts_not_a_persons():
    guide = GUIDE.read_text()
    by_hand = guide[guide.index("## What stays by hand"):guide.index("## What CI already proves")]
    rows = [line for line in by_hand.splitlines() if line.startswith("|")]
    for row in rows:
        assert not re.search(r"\b(AUTH-[123]|BAK-[23]|SEC-8|END-2)\b", row), row
    assert "scripts/gate/pages.py" in by_hand
    for step in PAGE_STEPS:
        assert "scripts/gate/pages.py" in _step_text(guide, step), step


def _last_line(pages, reported, code, ports_kept, capsys):
    ok = pages.verdict(reported, code, ports_kept)
    return ok, capsys.readouterr().out.splitlines()[-1].split(" ", 1)[1]


def _reported(failing=()):
    return [{"id": step, "verdict": "FAIL" if step in failing else "PASS"} for step in PAGE_STEPS]


@pytest.mark.parametrize("reported, code, ports_kept, last", [
    (_reported(), 0, True, "PASS 7 of 7 steps passed"),
    # The browser script exits 1 on any FAIL: the run still ends on its FAIL line
    (_reported({"BAK-2"}), 1, True, "FAIL 6 of 7 steps passed"),
    ([], 1, True, "FAIL 0 of 7 steps passed"),  # it stopped before writing anything
    (_reported(), 3, True, "FAIL 7 of 7 steps passed"),  # it crashed after the last step
    (_reported()[:-1], 0, True, "FAIL 6 of 7 steps passed"),  # a step never reported
    (_reported(), 0, False, "FAIL 7 of 7 steps passed; the owner's ports changed"),
])
def test_the_run_ends_on_one_pass_or_fail_line(reported, code, ports_kept, last, capsys):
    ok, line = _last_line(_pages(), reported, code, ports_kept, capsys)
    assert line == last and ok == last.startswith("PASS")


def _frontend_confirm(filename: str, anchor: str) -> tuple[str, str]:
    """The (title, confirmLabel) passed to ConfirmDialog in `filename` under `anchor`."""
    text = (ROOT / "frontend" / "src" / "components" / filename).read_text()
    start = text.index(anchor)
    nxt = text.find("\n  const ", start + len(anchor))
    block = text[start:] if nxt == -1 else text[start:nxt]
    match = re.search(r'title:\s*"([^"]+)"[\s\S]*?confirmLabel:\s*"([^"]+)"', block)
    assert match, f"no confirm dialog spec in {filename} after {anchor!r}"
    return match.group(1), match.group(2)


def _js_block(source: str, anchor: str) -> str:
    """Slice from `anchor` through the matching closing brace of its first `{...}` block."""
    start = source.index(anchor)
    open_brace = source.index("{", start)
    depth = 0
    for i in range(open_brace, len(source)):
        if source[i] == "{":
            depth += 1
        elif source[i] == "}":
            depth -= 1
            if depth == 0:
                return source[start : i + 1]
    raise AssertionError(f"unclosed block for {anchor!r}")


def _strip_js_comments(source: str) -> str:
    """Drop JS line and block comments so structural assertions cannot match commented-out code."""
    without_block = re.sub(r"/\*[\s\S]*?\*/", "", source)
    return re.sub(r"(^|[^:\\])//[^\n]*", r"\1", without_block)


def _confirm_calls(block: str) -> list[tuple[str, str]]:
    return re.findall(r'await\s+confirmStyled\(\s*"([^"]+)"\s*,\s*"([^"]+)"\s*\)', block)


@pytest.mark.skipif(shutil.which("node") is None, reason="needs node")
def test_pages_mjs_syntax_is_valid():
    run = subprocess.run(["node", "--check", str(GATE / "pages.mjs")], capture_output=True, text=True, timeout=30)
    assert run.returncode == 0, run.stderr


def test_pages_mjs_answers_styled_dialogs_matching_frontend():
    """#1189: pages.mjs confirms BitcoinTX's styled ConfirmDialogs (#1135) with
    the exact titles/labels from frontend/src and waits past the pointer guard."""
    script = _strip_js_comments((GATE / "pages.mjs").read_text())
    guard_src = (ROOT / "frontend" / "src" / "hooks" / "useDialogClickGuard.ts").read_text()
    guard_match = re.search(r"\$\{base\}\s+([a-z0-9-]+)", guard_src)
    assert guard_match, "could not find click-guard class name in useDialogClickGuard.ts"
    guard_class = guard_match.group(1)

    helper = _js_block(script, "async function confirmStyled(")
    assert 'getByRole("dialog", { name: title })' in helper
    assert 'await dialog.waitFor({ state: "visible"' in helper
    assert 'getByRole("button", { name: buttonName, exact: true })' in helper
    guarded_click = f'await button.and(page.locator(":not(.{guard_class})")).click()'
    assert guarded_click in helper
    assert 'await dialog.waitFor({ state: "hidden"' in helper
    assert helper.index(guarded_click) < helper.index('await dialog.waitFor({ state: "hidden"')
    assert "dialogs.length === before" in helper

    logout_spec = _frontend_confirm("Header.tsx", "const handleLogout")
    new_key_spec = _frontend_confirm("ConnectAiSetting.tsx", "const create")
    reset_spec = _frontend_confirm("AccountSettings.tsx", "const handleCredentialUpdate")

    logout_fn = _js_block(script, "async function logOut(")
    assert _confirm_calls(logout_fn) == [logout_spec]
    assert logout_fn.index("confirmStyled(") < logout_fn.index("await at(/\\/login$/")

    bak3 = _js_block(script, 'await step("BAK-3"')
    assert _confirm_calls(bak3) == [new_key_spec]
    assert bak3.index('name: "New key"') < bak3.index("confirmStyled(") < bak3.index("shownKey")

    sec8 = _js_block(script, 'await step("SEC-8"')
    submit_fn = _js_block(sec8, "const submit =")
    assert _confirm_calls(submit_fn) == [reset_spec]
    assert submit_fn.index('name: "Update"') < submit_fn.index("confirmStyled(")
    assert sec8.count("await submit();") == 3
    assert "await logOut(saw);" in sec8

    end2 = _js_block(script, 'await step("END-2"')
    assert "await logOut(saw);" in end2


def test_agent_tests_guide_has_no_stale_1189_workaround():
    guide = GUIDE.read_text()
    assert "#1189" not in guide
    assert "doesn't answer 2.0.5's own dialogs" not in guide
