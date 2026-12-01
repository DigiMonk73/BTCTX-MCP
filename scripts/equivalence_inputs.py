"""
The inputs scripts/equivalence_check.py feeds BitcoinTX: extra entries for
the MCP tools and the entry import, and bad inputs (one per validation
rule, as far as a rule shows from outside) so every error message is in the
snapshot. The ledgers themselves come from the tests (golden, random) and
testdata/reference_ledger.json (through scripts/seed_ledger.py).
"""

BANK, WALLET, EXCH_USD, EXCH_BTC, EXTERNAL = 1, 2, 3, 4, 99

# Every tax timezone a snapshot's ledger has: the golden ledger's (and the bad
# inputs'), and the random ledgers' in turn, UTC among them for the reference
# ledger. A report holds today's date in its ledger's zone, so
# equivalence_check.py reuses a snapshot only while today's date is the same in
# every one of them (#630).
GOLDEN_ZONE = "America/New_York"
RANDOM_ZONES = ("UTC", "America/Chicago", "Asia/Tokyo")
ZONES = (GOLDEN_ZONE, *RANDOM_ZONES)

# A ledger whose wallet chooses its coins (#711, from C3 on: plan 8.4), so
# every later step proves it moves no chosen figure either. Its rows are
# entered in order on a fresh database, so a choice names an earlier row by
# its place (ids 1, 2, 3…). Compared against a build that takes choices
# (C2a's merge, dc2cab07, or later): an older one refuses them.
CHOSEN_LEDGER = [
    # 1, 2: Wallet's two purchases (2017's coins, and 2025's at $90,000 a BTC)
    dict(type="Deposit", timestamp="2023-01-10T12:00:00Z", from_account_id=EXTERNAL, to_account_id=WALLET,
         amount="0.3", fee_amount="0", fee_currency="BTC", source="MyBTC", cost_basis_usd="300",
         acquired_at="2017-03-01"),
    dict(type="Deposit", timestamp="2025-01-15T12:00:00Z", from_account_id=EXTERNAL, to_account_id=WALLET,
         amount="0.5", fee_amount="0", fee_currency="BTC", source="MyBTC", cost_basis_usd="45000"),
    # 3, 4: a Buy on the exchange, part of it moved to Wallet
    dict(type="Buy", timestamp="2025-02-01T12:00:00Z", from_account_id=BANK, to_account_id=EXCH_BTC,
         amount="1", cost_basis_usd="100000", fee_amount="0", fee_currency="USD"),
    dict(type="Transfer", timestamp="2025-02-10T12:00:00Z", from_account_id=EXCH_BTC, to_account_id=WALLET,
         amount="0.3", fee_amount="0", fee_currency="BTC"),
    # 5: a Spent choosing 2025's coins, its fee among them
    dict(type="Withdrawal", timestamp="2025-06-01T12:00:00Z", from_account_id=WALLET, to_account_id=EXTERNAL,
         amount="0.1", fee_amount="0.0001", fee_currency="BTC", fee_usd="5.00", purpose="Spent",
         proceeds_usd="10000", chosen_coins=[{"acquired_txn_id": 2, "btc": "0.1001"}]),
    # 6: the Buy's coins chosen back to the exchange, then sold there oldest first
    dict(type="Transfer", timestamp="2025-07-01T12:00:00Z", from_account_id=WALLET, to_account_id=EXCH_BTC,
         amount="0.2001", fee_amount="0.0001", fee_currency="BTC", fee_usd="6.00",
         chosen_coins=[{"acquired_txn_id": 3, "btc": "0.2001"}]),
    # 7: a Gift choosing across two purchases, both terms
    dict(type="Withdrawal", timestamp="2025-08-01T12:00:00Z", from_account_id=WALLET, to_account_id=EXTERNAL,
         amount="0.05", fee_amount="0", fee_currency="BTC", purpose="Gift", fmv_usd="4000",
         chosen_coins=[{"acquired_txn_id": 1, "btc": "0.03"}, {"acquired_txn_id": 2, "btc": "0.02"}]),
    dict(type="Sell", timestamp="2025-09-01T12:00:00Z", from_account_id=EXCH_BTC, to_account_id=EXCH_USD,
         amount="0.9", gross_proceeds_usd="99000", fee_amount="0", fee_currency="USD"),
]

