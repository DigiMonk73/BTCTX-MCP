"""
BitcoinTX MCP server.

Lets an AI assistant add, find and correct transactions in a BitcoinTX
ledger from pasted text or plain English. Talks to a running BitcoinTX
instance over its REST API; run it locally over stdio from any MCP client.

Environment (none needed for the Mac app: without BTCTX_AI_KEY the server
reads the app's AI key file):
  BTCTX_URL          BitcoinTX base URL (default http://localhost:80)
  BTCTX_AI_KEY       the AI key created in BitcoinTX Settings (Docker, StartOS)
  BTCTX_MCP_FILE     the Mac app's key file, if not in the default place
                     (~/Library/Application Support/BitcoinTX/mcp.json; a
                     2.0 pre-release connector's: BitcoinTX Preview's)
  BTCTX_VERIFY_TLS   "false" to accept a self-signed certificate
  BTCTX_CA_BUNDLE    path to a CA bundle for a private certificate
BTCTX_PASSWORD is no longer used: while it is set, every tool says to replace
it with BTCTX_AI_KEY (btctx_mcp/client.py).
"""

from __future__ import annotations

import functools
import importlib.metadata
import inspect
import logging
import re
from datetime import datetime, time, timezone, tzinfo
from decimal import Decimal
from typing import Annotated, Any, Dict, Literal  # noqa: UP035 (ToolResult)
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from mcp.server.mcpserver import MCPServer
from mcp.server.mcpserver.exceptions import ToolError
from mcp.types import ToolAnnotations
from pydantic import BaseModel, Field

from btctx_mcp.accounts import AccountNames
from btctx_mcp.client import BtctxClient, BtctxError, ChooseAgain, PastYearWarning
from btctx_mcp.guide import LEDGER_GUIDE

# What a tool returns. typing.Dict, not dict: the MCP SDK describes a Dict
# result as {"result": {...}} in the tool's output schema and structured
# output, a dict as the object itself. The released connectors have the
# first shape, and an MCP client may rely on it.
ToolResult = Dict[str, Any]  # noqa: UP006

# Any account BitcoinTX lists, by name (2.0 spec 5.12): checked against its
# list before any request (_account), never a fixed set
AccountName = Annotated[str, Field(description="One of the user's accounts, by name (get_portfolio lists them), "
                                               "or External.")]
TxTypeName = Literal["Buy", "Sell", "Deposit", "Withdrawal", "Transfer"]
DepositSource = Literal["MyBTC", "Gift", "Inherited", "Income", "Interest", "Reward", "Rebate", "N/A"]
WithdrawalPurpose = Literal["Spent", "Gift", "Donation", "Lost"]

# The largest values BitcoinTX takes (backend/schemas/transaction.py, what
# its database holds): 10 digits before the point for an amount or a fee,
# 16 for a USD value. Negative values and ones over those limits are refused
# here, before any request (#1200); amounts must also be more than 0.
AMOUNT_LIMIT = Decimal(10) ** 10
USD_LIMIT = Decimal(10) ** 16
AmountValue = Annotated[Decimal, Field(ge=0, lt=AMOUNT_LIMIT)]
PositiveAmountValue = Annotated[Decimal, Field(gt=0, lt=AMOUNT_LIMIT)]
UsdValue = Annotated[Decimal, Field(ge=0, lt=USD_LIMIT)]

# The fingerprint of a past-year warning the user said yes to (2.0 spec 5.8)
Confirm = Annotated[str | None, Field(
    description="Only after the user said yes to this change of an earlier tax year: the confirm this tool's "
                "earlier answer gave (saved: false), with the same arguments as then. Never set it on your own.")]
# A past-year warning as the tool answers it: what the user is asked about
WARNING_FIELDS = ("detail", "years", "changes", "pending", "recalc_error", "exact", "why_not_exact", "timezone",
                  "confirm")
# BitcoinTX's sentences that only some warnings bring, in the order its own
# dialog shows them: beside an added, edited or deleted bitcoin Transfer dated
# before 2025 (#1040), and beside a choice of coins made or changed in an
# earlier tax year (#711, #1095). In the answer only when the warning has one,
# so every other answer stays as it was
SAID_BY_SOME = ("filed_coins", "coins_chosen")
SHOW_TOO = " Show the user {names} too, word for word."
TO_CHOOSE_AGAIN = ("Nothing was saved: this transaction's coins were chosen, and this changes what leaves. Ask "
                   "the user which coins they sent by the time they left, as their records from then show, and "
                   "call update_transaction again with the same changes and chosen_coins (their choice, adding up "
                   "to what leaves now), or set it back to oldest first (chosen_coins: []). "
                   "Never pick coins for them.")
# A BitcoinTX before 2.0 has no choice of coins: it would save a row naming
# them first in, first out, while the answer reads as if the choice were
# saved (#834)
CHOICE_NEEDS_2_0 = ("This BitcoinTX is 1.x: choosing which coins move needs BitcoinTX 2.0. Nothing was saved. "
                    "Without the choice, 1.x sends the oldest coins first, not the ones the user chose: tell "
                    "them, and leave chosen_coins out only if they say so.")
COINS_MOVED_NEEDS_2_0 = "This BitcoinTX is 1.x: listing the coins a transaction moves needs BitcoinTX 2.0."
# A BTC deposit without `source` is accepted by BitcoinTX as N/A once
# cost_basis_usd is given, so an AI could skip deciding whether it was income
# (#1155); refused here before any preview or save call so it must choose
BTC_DEPOSIT_NEEDS_SOURCE = (
    "A BTC deposit needs a source: MyBTC, Gift, Inherited, Income, Interest, Reward, Rebate or N/A. "
    "Ask the user which it is; never guess. Choose N/A only on purpose: it counts no income, "
    "requires cost_basis_usd as given, and starts the holding period on the deposit's date "
    "(acquired_at isn't allowed)."
)
TO_CONFIRM = ("Nothing was saved: this would change the figures of tax years the user may already have filed. "
              "Show the user detail, the years and the changes, whose dates are in timezone (and pending apart: "
              "rules fixed since those rows were saved), and ask whether to go ahead. Only if they say yes, call {tool} again with the same "
              "arguments and confirm set to this answer's confirm. A copy of the ledger is made first.")


class ChosenCoinInput(BaseModel):
    """Coins the user chose from one purchase or deposit (#711)."""
    acquired_txn_id: int = Field(gt=0, description="The Buy or Deposit that acquired them: its transaction id "
                                                   "(list_transactions).")
    btc: PositiveAmountValue = Field(description="How much of them, BTC (max 8 decimals).")


