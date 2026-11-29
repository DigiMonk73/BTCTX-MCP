// @vitest-environment jsdom
// #1016: a Ledger Review row named its transaction ("#178") but couldn't open
// it, and Transactions has no search. Each row now has the Transactions
// list's own Edit button, which opens that transaction in the form; a save
// there asks the review again. A move of dollars is written as the app
// writes money ($50,000.00).
import "../test/setup";
import { render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it, vi } from "vitest";
import api from "../api";
import LedgerReview from "./LedgerReview";
import type { LedgerReviewResponse, ReviewCheck, ReviewItem } from "./ledgerReview/types";

// The form itself is the Transactions page's (its own tests cover it): here, which transaction it is given
vi.mock("./TransactionPanel", () => ({
  default: ({ isOpen, transactionId, onClose, onSubmitSuccess }: {
    isOpen: boolean; transactionId?: number | null; onClose: () => void; onSubmitSuccess?: () => void;
  }) => isOpen ? (
    <div role="dialog" aria-label="Edit Transaction">
      editing {transactionId}
      <button onClick={() => { onClose(); onSubmitSuccess?.(); }}>Save</button>
      <button onClick={onClose}>Close</button>
    </div>
  ) : null,
}));

function item(id: number, more: Partial<ReviewItem> = {}): ReviewItem {
  return {
    id, date: "2024-01-03 12:00", type: "Withdrawal", purpose: "Spent", source: null, amount: "0.10000000",
    unit: "BTC", accounts: ["Wallet"], issue: "Saved with $0 proceeds: its whole basis shows as a loss.",
    change: "Proceeds you enter replace $0; the gain changes by the same amount.", ...more,
  };
}

function check(key: string, kind: ReviewCheck["kind"], items: ReviewItem[], more: Partial<ReviewCheck> = {}): ReviewCheck {
  return { key, kind, title: `Title of ${key}`, action: "What to do.", explanation: ["Why."], count: items.length, items, ...more };
}

function review(...checks: ReviewCheck[]): LedgerReviewResponse {
  return {
    timezone: "UTC", total: checks.filter((c) => c.kind === "check").reduce((n, c) => n + c.count, 0),
    reminders: checks.filter((c) => c.kind === "reminder").reduce((n, c) => n + c.count, 0), checks,
  } as LedgerReviewResponse;
}

async function mount(answer: LedgerReviewResponse) {
  const asked = vi.spyOn(api, "get").mockResolvedValue({ data: answer });
  render(<LedgerReview />);
  await screen.findByText(/Dates in UTC/);
  return asked;
}

describe("a Ledger Review row", () => {
  it("opens its transaction in the form, and a save there asks the review again", async () => {
    const asked = await mount(review(check("zero_proceeds_spend", "check", [item(178), item(204)])));
    const row = screen.getByText(/#204 ·/).closest("li")!;
    await userEvent.click(within(row).getByRole("button", { name: "Edit" }));
    const form = screen.getByRole("dialog", { name: "Edit Transaction" });
    expect(form.textContent).toContain("editing 204");
    expect(asked).toHaveBeenCalledTimes(1);

    await userEvent.click(within(form).getByRole("button", { name: "Save" }));
    await waitFor(() => expect(asked).toHaveBeenCalledTimes(2));
    expect(screen.queryByRole("dialog")).toBeNull();
  });

  it("gone after the save, leaves the keyboard on Check again, not on nothing", async () => {
    const asked = await mount(review(check("zero_proceeds_spend", "check", [item(178)])));
    asked.mockResolvedValue({ data: review() });
    await userEvent.click(screen.getByRole("button", { name: "Edit" }));
    await userEvent.click(screen.getByRole("button", { name: "Save" }));
    await screen.findByText("Nothing to review.");
    await waitFor(() => expect(document.activeElement).toBe(screen.getByRole("button", { name: "Check again" })));
  });

  it("closed without a save, asks nothing again", async () => {
    const asked = await mount(review(check("zero_proceeds_spend", "check", [item(178)])));
    await userEvent.click(screen.getByRole("button", { name: "Edit" }));
    await userEvent.click(screen.getByRole("button", { name: "Close" }));
    expect(screen.queryByRole("dialog")).toBeNull();
    expect(asked).toHaveBeenCalledTimes(1);
  });

  it("has the button in a reminder's list and in the hourly check's, where its tick box keeps its own label", async () => {
    const hourly = item(7, { year: 2025, issue: "Valued at the day's 00:00 UTC price:", change: "Proceeds $1,500.00 → $2,000.00." });
    await mount(review(
      check("day_priced_values", "check", [hourly], {
        years: [{ year: 2025, count: 1, listed: 1, ids: [7], income: "0.00", basis: "0.00", proceeds: "500.00",
                  gift_values: "0.00", fees: "0.00" }],
      }),
      check("original_date_missing", "reminder", [item(9, { type: "Deposit", source: "MyBTC", purpose: null })]),
    ));
    const tick = screen.getByRole("checkbox", { name: /^#7 · .*Proceeds \$1,500\.00 → \$2,000\.00\.$/ });
    await userEvent.click(within(tick.closest("li")!).getByRole("button", { name: "Edit" }));
    expect(screen.getByRole("dialog").textContent).toContain("editing 7");
    expect((tick as HTMLInputElement).checked).toBe(false);
    await userEvent.click(screen.getByRole("button", { name: "Close" }));

    await userEvent.click(screen.getByRole("button", { name: /^Show the 1 / }));
    const reminder = screen.getByText(/#9 ·/).closest("li")!;
    await userEvent.click(within(reminder).getByRole("button", { name: "Edit" }));
    expect(screen.getByRole("dialog").textContent).toContain("editing 9");
  });

  it("writes a move of dollars as the app writes money", async () => {
    await mount(review(check("account_missing", "check", [
      item(5, { type: "Deposit", source: "N/A", purpose: null, amount: "50000.00", unit: "USD", accounts: ["Bank"] }),
    ])));
    expect(screen.getByText(/#5 ·/).textContent).toContain("Bank · $50,000.00 —");
  });
});