# Valid API payloads after the golden ledger's last transaction; the base for
# the invalid ones.
API_PAYLOADS = {
    "buy": dict(type="Buy", timestamp="2025-07-01T15:00:00Z", from_account_id=BANK, to_account_id=EXCH_BTC,
                amount="0.01", cost_basis_usd="1000", fee_amount="1", fee_currency="USD"),
    "sell": dict(type="Sell", timestamp="2025-07-02T15:00:00Z", from_account_id=EXCH_BTC,
                 to_account_id=EXCH_USD, amount="0.01", gross_proceeds_usd="1200", fee_amount="1",
                 fee_currency="USD"),
    "deposit_income": dict(type="Deposit", timestamp="2025-07-03T15:00:00Z", from_account_id=EXTERNAL,
                           to_account_id=WALLET, amount="0.001", fee_amount="0", fee_currency="BTC",
                           source="Income"),
    "deposit_gift": dict(type="Deposit", timestamp="2025-07-04T15:00:00Z", from_account_id=EXTERNAL,
                         to_account_id=WALLET, amount="0.001", cost_basis_usd="50", fee_amount="0",
                         fee_currency="BTC", source="Gift"),
    "deposit_usd": dict(type="Deposit", timestamp="2025-07-05T15:00:00Z", from_account_id=EXTERNAL,
                        to_account_id=BANK, amount="500", fee_amount="0", fee_currency="USD", source="N/A"),
    "withdrawal_spent": dict(type="Withdrawal", timestamp="2025-07-06T15:00:00Z", from_account_id=WALLET,
                             to_account_id=EXTERNAL, amount="0.001", proceeds_usd="60", fee_amount="0.00001",
                             fee_currency="BTC", purpose="Spent"),
    "withdrawal_gift": dict(type="Withdrawal", timestamp="2025-07-07T15:00:00Z", from_account_id=WALLET,
                            to_account_id=EXTERNAL, amount="0.001", fmv_usd="70", fee_amount="0",
                            fee_currency="BTC", purpose="Gift"),
    "withdrawal_usd": dict(type="Withdrawal", timestamp="2025-07-08T15:00:00Z", from_account_id=BANK,
                           to_account_id=EXTERNAL, amount="100", fee_amount="0", fee_currency="USD"),
    "transfer": dict(type="Transfer", timestamp="2025-07-09T15:00:00Z", from_account_id=EXCH_BTC,
                     to_account_id=WALLET, amount="0.01", fee_amount="0.0001", fee_currency="BTC"),
    "transfer_usd": dict(type="Transfer", timestamp="2025-07-10T15:00:00Z", from_account_id=BANK,
                         to_account_id=EXCH_USD, amount="100", fee_amount="0", fee_currency="USD"),
    # #122: a rebate (valued at receipt, not income) and own coins with a date originally acquired
    "deposit_rebate": dict(type="Deposit", timestamp="2025-07-11T15:00:00Z", from_account_id=EXTERNAL,
                           to_account_id=WALLET, amount="0.0005", cost_basis_usd="60", fee_amount="0",
                           fee_currency="BTC", source="Rebate"),
    "deposit_mybtc_dated": dict(type="Deposit", timestamp="2025-07-12T15:00:00Z", from_account_id=EXTERNAL,
                                to_account_id=WALLET, amount="0.001", cost_basis_usd="50", fee_amount="0",
                                fee_currency="BTC", source="MyBTC", acquired_at="2020-01-01T12:00:00Z"),
}

ACCOUNT_IDS = (BANK, WALLET, EXCH_USD, EXCH_BTC, 5, 6, EXTERNAL, 7)

# (field, value) changes applied to each payload, for create (POST) and edit
# (PUT). None removes the field.
API_CHANGES = (
    [("amount", v) for v in ("0", "-1", "abc", "1.123456789", None, "1000000")]
    + [("timestamp", v) for v in ("2099-01-01T00:00:00Z", "yesterday", None, "2025-07-01")]
    + [("from_account_id", v) for v in ACCOUNT_IDS]
    + [("to_account_id", v) for v in ACCOUNT_IDS]
    + [("type", v) for v in ("Buy", "Sell", "Deposit", "Withdrawal", "Transfer", "Swap")]
    + [("fee_amount", v) for v in ("-1", "abc", "0.5", None)]
    + [("fee_currency", v) for v in ("EUR", "BTC", "USD", None)]
    + [("cost_basis_usd", v) for v in ("-1", "0", "abc", "100", None)]
    + [("proceeds_usd", v) for v in ("-1", "100")]
    + [("gross_proceeds_usd", v) for v in ("-1", "100")]
    + [("source", v) for v in ("Income", "Gift", "MyBTC", "Interest", "Reward", "Rebate", "N/A", "Stolen", None)]
    + [("purpose", v) for v in ("Spent", "Gift", "Donation", "Lost", "Stolen", None)]
    + [("broker_reporting", v) for v in ("none", "proceeds", "basis", "automatic", "weird")]
    + [("fmv_usd", v) for v in ("-1", "50")]
    + [("fee_usd", v) for v in ("-1", "5")]
    + [("acquired_at", v) for v in ("2020-01-01T12:00:00Z", "2099-01-01T00:00:00Z", "abc", None)]
)