CHOSEN_COINS = ("Only for a Transfer to another account, or a BTC Withdrawal, from one of the user's wallets, and "
                "only when the user says they chose which coins to send by the time they left, with a record from "
                "then (see the ledger guide): each purchase or deposit those coins came from and the BTC from "
                "it, together exactly what leaves (a Transfer's amount, its fee in it; a Withdrawal's amount and "
                "its BTC fee). Never on an exchange.")


class TransactionInput(BaseModel):
    """One transaction to preview or add. See the ledger guide for which fields each type needs."""
    date: str = Field(description="ISO 8601, e.g. 2024-03-05T14:30:00Z, or 2024-03-05 if the time is unknown.")
    type: TxTypeName
    amount: PositiveAmountValue = Field(
        description="BTC amount (max 8 decimals), or USD for dollars (a bank or an exchange's USD account). "
                    "BTC Transfer: total that left the source INCLUDING the network fee (a wallet to itself, "
                    "a consolidation: only the fee is recorded). "
                    "USD Transfer (a bank <-> an exchange's USD account): what arrived; the fee is on top. "
                    "Withdrawal: what the recipient got; the network fee is on top.",
    )
    from_account: AccountName
    to_account: AccountName
    cost_basis_usd: UsdValue | None = Field(
        default=None, description="Buy: USD spent excluding fee. Deposit: basis (auto-filled for Income/Interest/Reward/Rebate, "
                                  "and for Inherited from the date of death).")
    proceeds_usd: UsdValue | None = Field(
        default=None, description="Sell: gross USD before fees. Withdrawal/Spent: USD value received (auto-filled if omitted).")
    fee_amount: AmountValue | None = Field(
        default=None, description="Fee amount; USD for Buy/Sell and moves out of a bank or an exchange's USD account, "
                                  "BTC for on-chain moves.")
    fee_currency: Literal["BTC", "USD"] | None = None
    source: DepositSource | None = Field(
        default=None,
        description="Required for BTC deposits (MyBTC, Gift, Inherited, Income, Interest, Reward, Rebate or N/A; "
                    "not needed for USD deposits). N/A means no income is counted, cost_basis_usd is required as "
                    "given, and the holding period starts on the deposit's date (acquired_at isn't allowed).",
    )
    purpose: WithdrawalPurpose | None = Field(default=None, description="Required for BTC withdrawals.")
    fmv_usd: UsdValue | None = Field(
        default=None, description="Gift/Donation/Lost withdrawals: fair market value when it left "
                                  "(that hour's price x amount if omitted).")
    fee_usd: UsdValue | None = Field(
        default=None, description="A BTC network fee's USD value, if the user knows it (otherwise fee x the "
                                  "price when its hour began is stored).")
    acquired_at: str | None = Field(
        default=None, description="MyBTC/Gift deposits into a wallet or an exchange's BTC account: when the "
                                  "coins were originally acquired (for a gift, by the giver), e.g. 2021-03-14. "
                                  "The holding period and Form 8949's date acquired use it; omitted, the "
                                  "deposit's date. Inherited deposits: the date of death (required).")
    not_a_duplicate_of: int | None = Field(
        default=None, description="Only when the user says this row is another transaction than the one "
                                  "preview_transactions matched as a duplicate: that row's matched_transaction_id. "
                                  "It's then saved, once (sent again, it's left out). Never set it on your own. "
                                  "An identical row beside it needs it too, or the request is refused as unclear.")
    chosen_coins: list[ChosenCoinInput] | None = Field(
        default=None, description=CHOSEN_COINS + " Omitted: the oldest coins leave first.")


_client: BtctxClient | None = None


def get_client() -> BtctxClient:
    global _client
    if _client is None:
        _client = BtctxClient.from_env()
    return _client


def set_client(client: BtctxClient | None) -> None:
    """Inject a client (tests)."""
    global _client
    _client = client


# Version check: the connector and BitcoinTX should be the same release
def connector_version() -> str | None:
    try:
        return importlib.metadata.version("btctx-mcp")
    except importlib.metadata.PackageNotFoundError:  # run from a source tree
        return None


# A version: BitcoinTX's X.Y.Z or a 2.0 pre-release's X.Y.Z-alpha.N or
# X.Y.Z-beta.N, or the connector's own, in PEP 440's form (X.Y.ZaN, X.Y.ZbN)
VERSION = re.compile(r"(\d+)\.(\d+)\.(\d+)(?:(?:-(alpha|beta)\.|([ab]))([1-9]\d*))?")
# An alpha sorts before a beta, a beta before its release
STAGES = {"a": 0, "b": 1}
FINAL = 2


def _release(version: str) -> tuple | None:
    """A version to compare: a release sorts after its betas, a beta after
    the alphas (2.0 plan 7.4, B10a), so BitcoinTX's 2.0.0-beta.1 and the
    connector's 2.0.0b1 are one."""
    found = VERSION.fullmatch(version)
    if not found:
        return None
    x, y, z, word, letter, n = found.groups()
    stage = (word or letter or "")[:1]
    return int(x), int(y), int(z), STAGES.get(stage, FINAL), int(n or 0)


def _pinned(version: str) -> str:
    """The version as btctx-mcp== takes it: PEP 440's X.Y.ZaN, X.Y.ZbN for a pre-release."""
    release = _release(version)
    if release is None:
        return version
    x, y, z, stage, n = release
    return f"{x}.{y}.{z}" if stage == FINAL else f"{x}.{y}.{z}{'ab'[stage]}{n}"


def mismatch_notice(connector: str | None, app: str | None) -> str | None:
    """The line every tool reply starts with when the versions differ."""
    if not connector or not app or connector == app:
        return None
    c, a = _release(connector), _release(app)
    if c and c == a:
        return None
    head = f"Your BitcoinTX connector is v{connector} but BitcoinTX is v{app}."
    if c and a and c > a:
        return f"{head} Update BitcoinTX, or set the connector back to v{_pinned(app)} in your AI app's settings."
    return (f"{head} In your AI app's settings, change btctx-mcp=={connector} in its uvx command "
            f"to btctx-mcp=={_pinned(app)}, then restart the AI app.")


_version = {"checked": False, "notice": None}


async def _version_notice() -> str | None:
    """Checked once BitcoinTX answers (so a BitcoinTX that was down at first is
    checked on a later call); a warning only, the tool still runs."""
    if not _version["checked"]:
        app = await get_client().app_version()
        if app is not None:
            _version.update(checked=True, notice=mismatch_notice(connector_version(), app))
    return _version["notice"]


