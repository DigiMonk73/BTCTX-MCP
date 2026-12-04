// @vitest-environment jsdom
// Two of the Dashboard's texts (#1133). When the server can't give the
// average cost, Avg. Cost per BTC says so and what to do, where it showed
// "Loading..." for good; the rest of the Dashboard stays. And the gains
// card's title names no method, loading and loaded: a sale takes a wallet's
// oldest coins or the ones chosen in it (#711), so "(Per-wallet FIFO)" was
// no longer true of every figure under it.
import "../test/setup";
import { render, screen, waitFor } from "@testing-library/react";
import { describe, expect, it, vi } from "vitest";
import api from "../api";
import Dashboard from "./Dashboard";

vi.mock("../components/dashboard/useLivePrice", () => ({
  useLivePrice: () => ({ loading: false, value: 60000, off: false }),
}));
vi.mock("../components/dashboard/HistoryQuestionCard", () => ({ default: () => null }));

const WALLET: AccountBalance = { account_id: 2, name: "Wallet", kind: "wallet", currency: "BTC", balance: "1.00000000",
  exchange_id: null, exchange: null, hidden: false, cost_basis: 10000 };

const ANSWERS: Record<string, unknown> = {
  "/settings/network": { price_source: "mempool", confirmed: true },
  "/bitcoin/blockheight": { height: 900000 },
  "/calculations/accounts/balances": [WALLET],
  "/calculations/gains-and-losses": { short_term_gains: "100.00" },
  "/calculations/average-cost-basis": { averageCostBasis: 10000 },
};

/** The Dashboard with the server's answers; `failing` is an address that fails, `waiting` one that never answers. */
function mount({ failing, waiting }: { failing?: string; waiting?: string } = {}) {
  vi.spyOn(api, "get").mockImplementation((url: string) => {
    if (url === waiting) return new Promise(() => {});
    if (url === failing) return Promise.reject(new Error("Request failed with status code 500"));
    return Promise.resolve({ data: ANSWERS[url] });
  });
  render(<Dashboard />);
}

const averageCost = () => screen.getByText("Avg. Cost per BTC").closest("p")!.textContent;
const titles = () => Array.from(document.querySelectorAll(".card-title")).map((title) => title.textContent);

describe("Avg. Cost per BTC", () => {
  it("shows the server's figure", async () => {
    mount();
    await waitFor(() => expect(averageCost()).toBe("Avg. Cost per BTC$10,000.00"));
  });

  it("says it couldn't be loaded when the server fails, and the rest of the Dashboard stays", async () => {
    mount({ failing: "/calculations/average-cost-basis" });
    await waitFor(() => expect(averageCost()).toBe("Avg. Cost per BTCCouldn't load: reload the page."));
    expect(screen.getByText("Total BTC").closest("p")!.textContent).toBe("Total BTC1.00000000 BTC");
    expect(screen.queryByRole("alert")).toBeNull();
  });

  it("is loading until the server answers", async () => {
    mount({ waiting: "/calculations/average-cost-basis" });
    await waitFor(() => expect(averageCost()).toBe("Avg. Cost per BTCLoading..."));
  });
});

describe("the gains card's title", () => {
  it("is Realized Gains/Losses, with no method", async () => {
    mount();
    await waitFor(() => expect(screen.getByText("Short-Term Gains")).toBeTruthy());
    expect(titles()).toContain("Realized Gains/Losses");
    expect(document.body.textContent).not.toContain("Per-wallet FIFO");
  });

  it("is the same while the Dashboard loads", async () => {
    mount({ waiting: "/calculations/gains-and-losses" });
    await waitFor(() => expect(titles()).toContain("Portfolio Overview"));
    expect(titles()).toEqual(["Portfolio Overview", "Current Bitcoin Price", "Realized Gains/Losses", "Income & Fees"]);
  });
});