CSV_COLUMNS = (
    "date", "type", "amount", "from_account", "to_account", "cost_basis_usd", "proceeds_usd",
    "fee_amount", "fee_currency", "source", "purpose", "notes", "fee_usd", "fmv_usd",
    "broker_reporting", "fee_usd_typed", "acquired_at",
)

# CSV rows that import on an empty ledger, in order.
CSV_BASE_ROWS = {
    "deposit_usd": {"date": "2024-01-01T10:00:00Z", "type": "Deposit", "amount": "20000",
                    "from_account": "External", "to_account": "Bank"},
    "buy": {"date": "2024-01-02T10:00:00Z", "type": "Buy", "amount": "0.1", "from_account": "Bank",
            "to_account": "Exchange BTC", "cost_basis_usd": "4000", "fee_amount": "10", "fee_currency": "USD"},
    "deposit_income": {"date": "2024-01-03T10:00:00Z", "type": "Deposit", "amount": "0.01",
                       "from_account": "External", "to_account": "Wallet", "source": "Income"},
    "deposit_rebate": {"date": "2024-01-03T11:00:00Z", "type": "Deposit", "amount": "0.001",
                       "from_account": "External", "to_account": "Wallet", "source": "Rebate",
                       "cost_basis_usd": "40"},
    "deposit_mybtc_dated": {"date": "2024-01-03T12:00:00Z", "type": "Deposit", "amount": "0.02",
                            "from_account": "External", "to_account": "Wallet", "source": "MyBTC",
                            "cost_basis_usd": "300", "acquired_at": "2019-05-01"},
    "transfer": {"date": "2024-01-04T10:00:00Z", "type": "Transfer", "amount": "0.05",
                 "from_account": "Exchange BTC", "to_account": "Wallet", "fee_amount": "0.0001",
                 "fee_currency": "BTC", "fee_usd": "4.20", "fee_usd_typed": "yes"},
    "sell": {"date": "2024-01-05T10:00:00Z", "type": "Sell", "amount": "0.02", "from_account": "Exchange BTC",
             "to_account": "Exchange USD", "proceeds_usd": "900", "fee_amount": "2", "fee_currency": "USD",
             "broker_reporting": "basis"},
    "withdrawal_gift": {"date": "2024-01-06T10:00:00Z", "type": "Withdrawal", "amount": "0.01",
                        "from_account": "Wallet", "to_account": "External", "purpose": "Gift", "fmv_usd": "450"},
    "withdrawal_spent": {"date": "2024-01-07T10:00:00Z", "type": "Withdrawal", "amount": "0.01",
                         "from_account": "Wallet", "to_account": "External", "purpose": "Spent",
                         "proceeds_usd": "450", "fee_amount": "0.00001", "fee_currency": "BTC"},
}

_NUMBERS = ("", "abc", "-1", "0", "1.123456789", "1,000", "1e3")
_ACCOUNTS = ("", "bank", "WALLET", "Exchange USD", "exchange btc", "External", "Nowhere")

# Values tried in each column of each base row.
CSV_CHANGES = {
    "date": ("", "abc", "2099-01-01T00:00:00Z", "2024-13-45", "01/15/2024", "05/03/2024", "2024-01-15",
             "2024-01-15T10:00:00", "2024-01-15 10:00:00", "2024-01-15T10:00:00+09:00"),
    "type": ("", "buy", "SELL", "Swap", "Deposit", "Withdrawal", "Transfer"),
    "amount": _NUMBERS,
    "from_account": _ACCOUNTS,
    "to_account": _ACCOUNTS,
    "cost_basis_usd": _NUMBERS,
    "proceeds_usd": _NUMBERS,
    "fee_amount": _NUMBERS,
    "fee_currency": ("", "usd", "BTC", "EUR"),
    "source": ("", "income", "Gift", "MyBTC", "Interest", "Reward", "Rebate", "rebate", "N/A", "Stolen"),
    "purpose": ("", "spent", "Gift", "Donation", "Lost", "Stolen"),
    "notes": ("", "=1+1", "a note"),
    "fee_usd": _NUMBERS,
    "fmv_usd": _NUMBERS,
    "broker_reporting": ("", "none", "Proceeds", "basis", "automatic", "weird"),
    "fee_usd_typed": ("", "yes", "no", "maybe"),
    "acquired_at": ("", "abc", "2019-05-01", "2099-01-01T00:00:00Z"),
}