def with_version_notice(fn):
    """Put the version notice first in the tool's reply (or error)."""
    @functools.wraps(fn)
    async def tool(*args: Any, **kwargs: Any) -> Any:
        try:
            result = fn(*args, **kwargs)
            if inspect.isawaitable(result):
                result = await result
        except ToolError as exc:
            notice = await _version_notice()
            raise ToolError(f"{notice}\n\n{exc}" if notice else str(exc)) from exc
        notice = await _version_notice()
        if notice and isinstance(result, str):
            return f"{notice}\n\n{result}"
        if notice and isinstance(result, dict):
            return {"notice": notice, **result}
        return result
    return tool


async def _call(method: str, path: str, **kwargs: Any) -> Any:
    try:
        return await get_client().request(method, path, **kwargs)
    except BtctxError as exc:
        raise ToolError(str(exc)) from exc


async def _write(method: str, path: str, confirm: str | None, **kwargs: Any) -> tuple[Any, dict[str, Any] | None]:
    """(BitcoinTX's answer, None), or (None, its past-year warning) when the
    write would change an earlier tax year's figures and saved nothing
    (2.0 spec 5.8). `confirm`, the user's yes, goes as ?confirm=."""
    try:
        return await get_client().request(method, path, params={"confirm": confirm} if confirm else None,
                                          **kwargs), None
    except PastYearWarning as warning:
        return None, warning.body
    except ChooseAgain:
        raise  # the caller's answer, not an error
    except BtctxError as exc:
        raise ToolError(str(exc)) from exc


def _asks(warning: dict[str, Any], tool: str) -> dict[str, Any]:
    """The tool's answer to a past-year warning: saved false, what the user
    is asked about, and how to confirm it."""
    said = {key: warning[key] for key in SAID_BY_SOME if warning.get(key)}
    show_too = SHOW_TOO.format(names=" and ".join(said)) if said else ""
    return {"saved": False, **{key: warning.get(key) for key in WARNING_FIELDS}, **said,
            "to_confirm": TO_CONFIRM.format(tool=tool) + show_too}


def _require_btc_deposit_source(
    tx_type: str | None, to_account_id: int | None, source: str | None, names: AccountNames, prefix: str = ""
) -> None:
    """A Deposit into a BTC account needs `source` (#1155, #1200): refused
    here before any preview, add or update call so an AI must choose the
    source (or N/A on purpose) rather than sending a blank one."""
    if tx_type == "Deposit" and to_account_id is not None and names.is_btc(to_account_id) and not (source or "").strip():
        raise ToolError(f"{prefix}{BTC_DEPOSIT_NEEDS_SOURCE}")


def _check_btc_deposit_source(rows: list[dict[str, Any]], names: AccountNames) -> None:
    """Refuse any row in `rows` that is a BTC deposit without `source`."""
    for index, row in enumerate(rows, 1):
        found = names.find(row["to_account"])
        prefix = f"Row {index}: " if len(rows) > 1 else ""
        _require_btc_deposit_source(row["type"], found[0] if found else None, row.get("source"), names, prefix)


async def _rows(transactions: list[TransactionInput]) -> list[dict[str, Any]]:
    """The rows as BitcoinTX takes them, each account by its name now: an
    unknown name, or a BTC deposit without `source`, is refused before the
    rows are sent."""
    if not transactions:
        raise ToolError("Provide at least one transaction.")
    rows = [t.model_dump(mode="json", exclude_none=True) for t in transactions]
    # Refresh once when any Deposit omits `source`, so an account deleted and
    # recreated under the same name with another currency can't slip past (#1200)
    if any(row["type"] == "Deposit" and not row.get("source") for row in rows):
        await _account_names(fresh=True)
    for row in rows:
        row["from_account"] = (await _account(row["from_account"]))[1]
        row["to_account"] = (await _account(row["to_account"]))[1]
    _check_btc_deposit_source(rows, await _account_names())
    if any(row.get("chosen_coins") for row in rows):  # [] is oldest first, as 1.x does too
        await _refused_before_2_0(CHOICE_NEEDS_2_0)
    return rows


# The user's accounts as BitcoinTX lists them (2.0 spec 5.12): read once per
# run, again on a name they don't have, and again before an id is sent
_accounts: dict[str, AccountNames | None] = {"names": None}


async def _account_names(fresh: bool = False) -> AccountNames:
    """The list read before (none yet: read now), or read afresh."""
    if fresh or _accounts["names"] is None:
        try:
            listed = await get_client().accounts()
        except BtctxError as exc:
            raise ToolError(str(exc)) from exc
        _accounts["names"] = AccountNames(listed)
    return _accounts["names"]


async def _refused_before_2_0(refusal: str) -> None:
    """ToolError, nothing sent, when BitcoinTX is older than 2.0. A list read
    as 1.x's is read again first: BitcoinTX may have been updated since."""
    if (await _account_names()).before_2_0 and (await _account_names(fresh=True)).before_2_0:
        raise ToolError(refusal)


async def _account(name: str, fresh: bool = False) -> tuple[int, str]:
    """(id, name now) of the account `name` names (External's too); a name
    the list doesn't have is looked for once more in the list read afresh
    (one added or renamed since), then refused: ToolError, nothing sent.
    `fresh`: read afresh first, as before an id is sent, so a rename
    meanwhile can't send a stale one."""
    names = await _account_names(fresh)
    found = names.find(name)
    if found is None and not fresh:
        names = await _account_names(fresh=True)
        found = names.find(name)
    if found is None:
        raise ToolError(names.refusal(name))
    return found


def _parse_ts(value: str) -> datetime:
    """A timestamp BitcoinTX sent (stored in UTC)."""
    dt = datetime.fromisoformat(value.replace("Z", "+00:00"))
    return dt if dt.tzinfo else dt.replace(tzinfo=timezone.utc)


# Besides ISO 8601, the formats add_transactions reads (the list in
# backend/services/csv_import.py, _DATE_FORMATS): (format, date only).
_OTHER_DATE_FORMATS = (
    ("%Y-%m-%dT%H:%M:%SZ", False), ("%Y-%m-%dT%H:%M:%S%z", False), ("%Y-%m-%d %H:%M:%S UTC", False),
    ("%Y-%m-%dT%H:%M:%S", False), ("%Y-%m-%d %H:%M:%S", False), ("%Y-%m-%d", True),
    ("%m/%d/%Y %H:%M:%S", False), ("%m/%d/%Y", True),
)


