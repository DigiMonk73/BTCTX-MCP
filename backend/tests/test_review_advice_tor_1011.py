"""
#1011: Ledger Review's advice for a value left blank or $0 said to clear it
"to use that hour's price" while public price sites are reached through Tor.
Bitstamp refuses BitcoinTX's requests there (#241), so an older hour may
have no price, as the Edit form says (frontend/src/utils/priceStatus.ts,
throughTorRefused and torWarning). The review now says the form's sentence
after its own advice, under each answer to "Download the price history once
without Tor?".
"""

from pathlib import Path

import pytest

from backend.services import hourly_prices, outbound, review

ADVISED = ("income_without_value", "gift_without_value", "zero_proceeds_spend")
TOR = "socks5h://127.0.0.1:9050"
MEMPOOL = "http://mempool.local"
REFUSED = "Through Tor, Bitstamp currently refuses BitcoinTX's requests, so an older hour may have no price: "
UNANSWERED = REFUSED + "then type the value, or let BitcoinTX download the price history once without Tor when it asks."
KEPT_ON_TOR = REFUSED + "then type the value (you chose to keep the price history on Tor)."
FORM = Path(__file__).resolve().parents[2] / "frontend" / "src" / "utils" / "priceStatus.ts"


NOT_STORED = {"until": None, "shipped": False, "state": "failed"}
STORED = {"until": "2026-10-31T23:00Z", "shipped": False, "state": "complete"}


def _actions(monkeypatch, answer: str | None, history: dict = NOT_STORED, **settings) -> dict[str, str]:
    settings.setdefault("history_direct", answer == "yes")
    monkeypatch.setattr(outbound, "current", lambda: outbound.NetworkSettings(**settings))
    monkeypatch.setattr(outbound, "without_tor_answer", lambda: answer)
    monkeypatch.setattr(hourly_prices, "download_status", lambda: history)
    return {key: review.advice(key) for key in ADVISED}


@pytest.mark.parametrize("answer, sentence", [(None, UNANSWERED), ("no", KEPT_ON_TOR)], ids=["unanswered", "no"])
@pytest.mark.parametrize("choice", [{"price_source": "public"},
                                    {"price_source": "mempool", "mempool_url": MEMPOOL, "mempool_fallback": True},
                                    {"price_source": "mempool", "mempool_fallback": True}],
                         ids=["public", "mempool-with-backup", "mempool-not-installed-with-backup"])
def test_through_tor_the_advice_says_an_older_hour_may_have_no_price(monkeypatch, answer, sentence, choice):
    for key, action in _actions(monkeypatch, answer, proxy_url=TOR, **choice).items():
        assert action == f"{review.CHECKS[key][1]} {sentence}", (key, action)


def test_after_a_yes_the_history_downloads_and_the_advice_is_its_own(monkeypatch):
    actions = _actions(monkeypatch, "yes", proxy_url=TOR, price_source="public")
    assert actions == {key: review.CHECKS[key][1] for key in ADVISED}


@pytest.mark.parametrize("answer", [None, "no"])
def test_once_the_hourly_history_is_stored_the_advice_is_its_own(monkeypatch, answer):
    """The form says the stored history first, and no Tor sentence (blankPriceSource): downloaded before
    Tor was turned on, or under a Yes later changed to No."""
    actions = _actions(monkeypatch, answer, STORED, proxy_url=TOR, price_source="public")
    assert actions == {key: review.CHECKS[key][1] for key in ADVISED}


@pytest.mark.parametrize("history", [
    {"until": "2025-12-31T23:00Z", "shipped": False, "state": "downloading"},
    {"until": "2025-12-31T23:00Z", "shipped": False, "state": "failed"},
    {"until": None, "shipped": False, "state": "waiting"},
], ids=["downloading", "failed-part-way", "waiting"])
def test_a_history_not_all_here_keeps_the_tor_sentence(monkeypatch, history):
    for key, action in _actions(monkeypatch, None, history, proxy_url=TOR, price_source="public").items():
        assert action == f"{review.CHECKS[key][1]} {UNANSWERED}", (key, action)


def test_without_tor_the_advice_is_its_own(monkeypatch):
    for answer in (None, "no", "yes"):
        actions = _actions(monkeypatch, answer, price_source="public")
        assert actions == {key: review.CHECKS[key][1] for key in ADVISED}


def test_your_mempool_alone_through_tor_keeps_its_own_sentence(monkeypatch):
    """Public sites aren't asked then, so Bitstamp's refusal doesn't matter (#1001's sentence stays)."""
    for key, action in _actions(monkeypatch, None, proxy_url=TOR, price_source="mempool", mempool_url=MEMPOOL).items():
        assert action == f"{review.CHECKS[key][1]} {review.MEMPOOL_ALONE}", (key, action)


def test_where_nobody_is_asked_tor_changes_nothing(monkeypatch):
    for key, action in _actions(monkeypatch, None, proxy_url=TOR, price_source="off").items():
        assert action.endswith("since you chose Nobody."), (key, action)
        assert "Tor" not in action, (key, action)


def test_a_command_without_the_servers_settings_keeps_the_advice(monkeypatch):
    actions = _actions(monkeypatch, None, proxy_url=TOR, price_source="public",
                       server_settings_missing="BTCTX_PRICE_SOURCE")
    assert actions == {key: review.CHECKS[key][1] for key in ADVISED}


def test_another_checks_advice_is_its_own(monkeypatch):
    _actions(monkeypatch, None, proxy_url=TOR, price_source="public")
    assert review.advice("income_value_off") == review.CHECKS["income_value_off"][1]


def test_the_sentences_are_the_edit_forms(monkeypatch):
    """The form builds them from these pieces (torWarning): the review's must not drift from it."""
    form = FORM.read_text()
    for piece in ("then type the value (you chose to keep the price history on Tor)",
                  "then type the value, or let BitcoinTX download the price history once without Tor when it asks",
                  "Through Tor, Bitstamp currently refuses BitcoinTX's requests, so an older ${what} may have no price: ${then}."):
        assert piece in form, piece
    assert review.THROUGH_TOR.format(then=review.THEN_UNANSWERED) == UNANSWERED
    assert review.THROUGH_TOR.format(then=review.THEN_KEPT_ON_TOR) == KEPT_ON_TOR


def test_the_answer_is_the_stored_one(monkeypatch):
    monkeypatch.setattr(outbound, "_direct_record", {"answer": "no", "at": None, "via": None})
    assert outbound.without_tor_answer() == "no"