# Whole files with a bad shape.
CSV_BAD_FILES = {
    "empty": "",
    "header_only": "date,type,amount,from_account,to_account\n",
    "missing_column": "date,type,amount,from_account\n2024-01-01T10:00:00Z,Deposit,1,External\n",
    "extra_column": "date,type,amount,from_account,to_account,colour\n"
                    "2024-01-01T10:00:00Z,Deposit,100,External,Bank,red\n",
    "semicolons": "date;type;amount;from_account;to_account\n2024-01-01T10:00:00Z;Deposit;100;External;Bank\n",
    "bom": "﻿date,type,amount,from_account,to_account\n2024-01-01T10:00:00Z,Deposit,100,External,Bank\n",
    "sell_before_buy": "date,type,amount,from_account,to_account,cost_basis_usd,proceeds_usd\n"
                       "2024-01-01T10:00:00Z,Sell,0.1,Exchange BTC,Exchange USD,,500\n"
                       "2024-01-01T10:00:00Z,Buy,0.1,Exchange USD,Exchange BTC,400,\n",
    "column_twice": "date,type,amount,from_account,to_account,amount\n"
                    "2024-01-01T10:00:00Z,Deposit,100,External,Bank,200\n",
    "blank_row": "date,type,amount,from_account,to_account\n2024-01-01T10:00:00Z,Deposit,100,External,Bank\n"
                 ",,,,\n2024-01-02T10:00:00Z,Deposit,100,External,Bank\n",
    "not_utf8": b"date,type,amount,from_account,to_account\n2024-01-01,Deposit,1,External,Bank\xff\n",
}

# River rows with a problem each, after the tests' synthetic rows.
RIVER_BAD_ROWS = (
    "not-a-date,25.00,USD,0.00030000,BTC,,,Buy",
    "2026-01-05 12:00:00,abc,USD,0.00030000,BTC,,,Buy",
    "2026-01-05 12:00:00,25.00,EUR,0.00030000,BTC,,,Buy",
    "2026-01-05 12:00:00,25.00,USD,0.00030000,BTC,,,Swap",
    "2026-01-05 12:00:00,,,,,,,",
)

# Exchange files whose header names a column twice (#1033), each with the
# preview's form: one the mapping reads (the owner's own mapping, River's
# file, Kraken's ledger), and one it doesn't, which reads as before.
_OWN_MAPPING = ('{"name": "Example Exchange", "kinds": {"Bought": "buy"}, "columns": '
                '{"date": "When", "kind": "Type", "btc": "Coins", "usd": "Dollars", "fee": "Charge"}}')
_RIVER_HEADER = "Date,Sent Amount,Sent Currency,Received Amount,Received Currency,Fee Amount,Fee Currency,Tag"
_KRAKEN_HEADER = '"txid","refid","time","type","subtype","aclass","asset","wallet","amount","fee","balance"'
_KRAKEN_LINE = '"L1","R1","2025-01-06 15:30:00","deposit","","currency","XXBT","spot / main",0.0010000000,0,0.001'
EXCHANGE_BAD_FILES = {
    "own_read_column_twice": ({"mapping": _OWN_MAPPING},
                              "When,Type,Coins,Dollars,Charge,Coins\n"
                              "2025-01-06 15:30:00,Bought,0.001,100.00,1.00,0.002\n"),
    "own_unread_column_twice": ({"mapping": _OWN_MAPPING},
                                "When,Type,Coins,Dollars,Charge,My note,My note\n"
                                "2025-01-06 15:30:00,Bought,0.001,100.00,1.00,a,b\n"),
    "river_column_twice": ({"mapping_id": "river"},
                           f"{_RIVER_HEADER},Received Amount\n"
                           "2024-01-01 10:00:00,100.00,USD,0.0025,BTC,,,Buy,0.0050\n"),
    "kraken_column_twice": ({"mapping_id": "kraken"},
                            f'{_KRAKEN_HEADER},"amount"\n{_KRAKEN_LINE},0.0020000000\n'),
}