# A date this connector reads itself (update_transaction's, get_btc_price's)
# that can't be read for sure, refused in the words BitcoinTX refuses it in
# a row add_transactions sends (#1034; backend/services/csv_import.py,
# CLOCK_CHANGE, and entry_import.py, TWO_WAYS: a test holds them equal)
CLOCK_CHANGE = ("Date '{text}' is when the clocks change in {zone}, so its time is unclear: write it with its "
                "offset ({first} or {second}).")
TWO_WAYS = ("{what} '{text}' reads two ways, {month_first} or {day_first}: send it year first ({first} or "
            "{second}). If the source doesn't say which it is, ask the user.")
# And one that leaves the years a date can hold once it is in UTC, a time
# in year 1 or 9999 (#1056; backend/services/tax_time.py, date_out_of_range)
OUT_OF_RANGE = "{what} is out of range: BitcoinTX takes dates from 3 January 2009 to the present."


def _parse_date_text(raw: str) -> tuple[datetime, bool] | None:
    """(the date, whether it is a date alone), or None if it isn't one. Naive
    when no timezone is stated. Same reading as add_transactions
    (backend/services/entry_import.py, _normalize_date)."""
    try:
        return datetime.fromisoformat(raw.replace("Z", "+00:00")), len(raw) <= 10 and ":" not in raw
    except ValueError:
        pass
    for fmt, date_only in _OTHER_DATE_FORMATS:
        try:
            dt = datetime.strptime(raw, fmt)
        except ValueError:
            continue
        if fmt.endswith(("Z", " UTC")):
            dt = dt.replace(tzinfo=timezone.utc)
        return dt, date_only
    return None


async def _tax_zone() -> tzinfo:
    """The user's tax timezone (BitcoinTX Settings): dates without a timezone are read in it."""
    data = await _call("GET", "/api/settings/tax-timezone")
    name = (data.get("timezone") if isinstance(data, dict) else None) or "UTC"
    if name == "UTC":
        return timezone.utc
    try:
        return ZoneInfo(name)
    # A name only the server's own zone files hold, as a 1.2.8 server kept
    # one (#407): a folder of zones fails with an OS error, and a part naming
    # a module of tzdata with a TypeError on Python 3.10 and 3.11
    except (ZoneInfoNotFoundError, ValueError, OSError, TypeError) as exc:
        raise ToolError(f"The connector's timezone data (tzdata) doesn't know the tax timezone {name}; "
                        "update the connector (btctx-mcp) or its tzdata package, or choose the tax timezone "
                        "again in BitcoinTX's Settings.") from exc


def _with_its_zone(parsed: tuple[datetime, bool], zone: tzinfo, bare_date_at: time) -> datetime:
    """A parsed date with a timezone: without one it is in `zone`, and a
    date alone is at `bare_date_at` there (midday for a transaction)."""
    dt, date_only = parsed
    if dt.tzinfo is None:
        dt = datetime.combine(dt.date(), bare_date_at, tzinfo=zone) if date_only else dt.replace(tzinfo=zone)
    return dt


def _in_utc(parsed: tuple[datetime, bool], zone: tzinfo, bare_date_at: time, what: str = "The date") -> datetime:
    """A parsed date in UTC (_with_its_zone). One that is past year 9999
    or before year 1 there is refused (OUT_OF_RANGE)."""
    try:
        return _with_its_zone(parsed, zone, bare_date_at).astimezone(timezone.utc)
    except OverflowError:
        raise ToolError(OUT_OF_RANGE.format(what=what)) from None


def _filter_bound(parsed: tuple[datetime, bool], zone: tzinfo, bare_date_at: time) -> datetime:
    """A date list_transactions filters by, in UTC. One that leaves the
    calendar on the way is read as the calendar's edge on that side, not
    refused: no transaction is dated past it, so it filters as the moment
    itself would, and "to 9999-12-31" lists the same rows in every tax
    timezone (#1056: west of UTC that day's end is year 10000)."""
    local = _with_its_zone(parsed, zone, bare_date_at)
    try:
        return local.astimezone(timezone.utc)
    except OverflowError:
        return (datetime.min if local.year == 1 else datetime.max).replace(tzinfo=timezone.utc)


def _one_reading(what: str, raw: str, parsed: tuple[datetime, bool]) -> None:
    """Refuses a date with slashes whose day and month can change places
    (05/03/2024, TWO_WAYS): it was read month first, without a note. One
    with a single reading (05/13/2024, 05/05/2024) passes."""
    day = parsed[0].date()
    if "/" not in raw or day.day > 12 or day.day == day.month:
        return
    other = day.replace(month=day.day, day=day.month)
    time_written = "" if parsed[1] else f"T{parsed[0].time().isoformat()}"
    raise ToolError(TWO_WAYS.format(
        what=what, text=raw, month_first=f"{day:%B} {day.day}, {day.year}",
        day_first=f"{other:%B} {other.day}, {other.year}",
        first=f"{day.isoformat()}{time_written}", second=f"{other.isoformat()}{time_written}"))


def _one_moment(raw: str, parsed: tuple[datetime, bool], zone: tzinfo, days_apart: bool = False) -> None:
    """Refuses a time written without a timezone that the clocks of `zone`
    skip or repeat (CLOCK_CHANGE): it was read as the first of its two
    readings, without a note. A date alone is its midday. With
    `days_apart` (a date originally acquired, kept as its day), only when
    the two readings are two days there, and never a date alone."""
    local, date_only = parsed
    if local.tzinfo is not None or (days_apart and date_only):
        return
    naive = datetime.combine(local.date(), time(12)) if date_only else local
    first, second = naive.replace(tzinfo=zone, fold=0), naive.replace(tzinfo=zone, fold=1)
    if first.utcoffset() == second.utcoffset() or (days_apart and _day_in(first, zone) == _day_in(second, zone)):
        return
    raise ToolError(CLOCK_CHANGE.format(text=raw, zone=zone, first=first.isoformat(), second=second.isoformat()))


def _day_in(moment: datetime, zone: tzinfo):
    """The moment's date in `zone` (through UTC: a time the clocks skip is another there)."""
    return moment.astimezone(timezone.utc).astimezone(zone).date()


def _parse_filter_date(value: str | None) -> tuple[datetime, bool] | None:
    if not value:
        return None
    parsed = _parse_date_text(value.strip())
    if parsed is None:
        raise ToolError(f"Invalid date '{value}'. Use YYYY-MM-DD.")
    return parsed


