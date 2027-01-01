// @vitest-environment jsdom
// Portfolio Overview's BTC Value (USD) row (#1196): directly under Total BTC,
// showing total BTC times the live price, and while loading or without a live
// price showing the same words as Unrealized Gains/Losses, also when Total BTC
// is zero.
import "../../test/setup";
import { render, screen } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it } from "vitest";
import type { LivePrice } from "../../utils/dashboard";
import PortfolioOverview from "./PortfolioOverview";

const balance = (
  account_id: number, name: string, kind: AccountBalance["kind"], currency: string, value: string,
  cost_basis: number | null, extra: Partial<Pick<AccountBalance, "exchange_id" | "exchange" | "hidden">> = {},
): AccountBalance => ({
  account_id, name, kind, currency, balance: value, exchange_id: null, exchange: null,
  hidden: false, cost_basis, ...extra,
});

const EXCHANGE = { exchange_id: 1, exchange: "Exchange" };
const KRAKEN = { exchange_id: 2, exchange: "Kraken" };

const EMPTY_LEDGER: AccountBalance[] = [
  balance(1, "Bank", "bank", "USD", "0.00", null),
  balance(2, "Wallet", "wallet", "BTC", "0.00000000", 0),
  balance(3, "Exchange USD", "exchange", "USD", "0.00", null, EXCHANGE),
  balance(4, "Exchange BTC", "exchange", "BTC", "0.00000000", 0, EXCHANGE),
  balance(5, "BTC Fees", "fee", "BTC", "0.00000000", null),
  balance(6, "USD Fees", "fee", "USD", "0.00", null),
];

const HELD_ACCOUNTS: AccountBalance[] = [
  balance(1, "Bank", "bank", "USD", "1500.25", null),
  balance(2, "Wallet", "wallet", "BTC", "0.50000000", 10000),
  balance(3, "Exchange USD", "exchange", "USD", "20.00", null, EXCHANGE),
  balance(4, "Exchange BTC", "exchange", "BTC", "0.25000000", 5000, EXCHANGE),
  balance(100, "Coldcard", "wallet", "BTC", "0.10000000", 2000),
  balance(101, "Paper Wallet", "wallet", "BTC", "0.05000000", 1000, { hidden: true }),
  balance(102, "Kraken BTC", "exchange", "BTC", "0.10000000", 2000, KRAKEN),
  // Fee accounts are never counted in Total BTC or BTC Value (USD)
  balance(5, "BTC Fees", "fee", "BTC", "0.50000000", null),
  balance(6, "USD Fees", "fee", "USD", "12.00", null),
];

const LIVE_PRICE: LivePrice = { loading: false, value: 60000, off: false };

const btcValueRow = () => screen.getByText("BTC Value (USD)").closest("p")!;
const unrealizedRow = () => screen.getByText("Unrealized Gains/Losses").closest("p")!;
const rowValue = (row: HTMLElement) => row.querySelector("span")!.textContent;

beforeEach(() => window.localStorage.clear());
afterEach(() => window.localStorage.clear());

describe("BTC Value (USD) row on Portfolio Overview (#1196)", () => {
  it("sits directly under Total BTC and above Avg. Cost per BTC", () => {
    const { container } = render(
      <PortfolioOverview balances={HELD_ACCOUNTS} averageCostBasis={20000} price={LIVE_PRICE} />,
    );
    const labels = [...container.querySelectorAll(".portfolio-overview > hr ~ p strong")].map((el) => el.textContent);
    expect(labels).toEqual(["Total BTC", "BTC Value (USD)", "Avg. Cost per BTC", "Unrealized Gains/Losses"]);
  });

  it("shows total BTC times the live price across wallets, exchanges, and hidden accounts, excluding fee accounts", () => {
    // 0.50 + 0.25 + 0.10 + 0.05 (hidden) + 0.10 = 1.00 BTC; BTC Fees (0.50) excluded
    const { rerender } = render(
      <PortfolioOverview balances={HELD_ACCOUNTS} averageCostBasis={20000} price={{ loading: false, value: 65432.1, off: false }} />,
    );
    expect(btcValueRow().textContent).toBe("BTC Value (USD)$65,432.10");
    // Plain currency formatting: no + sign, no gain/loss color class
    const span = btcValueRow().querySelector("span")!;
    expect(span.className).toBe("");
    expect(span.querySelector(".text-gain, .text-loss")).toBeNull();

    // Fractional BTC × price rounds to cents
    rerender(
      <PortfolioOverview
        balances={[balance(2, "Wallet", "wallet", "BTC", "0.65990000", 13498)]}
        averageCostBasis={20454.61}
        price={LIVE_PRICE}
      />,
    );
    expect(btcValueRow().textContent).toBe("BTC Value (USD)$39,594.00");
  });

  it("shows $0.00 when Total BTC is zero and a live price is available", () => {
    render(<PortfolioOverview balances={EMPTY_LEDGER} averageCostBasis={0} price={LIVE_PRICE} />);
    expect(btcValueRow().textContent).toBe("BTC Value (USD)$0.00");
  });

  it.each<[string, LivePrice, string]>([
    ["loading with no price yet", { loading: true, value: null, off: false }, "Loading..."],
    ["loading while refreshing a prior price", { loading: true, value: 60000, off: false }, "Loading..."],
    ["waiting to confirm stored choice", { loading: false, value: null, off: false, waiting: true }, "Confirm your choice"],
    ["no price source chosen yet", { loading: false, value: null, off: false, unchosen: true }, "Not chosen yet"],
    ["prices turned off (Nobody)", { loading: false, value: null, off: true }, "Offline"],
    ["invalid server price settings", { loading: false, value: null, off: false, invalid: true }, "Offline"],
    ["no answer from price source", { loading: false, value: null, off: false }, "No answer"],
  ])("matches Unrealized Gains/Losses words when %s (both with BTC held and when Total BTC is zero)", (_label, price, expected) => {
    for (const balances of [HELD_ACCOUNTS, EMPTY_LEDGER]) {
      const { unmount } = render(
        <PortfolioOverview balances={balances} averageCostBasis={20000} price={price} />,
      );
      expect(rowValue(btcValueRow())).toBe(expected);
      expect(rowValue(btcValueRow())).toBe(rowValue(unrealizedRow()));
      unmount();
    }
  });

  it("stays visible and accurate when Avg. Cost per BTC fails to load", () => {
    render(
      <PortfolioOverview balances={HELD_ACCOUNTS} averageCostBasis={null} averageCostFailed price={LIVE_PRICE} />,
    );
    expect(btcValueRow().textContent).toBe("BTC Value (USD)$60,000.00");
    expect(screen.getByText("Avg. Cost per BTC").closest("p")!.textContent).toBe(
      "Avg. Cost per BTCCouldn't load: reload the page.",
    );
  });
});