# Entries as the MCP connector sends them (accounts by name).
ENTRY_BASE_ROWS = [
    {"date": "2025-07-01", "type": "Buy", "amount": "0.01", "from_account": "Bank",
     "to_account": "Exchange BTC", "cost_basis_usd": "1000", "fee_amount": "1", "fee_currency": "USD"},
    {"date": "2025-07-02T09:30:00", "type": "Deposit", "amount": "0.001", "from_account": "External",
     "to_account": "Wallet", "source": "Interest"},
    {"date": "2025-07-03T15:00:00Z", "type": "Withdrawal", "amount": "0.001", "from_account": "Wallet",
     "to_account": "External", "purpose": "Spent", "fee_amount": "0.00001", "fee_currency": "BTC"},
    {"date": "2025-07-04T15:00:00Z", "type": "Sell", "amount": "0.005", "from_account": "Exchange BTC",
     "to_account": "Exchange USD", "proceeds_usd": "600", "fee_amount": "1", "fee_currency": "USD"},
    {"date": "2025-07-05T15:00:00Z", "type": "Transfer", "amount": "0.005", "from_account": "Exchange BTC",
     "to_account": "Wallet", "fee_amount": "0.0001", "fee_currency": "BTC"},
]

ENTRY_CHANGES = (
    [("date", v) for v in ("", "yesterday", "2099-01-01", "07/01/2025", "2025-07-01T25:00:00")]
    # #1034: a time the clocks of New York and Chicago repeat or skip (none in UTC or Tokyo), with
    # its offset, and dates with slashes that read one way and two (07/01/2025, above, reads two)
    + [("date", v) for v in ("2024-11-03 01:30:00", "2024-03-10T02:30:00", "2024-11-03T01:30:00-05:00",
                             "07/13/2025")]
    + [("acquired_at", v) for v in ("05/03/2021", "2021-05-03")]
    + [("type", v) for v in ("buy", "Swap")]
    + [("amount", v) for v in ("0", "-1", "100")]
    + [("from_account", v) for v in ("bank", "Nowhere", "External")]
    + [("to_account", v) for v in ("wallet", "Nowhere", "External")]
    + [("cost_basis_usd", v) for v in ("-1", "0")]
    + [("proceeds_usd", v) for v in ("-1", "0")]
    + [("fee_currency", v) for v in ("EUR", "BTC")]
    + [("source", v) for v in ("Gift", "Stolen")]
    + [("purpose", v) for v in ("Gift", "Stolen")]
)

# A deposit of the user's own coins with each date originally acquired (#1034): none of the
# base rows above takes one, so on them a date originally acquired only ever meets a refusal.
# Slashes that read two ways and one way; year first; a time New York's and Chicago's clocks skip,
# whose two readings are one day (read); and a time only Havana's clocks, not this check's zones,
# would make two days.
ENTRY_ACQUIRED_ROW = {"date": "2025-07-06T15:00:00Z", "type": "Deposit", "amount": "0.002", "from_account": "External",
                      "to_account": "Wallet", "source": "MyBTC", "cost_basis_usd": "100"}
ENTRY_ACQUIRED = ("05/03/2021", "05/13/2021", "2021-05-03", "2021-03-14T02:30:00", "2021-03-14 00:30:00")

# An inheritance left without a value (#1042), previewed as the AI's row, with hourly prices
# stored first: the hour of noon on 28 February 2025 in each of this check's tax timezones
# (New York, UTC, Chicago, Tokyo), a different price each, and no hour for 5 March. Before, both
# took their date of death's 00:00 UTC day price; now the first takes its own timezone's noon,
# and the second the day's price still.
INHERITED_ROW = {"date": "2025-07-06T15:00:00Z", "type": "Deposit", "amount": "0.5", "from_account": "External",
                 "to_account": "Wallet", "source": "Inherited"}
INHERITED_DEATHS = ("2025-02-28", "2025-03-05")
INHERITED_NOON_HOURS = {"2025-02-28T17:00:00+00:00": "84000.00", "2025-02-28T12:00:00+00:00": "82000.00",
                        "2025-02-28T18:00:00+00:00": "85000.00", "2025-02-28T03:00:00+00:00": "81000.00"}

# MCP list_transactions filters.
MCP_LIST_FILTERS = (
    {},
    {"type": "Sell"},
    {"account": "Wallet"},
    {"start_date": "2024-01-01", "end_date": "2024-12-31"},
    {"limit": 3},
)