def _from_price(tx: dict[str, Any]) -> dict[str, Any] | None:
    """Which values BitcoinTX filled in from a price, and that price: its hour or day
    (UTC), source and USD per BTC, as the preview and add answers give them (#208).
    From the API's values_from_price and price_used (services/transaction.py)."""
    values = tx.get("values_from_price") or []
    return {"values": values, **(tx.get("price_used") or {})} if values else None


def _balance(account: dict[str, Any]) -> Any:
    """A BTC account's balance with all eight places ("0.00000005"): the API gives a
    number, which JSON writes as 5e-08 under 0.0001 (#101). A dollar balance as given."""
    return f"{account['balance']:.8f}" if account.get("currency") == "BTC" else account["balance"]


def _compact(tx: dict[str, Any], names: AccountNames) -> dict[str, Any]:
    out = {
        "id": tx["id"],
        "date": tx["timestamp"],
        "type": tx["type"],
        "amount": tx.get("amount"),
        "from": names.name(tx.get("from_account_id")),
        "to": names.name(tx.get("to_account_id")),
    }
    for key in ("fee_amount", "fee_currency", "source", "purpose", "cost_basis_usd",
                "proceeds_usd", "gross_proceeds_usd", "fmv_usd", "fee_usd", "realized_gain_usd", "holding_period",
                "broker_reporting", "acquired_at", "chosen_coins", "coins_chosen_at"):
        val = tx.get(key)
        if val not in (None, "", "N/A") and not (key == "fee_amount" and Decimal(str(val)) == 0):
            out[key] = val
    if "proceeds_usd" not in out:  # e.g. a spend changed into a gift keeps its old gross
        out.pop("gross_proceeds_usd", None)
    if priced := _from_price(tx):
        out["from_price"] = priced
    return out


mcp = MCPServer(
    name="bitcointx",
    title="BitcoinTX",
    description="Add and correct transactions in a self-hosted BitcoinTX Bitcoin tax ledger.",
    instructions=LEDGER_GUIDE,
)
# The SDK logs at INFO to stderr, which AI apps keep in log files; httpx's
# request lines (…/price/history?date=… or ?at=…) would name the ledger's dates there.
logging.getLogger("httpx").setLevel(logging.WARNING)

READ_ONLY = ToolAnnotations(read_only_hint=True, open_world_hint=False)


@mcp.tool(annotations=READ_ONLY)
@with_version_notice
def get_ledger_guide() -> str:
    """How to map exchange emails, wallet history and plain English onto BitcoinTX
    accounts, transaction types and tax fields. Read this before adding transactions."""
    return LEDGER_GUIDE


@mcp.tool(annotations=READ_ONLY)
@with_version_notice
async def get_portfolio() -> ToolResult:
    """Current balance of every account, the user's accounts (each by id, name, kind: bank,
    wallet or exchange, currency, its exchange's name, and whether it's hidden in Settings),
    average cost basis per BTC, the live BTC price and where it came from (or, when there's
    none, BitcoinTX's reason in btc_price_unavailable), and the user's tax timezone (dates
    without a timezone are interpreted in it).
    Useful to reconcile against what the user's cold wallet or exchange actually shows."""
    balances = await _call("GET", "/api/calculations/accounts/balances")
    names = await _account_names(fresh=True)
    avg = await _call("GET", "/api/calculations/average-cost-basis")
    unavailable = None
    try:
        price = await _call("GET", "/api/bitcoin/price")
    except ToolError as exc:
        price, unavailable = None, str(exc)  # why: Nobody, not chosen yet, no answer… (#145)
    tz = await _call("GET", "/api/settings/tax-timezone")
    return {
        "tax_timezone": tz.get("timezone"),
        "balances": [
            {"account": b["name"], "currency": b["currency"], "balance": _balance(b)}
            for b in balances
        ],
        "accounts": names.yours,
        "average_cost_basis": avg,
        "btc_price_usd": price.get("USD") if isinstance(price, dict) else None,
        "btc_price_source": price.get("source") if isinstance(price, dict) else None,
        **({"btc_price_unavailable": unavailable} if unavailable else {}),
    }


@mcp.tool(annotations=READ_ONLY)
@with_version_notice
async def list_transactions(
    start_date: str | None = None,
    end_date: str | None = None,
    type: TxTypeName | None = None,
    account: AccountName | None = None,
    limit: int = 50,
) -> ToolResult:
    """Find recorded transactions, newest first. Filter by date range (YYYY-MM-DD, inclusive,
    days in the user's tax timezone), type, and an account on either side. Use it to find an
    id before updating or deleting. A transaction with values BitcoinTX filled in from a price
    has from_price: which values, and that price's hour (or day) in UTC, source and USD per BTC."""
    first, last = _parse_filter_date(start_date), _parse_filter_date(end_date)
    zone = await _tax_zone() if first or last else timezone.utc
    start = _filter_bound(first, zone, time.min) if first else None  # a date alone: the whole day
    end = _filter_bound(last, zone, time.max) if last else None
    acct_id = (await _account(account, fresh=True))[0] if account else None
    txs = await _call("GET", "/api/transactions")
    names = await _account_names()

    matched = []
    for tx in txs:
        ts = _parse_ts(tx["timestamp"])
        if start and ts < start:
            continue
        if end and ts > end:
            continue
        if type and tx["type"] != type:
            continue
        if acct_id and acct_id not in (tx.get("from_account_id"), tx.get("to_account_id")):
            continue
        matched.append(tx)

    limit = max(1, min(limit, 500))
    return {
        "total_matching": len(matched),
        "returned": min(len(matched), limit),
        "transactions": [_compact(tx, names) for tx in matched[:limit]],
    }


@mcp.tool(annotations=ToolAnnotations(read_only_hint=True, open_world_hint=True))
@with_version_notice
async def get_btc_price(date: str | None = None) -> ToolResult:
    """BTC price in USD. For a transaction, pass its date and time as you would to
    add_transactions (e.g. 2025-07-31T21:05:00, in the tax timezone unless an offset is
    given): you get the price BitcoinTX itself uses for income, spending and fees, the
    price when that hour began (UTC), or that day's 00:00 UTC price where it has no hourly
    one ("moment" says which). A date alone (YYYY-MM-DD) gives that UTC day's 00:00
    price; with no date, the price right now. Use it to value income, spending, or gifts
    when the user doesn't know the USD amount. "source" says where the price came from:
    "mempool" is the user's own Mempool, any other name a public price site."""
    if date:
        data = await _call("GET", "/api/bitcoin/price/history", params=await _price_query(date))
    else:
        data = await _call("GET", "/api/bitcoin/price")
    result = {"date": date or "now", "usd": data.get("USD") if isinstance(data, dict) else data}
    if isinstance(data, dict) and data.get("moment"):
        result.update(moment=data["moment"], priced_at=data.get("at"))
    if isinstance(data, dict) and data.get("source"):
        result["source"] = data["source"]  # "mempool" (the user's own) or a public site's name (#145)
    return result


