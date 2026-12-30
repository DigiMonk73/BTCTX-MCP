"""
#1208: scripts/independent_figures.py must format an empty year-end holding
cost total as "0.00" (matching the app's report total) rather than "0", so
comparing a ledger on a tax year that ends with 0 BTC held does not trigger
a false alarm.

All fixture transactions are synthetic.
"""

import importlib.util
from pathlib import Path

from sqlalchemy.orm import Session

from backend.tests.independent_calc import independent_figures, ledger_tx

independent = independent_figures()

REF_SCRIPT = Path(__file__).resolve().parents[2] / "scripts" / "reference_figures.py"
_spec = importlib.util.spec_from_file_location("reference_figures_1208", REF_SCRIPT)
reference_figures = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(reference_figures)

BANK, WALLET, EXCHANGE_USD, EXCHANGE_BTC, EXTERNAL = 1, 2, 3, 4, 99


def test_empty_ledger_formats_year_end_total_to_cents():
    figures = independent.year_figures(independent.replay([]), 2024)
    assert figures["end_of_year_holdings"] == []
    assert figures["end_of_year_total"] == {"quantity": "0.00000000", "cost": "0.00"}


def test_year_before_first_purchase_and_sold_out_year_format_cost_as_0_00():
    txs = [
        ledger_tx("Deposit", "2024-01-10T12:00:00Z", EXTERNAL, EXCHANGE_USD, "40000.00"),
        ledger_tx("Buy", "2024-02-01T12:00:00Z", EXCHANGE_USD, EXCHANGE_BTC, "1.00000000",
                  cost_basis_usd="40000.00"),
        ledger_tx("Sell", "2024-06-01T12:00:00Z", EXCHANGE_BTC, EXCHANGE_USD, "1.00000000",
                  gross_proceeds_usd="50000.00"),
    ]
    ledger = independent.replay(txs)
    for year in (2023, 2024, 2025):
        figures = independent.year_figures(ledger, year)
        assert figures["end_of_year_holdings"] == []
        assert figures["end_of_year_total"] == {"quantity": "0.00000000", "cost": "0.00"}


def test_non_empty_and_zero_cost_holdings_totals_stay_exact():
    held = independent.replay([
        ledger_tx("Buy", "2024-02-01T12:00:00Z", BANK, EXCHANGE_BTC, "0.10000000", cost_basis_usd="100.25"),
        ledger_tx("Buy", "2024-03-01T12:00:00Z", BANK, EXCHANGE_BTC, "0.20000000", cost_basis_usd="200.50"),
    ])
    assert independent.year_figures(held, 2023)["end_of_year_total"] == {"quantity": "0.00000000", "cost": "0.00"}
    assert independent.year_figures(held, 2024)["end_of_year_total"] == {"quantity": "0.30000000", "cost": "300.75"}

    zero_basis = independent.replay([
        ledger_tx("Deposit", "2024-02-01T12:00:00Z", EXTERNAL, WALLET, "0.10000000",
                  source="MyBTC", cost_basis_usd="0.00"),
    ])
    assert independent.year_figures(zero_basis, 2024)["end_of_year_total"] == {
        "quantity": "0.10000000", "cost": "0.00",
    }


def _record(client, **payload):
    r = client.post("/api/transactions", json=payload)
    assert r.status_code in (200, 201), r.text


def test_independent_agrees_with_app_on_years_ending_with_zero_btc(emptied_ledger, test_engine):
    """End-to-end against a real temp database: a year before the first BTC buy,
    a year holding BTC, a year that sells every sat, and the year after."""
    _record(
        emptied_ledger,
        type="Deposit",
        timestamp="2024-01-10T12:00:00Z",
        from_account_id=EXTERNAL,
        to_account_id=EXCHANGE_USD,
        amount="40000.00",
    )
    _record(
        emptied_ledger,
        type="Buy",
        timestamp="2024-02-01T12:00:00Z",
        from_account_id=EXCHANGE_USD,
        to_account_id=EXCHANGE_BTC,
        amount="1.00000000",
        cost_basis_usd="40000.00",
    )
    hold_txs = [
        ledger_tx("Deposit", "2024-01-10T12:00:00Z", EXTERNAL, EXCHANGE_USD, "40000.00"),
        ledger_tx("Buy", "2024-02-01T12:00:00Z", EXCHANGE_USD, EXCHANGE_BTC, "1.00000000",
                  cost_basis_usd="40000.00"),
    ]
    with Session(test_engine) as db:
        app_hold = reference_figures.figures(db)["years"]
    hold_ledger = independent.replay(hold_txs)

    # 2023 ends with 0 BTC; 2024 holds 1.0 BTC.
    assert independent.differences(independent.year_figures(hold_ledger, 2023), app_hold["2023"]) == []
    assert independent.differences(independent.year_figures(hold_ledger, 2024), app_hold["2024"]) == []

    # Sell the full 1.0 BTC in 2024 so 2023, 2024, and 2025 all end with 0 BTC.
    _record(
        emptied_ledger,
        type="Sell",
        timestamp="2024-06-01T12:00:00Z",
        from_account_id=EXCHANGE_BTC,
        to_account_id=EXCHANGE_USD,
        amount="1.00000000",
        gross_proceeds_usd="50000.00",
    )
    sold_txs = [
        *hold_txs,
        ledger_tx("Sell", "2024-06-01T12:00:00Z", EXCHANGE_BTC, EXCHANGE_USD, "1.00000000",
                  gross_proceeds_usd="50000.00"),
    ]
    with Session(test_engine) as db:
        app_sold = reference_figures.figures(db)["years"]
    sold_ledger = independent.replay(sold_txs)

    for year in (2023, 2024, 2025):
        assert independent.differences(independent.year_figures(sold_ledger, year), app_sold[str(year)]) == []

    # Guard: a genuine mismatch on an empty year's total cost is still reported.
    tampered = {
        **app_sold["2023"],
        "report": {
            **app_sold["2023"]["report"],
            "end_of_year_balances": [
                {**app_sold["2023"]["report"]["end_of_year_balances"][0], "cost": 1.0},
            ],
        },
    }
    diffs = independent.differences(independent.year_figures(sold_ledger, 2023), tampered)
    assert len(diffs) == 1
    assert "year-end total" in diffs[0]
    assert "'cost': '0.00'" in diffs[0]
    assert "'cost': '1.00'" in diffs[0]
