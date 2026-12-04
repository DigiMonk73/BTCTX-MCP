// @vitest-environment jsdom
// #1131: Settings names its two imports for what each does. The exchange
// import promises only what has been checked: River's file, or another
// exchange's CSV once its columns are matched.
import "../test/setup";
import { render, screen, waitFor } from "@testing-library/react";
import { MemoryRouter } from "react-router-dom";
import { describe, expect, it, vi } from "vitest";
import api from "../api";
import { ToastProvider } from "../contexts/ToastContext";
import { ONE_OF_EACH } from "../test/books";
import Settings from "./Settings";

const REVIEW = { total: 0, reminders: 0, checks: [], recalc_error: null, timezone: "UTC" };

async function mount() {
  window.localStorage.clear(); // every section closed, each showing its summary
  const get = vi.spyOn(api, "get").mockImplementation(async (url: string) => {
    if (url === "/review") return { data: REVIEW };
    if (url === "/accounts/") return { data: ONE_OF_EACH };
    if (url === "/calculations/accounts/balances") return { data: [] };
    throw new Error(`not in this test: ${url}`);
  });
  render(<MemoryRouter initialEntries={["/settings"]}><ToastProvider><Settings /></ToastProvider></MemoryRouter>);
  await waitFor(() => expect(get.mock.calls.some(([url]) => url === "/review")).toBe(true));
}

describe("Settings' two imports", () => {
  it("say what each is for under its title", async () => {
    await mount();
    expect(screen.getByRole("button", { name: "Import from an exchange" }).getAttribute("aria-describedby")).toBeTruthy();
    expect(screen.getByText("Add River's file, or another exchange's CSV whose columns you match, to your ledger, "
      + "with a preview before anything is saved")).toBeTruthy();
    expect(screen.getByText("Delete all transactions, or import a CSV file into an empty ledger")).toBeTruthy();
    expect(screen.queryByText(/Coinbase|Kraken|Strike|Swan|Cash App/)).toBeNull();
  });
});