@mcp.tool(annotations=READ_ONLY)
@with_version_notice
async def review_ledger() -> ToolResult:
    """Read-only Ledger review: saved transactions worth a second look (transactions naming
    an account that doesn't exist, or none, which the owner edits into an account or
    deletes; figures Recalculate Ledger would change; Spent withdrawals saved with $0
    proceeds; Lost withdrawals still carrying a loss; BTC withdrawals whose purpose isn't
    Spent, Gift, Donation or Lost (each counts as Spent until the owner chooses; only the owner knows which it was: ask, never
    guess; as Spent with none recorded, its proceeds are what the owner got for it); BTC
    deposits, not income or a rebate, with a $0 or
    blank cost basis; Buys with a $0 or blank cost basis;
    values BitcoinTX priced at the day's price that the price of their hour would change,
    by tax year, which only the owner can apply, in Settings (they change figures, and a
    year already filed is a question for a tax professional); Inherited deposits without a
    date of death; income or rebate deposits with a $0 or blank value, or with a typed value
    far from that hour's price; gifts, donations and lost coins with a $0 or blank value). Each
    item has its id, date, what looks
    odd and what would change; `total` counts these. Last, the reminders (kind "reminder", not
    in `total`, not errors), each with one explanation for its group: My BTC and Gift deposits
    without a date originally acquired (pass it on in short and suggest changing the Source,
    and checking the cost basis, if they are really income, interest, rewards or rebates); coins
    chosen after they left (a choice saved on a later day than its coins left: pass it on, that
    the user's records from then should show it; nothing to fix); and exchange Sells the
    exchange's Form 1099-DA may show differently (suggest comparing each with that form, and
    their tax preparer where they differ).
    Changes nothing; show it to the user and let them decide what to edit."""
    return await _call("GET", "/api/review")


@mcp.tool(annotations=READ_ONLY)
@with_version_notice
async def preview_transactions(transactions: list[TransactionInput]) -> ToolResult:
    """Dry run: validate transactions, auto-fill missing USD values from historical prices
    (each row's simulated.from_price says which of simulated's values and the price: its hour
    or day in UTC, source and USD per BTC; gross_proceeds_usd is before the fee),
    flag rows already in the ledger (duplicate: the same type, accounts, BTC amount, source or purpose,
    a Buy's cost basis, and minute, or day for a date alone) or like one (possible_duplicate: the same amount
    within 48 hours, the warning says what differs), and simulate the result, Per-wallet FIFO
    (gain/loss, holding period, balances afterward). NOTHING is saved. Always call this and show the user the result
    before add_transactions. past_years: when the rows would change the figures of an earlier tax
    year, one the user may already have filed (null otherwise), what add_transactions will ask
    about: the years, the changes and its confirm; show it to the user too.
    At most 500 rows a call, and fewer dated before the ledger's
    latest entry (each recalculates the whole ledger; the error says how many): split a long
    list by date, oldest first, and preview and add each part before the next."""
    return await _call("POST", "/api/import/entries/preview", json={"rows": await _rows(transactions)})


@mcp.tool(annotations=ToolAnnotations(
    read_only_hint=False, destructive_hint=False, idempotent_hint=True, open_world_hint=False))
@with_version_notice
async def add_transactions(transactions: list[TransactionInput], confirm: Confirm = None) -> ToolResult:
    """Save transactions to the ledger, all-or-nothing. Only call after preview_transactions and
    the user's confirmation, with the previewed rows. Each created row's from_price says which
    values came from a price and its hour, source and USD per BTC. Duplicates are skipped (keep them in the
    list: dropping one can leave an identical row beside it skipped instead), unless the user
    says one is another transaction: then send that row with not_a_duplicate_of set to the
    matched_transaction_id the preview gave it (and each identical row beside it too, or send
    that row in a call of its own: a named row beside an identical one without it is refused). Rows
    previewed as possible_duplicate ARE saved, so drop any the user says is already recorded.
    Rows that would change the figures of an earlier tax year (the preview's past_years) aren't
    saved at first: the answer is saved: false with the years, the changes and a confirm. Show
    them to the user, and only if they say yes, call again with the same rows and confirm.
    The same row limits as preview_transactions."""
    added, asked = await _write("POST", "/api/import/entries/execute", confirm,
                                json={"rows": await _rows(transactions)})
    return _asks(asked, "add_transactions") if asked else added


@mcp.tool(annotations=ToolAnnotations(
    read_only_hint=False, destructive_hint=True, idempotent_hint=True, open_world_hint=False))
@with_version_notice
async def update_transaction(
    transaction_id: int,
    date: str | None = None,
    type: TxTypeName | None = None,
    amount: PositiveAmountValue | None = None,
    from_account: AccountName | None = None,
    to_account: AccountName | None = None,
    cost_basis_usd: UsdValue | None = None,
    proceeds_usd: UsdValue | None = None,
    fee_amount: AmountValue | None = None,
    fee_currency: Literal["BTC", "USD"] | None = None,
    source: DepositSource | None = None,
    purpose: WithdrawalPurpose | None = None,
    fmv_usd: UsdValue | None = None,
    fee_usd: UsdValue | None = None,
    broker_reporting: Literal["automatic", "none", "proceeds", "basis"] | None = None,
    acquired_at: str | None = None,
    chosen_coins: Annotated[list[ChosenCoinInput] | None, Field(
        description=CHOSEN_COINS + " Omitted: the coins chosen are kept while what leaves stays the same. [] sets "
                                   "it back to oldest first.")] = None,
    confirm: Confirm = None,
    confirm_move: Annotated[str | None, Field(description="confirm's older name, the same value: send confirm.")] = None,
) -> ToolResult:
    """Change fields of one existing transaction (only the fields you pass). The whole ledger is
    recalculated, so gains on later sales may change. Confirm with the user first.
    A change that would move the figures of an earlier tax year (one the user may already have
    filed) isn't saved at first: the answer is saved: false with the years, the changes and a
    confirm. Show them to the user, and only if they say yes, call again with the same arguments
    and confirm set to that confirm.
    date is read as add_transactions reads it: without a timezone, in the user's tax
    timezone (a bare date is midday there).
    Changing type or accounts requires passing type, from_account and to_account together.
    A type change keeps only the figures the new type takes too, so pass the new type's own:
    a Buy's cost_basis_usd (a bitcoin deposit's own is kept when you send none), the USD it cost,
    before the fee.
    broker_reporting (Sell / Spent withdrawal only) records what the user's Form 1099-DA or
    1099-B actually shows for that sale, which picks the Form 8949 box: "none" (not on a
    broker form), "proceeds" (basis not reported), "basis" (basis reported), or "automatic".
    A Spent withdrawal's network fee goes in the box it picks too.
    fee_usd sets a BTC fee's USD value (kept as given); without it a stored value is kept.
    An Income/Interest/Reward/Rebate deposit's value that came from the price is priced again
    (at the hour) when you change its amount, the time's hour or the account, or move it there
    from another source (a switch among those four keeps it; sending back the value it already
    has doesn't make it typed); a MyBTC, Gift or N/A deposit's cost made one of those sources
    (or Inherited), or an Inherited deposit's value made one of them and back, is valued from
    the price at the new source's moment, never the old figure kept: send cost_basis_usd only
    with the value the user states, and above 0; a Spent's proceeds that came from the price, when you change
    its amount or the time's hour, or send proceeds_usd 0 (a change of purpose makes them typed);
    a Gift/Donation/Lost withdrawal's, when you change its amount or the time's hour, and a blank
    one (or a Spent's $0 made a gift without fmv_usd) is filled from the price by any change.
    A Gift/Donation/Lost withdrawal has no proceeds: made a Spent without proceeds_usd, it is
    valued from the price as a new Spent is (one that was a Spent before keeps its proceeds).
    A value the user typed is kept, $0 included: send fmv_usd 0 only when they mean $0.
    An Inherited deposit's is priced at its date of death (acquired_at), and again when that
    changes.
    acquired_at (MyBTC/Gift deposit) sets the date the coins were originally acquired, kept as
    that date (a date and time stands for its date in the tax timezone); "none" clears it (the
    holding period then starts at the deposit). For an Inherited deposit it is the date of
    death, which it must keep.
    chosen_coins records the coins the user says they sent (see its description and the ledger
    guide). An edit that changes what leaves a transaction whose coins were chosen (its type,
    From account, amount or fee, or a To that makes it a move within the wallet) needs them again:
    without them the answer is saved: false, saying what to send. The answer is the transaction
    as list_transactions shows it, from_price and chosen_coins included."""
    if confirm and confirm_move and confirm != confirm_move:
        raise ToolError("Send one confirm: confirm_move is its older name.")
    confirm = confirm or confirm_move  # its name in 2.0's pre-releases, kept (#797)
    changes: dict[str, Any] = {}
    if date is not None:
        changes["timestamp"] = await _timestamp_from(date)
    # The list read afresh (once) before an id is sent
    from_id = None if from_account is None else (await _account(from_account, fresh=True))[0]
    to_id = None if to_account is None else (await _account(to_account, fresh=from_account is None))[0]
    fields = (
        ("type", type),
        ("from_account_id", from_id),
        ("to_account_id", to_id),
        ("amount", _text(amount)),
        ("cost_basis_usd", _text(cost_basis_usd)),
        ("fee_amount", _text(fee_amount)),
        ("fmv_usd", _text(fmv_usd)),
        ("fee_usd", _text(fee_usd)),
        ("proceeds_usd", _text(proceeds_usd)),
        ("fee_currency", fee_currency),
        ("source", source),
        ("purpose", purpose),
    )
    changes.update((key, value) for key, value in fields if value is not None)
    if broker_reporting is not None:
        changes["broker_reporting"] = None if broker_reporting == "automatic" else broker_reporting
    if acquired_at is not None:
        changes["acquired_at"] = None if acquired_at.strip().lower() == "none" else await _date_from(acquired_at)
    if chosen_coins:
        await _refused_before_2_0(CHOICE_NEEDS_2_0)
    if chosen_coins is not None:  # [] is oldest first, which the API takes as null
        changes["chosen_coins"] = [line.model_dump(mode="json") for line in chosen_coins] or None
    if not changes:
        raise ToolError("No changes given.")

    names = await _complete_for_server_rules(
        transaction_id,
        changes,
        proceeds_given=proceeds_usd is not None,
        accounts_fresh=from_account is not None or to_account is not None,
    )
    try:
        updated, asked = await _write("PUT", f"/api/transactions/{transaction_id}", confirm, json=changes)
    except ChooseAgain as again:
        return {"saved": False, "detail": again.detail, "to_go_on": TO_CHOOSE_AGAIN}
    return _asks(asked, "update_transaction") if asked else _compact(updated, names)


def _text(value: Decimal | None) -> str | None:
    """The number as it is written (1E-8 for a satoshi): written out, one
    far out of range such as 1E-999999 has a million digits. BitcoinTX
    reads either."""
    return None if value is None else str(value)


async def _price_query(date: str) -> dict[str, str]:
    """A date alone asks for that UTC day's price; a date and time, read as
    add_transactions reads it (the tax timezone unless an offset is given),
    for the price of its moment."""
    parsed = _parse_date_text(date.strip())
    if parsed is None:
        raise ToolError(f"Invalid date '{date}'.")
    _one_reading("Date", date.strip(), parsed)
    if parsed[1]:
        return {"date": parsed[0].date().isoformat()}
    zone = await _tax_zone()
    _one_moment(date.strip(), parsed, zone)
    return {"at": _in_utc(parsed, zone, time(12)).isoformat()}


async def _timestamp_from(date: str, what: str = "Date", days_apart: bool = False) -> str:
    """The date as add_transactions reads it, in whole seconds, and refused
    as add_transactions refuses it (#1034, #1056)."""
    parsed = _parse_date_text(date.strip())
    if parsed is None:
        raise ToolError(f"Invalid date '{date}'.")
    _one_reading(what, date.strip(), parsed)
    zone = await _tax_zone()
    _one_moment(date.strip(), parsed, zone, days_apart)
    subject = "The date" if what == "Date" else what  # OUT_OF_RANGE begins "The date is", TWO_WAYS "Date '…'"
    return _in_utc(parsed, zone, time(12), subject).replace(microsecond=0).isoformat()


async def _date_from(date: str) -> str:
    """A date originally acquired (or of death), which BitcoinTX keeps as a date (#185): a date
    alone is sent as it is, never moved by a timezone; a date and time as add_transactions
    reads it (BitcoinTX takes its date in the tax timezone)."""
    parsed = _parse_date_text(date.strip())
    if parsed is None:
        raise ToolError(f"Invalid date '{date}'.")
    _one_reading("acquired_at", date.strip(), parsed)
    return parsed[0].date().isoformat() if parsed[1] else await _timestamp_from(date, "acquired_at", days_apart=True)


async def _complete_for_server_rules(
    transaction_id: int,
    changes: dict[str, Any],
    proceeds_given: bool,
    accounts_fresh: bool = False,
) -> AccountNames:
    """
    The server checks the type rules on the type and both accounts together:
    the ones not changed come from the transaction. A Sell keeps its gross
    proceeds, so recalculation doesn't subtract the USD fee again. A BTC
    deposit without a source is refused here too (#1200). Returns the
    account names read before the write.
    """
    type_fields = ("type", "from_account_id", "to_account_id")
    changes_type = any(k in changes for k in type_fields)
    needs_source_check = "source" not in changes
    if not (proceeds_given or changes_type or needs_source_check):
        return await _account_names()
    current = await _call("GET", f"/api/transactions/{transaction_id}")
    if changes_type:
        for key in type_fields:
            changes.setdefault(key, current[key])
    if proceeds_given and changes.get("type", current["type"]) == "Sell":
        changes["gross_proceeds_usd"] = changes["proceeds_usd"]
    effective_type = changes.get("type", current["type"])
    names = await _account_names(fresh=not accounts_fresh and needs_source_check and effective_type == "Deposit")
    if needs_source_check:
        _check_update_btc_deposit_source(current, changes, names)
    return names


def _check_update_btc_deposit_source(current: dict[str, Any], changes: dict[str, Any], names: AccountNames) -> None:
    """Refuse an update that leaves a BTC deposit without an explicit source.
    An existing BTC deposit keeps its stored source; converting a non-BTC
    deposit or other type into a BTC deposit requires `source` in `changes`."""
    effective_type = changes.get("type", current["type"])
    effective_to = changes.get("to_account_id", current.get("to_account_id"))
    current_to = current.get("to_account_id")
    was_btc_deposit = current.get("type") == "Deposit" and current_to is not None and names.is_btc(current_to)
    effective_source = current.get("source") if was_btc_deposit else None
    _require_btc_deposit_source(effective_type, effective_to, effective_source, names)


@mcp.tool(annotations=READ_ONLY)
@with_version_notice
async def get_coins_moved(transaction_id: int) -> ToolResult:
    """The coins a saved Transfer, Sell or BTC Withdrawal takes, as BitcoinTX works them out:
    each piece's date acquired, BTC, cost and whether it was inherited, in the order taken,
    and the BTC its network fee disposes of. A sale's or a spend's pieces also give
    proceeds_usd, gain_usd and term (LONG or SHORT), as Form 8949 prints them; a gift's,
    donation's or lost coins' give the term only. A BTC network fee is a disposal of its own,
    on Form 8949 apart (taxable even for a gift), never among the pieces. Without a choice,
    the From account's oldest coins first; with one (chosen_coins), the coins chosen. Leaving
    a wallet (not a move within it), held: the coins it held then (each purchase or deposit, acquired_in: the
    account it was bought or deposited into, not where its coins are now; its date acquired, BTC, cost, term,
    and oldest_first: what the oldest coins first would take of it), never a menu
    to offer (see the ledger guide). dated_today is for BitcoinTX's own form: ignore it. Any
    other transaction is refused. Worked out on a copy of the ledger: nothing is saved. Use it
    to show the user which coins a transaction took before they change it. On a very large
    ledger it can answer coins null, with BitcoinTX's reason in detail: try once more."""
    await _refused_before_2_0(COINS_MOVED_NEEDS_2_0)
    return await _call("POST", f"/api/transactions/{transaction_id}/coins-moved", json={})


@mcp.tool(annotations=ToolAnnotations(
    read_only_hint=False, destructive_hint=True, idempotent_hint=True, open_world_hint=False))
@with_version_notice
async def delete_transaction(transaction_id: int, confirm: Confirm = None) -> ToolResult:
    """Permanently delete one transaction. The ledger is
    recalculated afterward. Confirm with the user first and tell them what you're deleting.
    A deletion that would change the figures of an earlier tax year isn't made at first: the
    answer is saved: false with the years, the changes and a confirm. Show them to the user,
    and only if they say yes, call again with confirm."""
    current = await _call("GET", f"/api/transactions/{transaction_id}")
    names = await _account_names()  # before the write, as update_transaction's
    _, asked = await _write("DELETE", f"/api/transactions/{transaction_id}", confirm)
    return _asks(asked, "delete_transaction") if asked else {"deleted": _compact(current, names)}


@mcp.tool(annotations=ToolAnnotations(
    read_only_hint=False, destructive_hint=False, idempotent_hint=True, open_world_hint=True))
@with_version_notice
async def recalculate_ledger(confirm: Confirm = None) -> ToolResult:
    """Rebuild all cost-basis lots, disposals and gains from the recorded transactions.
    Run it only when the user asks (after an upgrade, review_ledger shows first what it
    would change). Transactions themselves are not changed. When it would change the figures
    of an earlier tax year (rules fixed since rows were saved), it doesn't run at first: the
    answer is saved: false with the years, what changes (pending) and a confirm. Show them to
    the user, and only if they say yes, call again with confirm."""
    done, asked = await _write("POST", "/api/transactions/recalculate", confirm)
    return _asks(asked, "recalculate_ledger") if asked else done


@mcp.tool(annotations=ToolAnnotations(
    read_only_hint=False, destructive_hint=False, idempotent_hint=False, open_world_hint=False))
@with_version_notice
async def backup_ledger() -> ToolResult:
    """Save a copy of the whole BitcoinTX database next to it on the user's server (in its
    backups folder), as a safety net. Offer it before a large import or before deleting or
    changing many entries. BitcoinTX keeps the newest 3 copies (and for a week the oldest and
    the first copy of each day it made before you changed anything that day, and for a day the
    first copy of each hour it made before a change) and makes at most
    one a minute; only the file name comes back. Restoring a copy is done by the user, not by
    you."""
    return await _call("POST", "/api/backup/ai-copy")


def main() -> None:
    mcp.run()


if __name__ == "__main__":
    main()
