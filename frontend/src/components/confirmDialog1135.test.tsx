// @vitest-environment jsdom
// Styled confirmation dialogs for all nine former window.confirm sites (#1135):
// keyboard/focus rules on ConfirmDialog + ConfirmProvider, plus cancel vs confirm
// and exact wording for every caller (with window.confirm never called).
import "../test/setup";
import { fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { createMemoryRouter, MemoryRouter, Route, RouterProvider, Routes, useLocation } from "react-router-dom";
import { afterEach, describe, expect, it, vi } from "vitest";
import api from "../api";
import { ConfirmProvider } from "../contexts/ConfirmContext";
import { ToastProvider } from "../contexts/ToastContext";
import { useConfirm, type ConfirmOptions } from "../contexts/useConfirm";
import { ONE_OF_EACH } from "../test/books";
import { clickDialogButton } from "../test/clickDialogButton";
import { answers, pageAt } from "../test/endedSession";
import { renderForm } from "../test/renderForm";
import AccountSettings from "./AccountSettings";
import ConnectAiSetting from "./ConnectAiSetting";
import DataManagement from "./DataManagement";
import Header from "./Header";
import LedgerReview from "./LedgerReview";
import RiverImport from "./RiverImport";
import TransactionPanel from "./TransactionPanel";
import type { LedgerReviewResponse } from "./ledgerReview/types";

const instanceAdapter = api.defaults.adapter;

afterEach(() => {
  api.defaults.adapter = instanceAdapter;
  vi.unstubAllGlobals();
  vi.restoreAllMocks();
});

describe("ConfirmDialog and ConfirmProvider mechanics", () => {
  function Harness({
    options,
    onResult,
    routeKey = "a",
  }: {
    options: ConfirmOptions;
    onResult: (ok: boolean, activeDuringResolve: Element | null) => void;
    routeKey?: string;
  }) {
    const Trigger = () => {
      const askConfirm = useConfirm();
      return (
        <div>
          <button type="button">Outside before</button>
          <button
            type="button"
            onClick={async () => {
              const ok = await askConfirm(options);
              onResult(ok, document.activeElement);
            }}
          >
            Ask
          </button>
          <button type="button">Outside after</button>
        </div>
      );
    };
    return (
      <ConfirmProvider routeKey={routeKey}>
        <Trigger />
      </ConfirmProvider>
    );
  }

  it("focuses Cancel first so Enter cancels, traps Tab, ignores backdrop click, and restores opener focus", async () => {
    const results: Array<{ ok: boolean; active: Element | null }> = [];
    const user = userEvent.setup();
    render(
      <Harness
        options={{
          title: "Test?",
          message: "Paragraph one.\n\nParagraph two.",
          confirmLabel: "Do it",
          danger: true,
        }}
        onResult={(ok, active) => results.push({ ok, active })}
      />,
    );

    const trigger = screen.getByRole("button", { name: "Ask" });
    await user.click(trigger);

    const dialog = await screen.findByRole("dialog", { name: "Test?" });
    expect(dialog.getAttribute("aria-modal")).toBe("true");
    expect(dialog.className).toContain("dialog-narrow");
    expect(dialog.getAttribute("aria-describedby")).toBe("confirm-dialog-body-0 confirm-dialog-body-1");
    expect(within(dialog).getByText("Paragraph one.").parentElement).toBe(dialog);
    expect(within(dialog).getByText("Paragraph two.").parentElement).toBe(dialog);

    const cancel = within(dialog).getByRole("button", { name: "Cancel" });
    const confirmBtn = within(dialog).getByRole("button", { name: "Do it" });
    expect(confirmBtn.className).toContain("btn-danger");
    expect(cancel.className).toContain("dialog-click-guard");
    expect(confirmBtn.className).toContain("dialog-click-guard");
    expect(document.activeElement).toBe(cancel);

    // Stray pointer clicks immediately after opening are ignored on both buttons (#1135).
    await user.click(confirmBtn);
    await user.click(cancel);
    expect(screen.getByRole("dialog", { name: "Test?" })).toBeTruthy();
    expect(results).toEqual([]);
    cancel.focus();

    // Tab cycles only inside the dialog.
    await user.tab();
    expect(document.activeElement).toBe(confirmBtn);
    await user.tab();
    expect(document.activeElement).toBe(cancel);
    await user.tab({ shift: true });
    expect(document.activeElement).toBe(confirmBtn);
    await user.tab({ shift: true });
    expect(document.activeElement).toBe(cancel);

    // Clicking the dark backdrop does not dismiss the dialog, and Tab pulls focus back to Cancel.
    await user.click(dialog.parentElement as HTMLElement);
    expect(screen.getByRole("dialog", { name: "Test?" })).toBeTruthy();
    await user.tab();
    expect(document.activeElement).toBe(cancel);

    // Pressing Enter while Cancel is focused resolves false and restores focus to trigger.
    await user.keyboard("{Enter}");
    await waitFor(() => expect(screen.queryByRole("dialog")).toBeNull());
    expect(results).toEqual([{ ok: false, active: trigger }]);
    expect(document.activeElement).toBe(trigger);
  });

  it("intercepts Escape in capture phase before bubble listeners, and restores opener focus on confirm", async () => {
    const bubbleEscape = vi.fn();
    const onBubble = (e: KeyboardEvent) => {
      if (e.key === "Escape" && !e.defaultPrevented) bubbleEscape();
    };
    document.body.addEventListener("keydown", onBubble);
    document.addEventListener("keydown", onBubble);
    try {
      const results: Array<{ ok: boolean; active: Element | null }> = [];
      const user = userEvent.setup();
      render(
        <Harness
          options={{ title: "Wide?", message: "Long text.", confirmLabel: "Apply", wide: true }}
          onResult={(ok, active) => results.push({ ok, active })}
        />,
      );
      const trigger = screen.getByRole("button", { name: "Ask" });
      await user.click(trigger);
      const dialog = await screen.findByRole("dialog", { name: "Wide?" });
      expect(dialog.className).not.toContain("dialog-narrow");

      await user.keyboard("{Escape}");
      await waitFor(() => expect(screen.queryByRole("dialog")).toBeNull());
      expect(bubbleEscape).not.toHaveBeenCalled();
      expect(results).toEqual([{ ok: false, active: trigger }]);

      // Confirm restores opener focus synchronously so resuming callers see the trigger button.
      await user.click(trigger);
      const again = await screen.findByRole("dialog", { name: "Wide?" });
      await clickDialogButton(user, within(again).getByRole("button", { name: "Apply" }));
      await waitFor(() => expect(screen.queryByRole("dialog")).toBeNull());
      expect(results[1]).toEqual({ ok: true, active: trigger });
    } finally {
      document.body.removeEventListener("keydown", onBubble);
      document.removeEventListener("keydown", onBubble);
    }
  });

  it("returns false for a concurrent call while open and cancels cleanly on route change", async () => {
    const answersList: boolean[] = [];
    let callConfirm!: (o: ConfirmOptions) => Promise<boolean>;
    const Capture = () => {
      callConfirm = useConfirm();
      return null;
    };
    const { rerender, unmount } = render(
      <ConfirmProvider routeKey="page-1">
        <Capture />
      </ConfirmProvider>,
    );

    const first = callConfirm({ title: "First?", message: "First.", confirmLabel: "Yes" });
    const second = callConfirm({ title: "Second?", message: "Second.", confirmLabel: "Yes" });
    expect(await second).toBe(false);
    expect(await screen.findByRole("dialog", { name: "First?" })).toBeTruthy();

    rerender(
      <ConfirmProvider routeKey="page-2">
        <Capture />
      </ConfirmProvider>,
    );
    answersList.push(await first);
    expect(answersList).toEqual([false]);
    expect(screen.queryByRole("dialog")).toBeNull();

    // Unmounting ConfirmProvider while a dialog is open resolves false cleanly.
    const third = callConfirm({ title: "Third?", message: "Third.", confirmLabel: "Yes" });
    expect(await screen.findByRole("dialog", { name: "Third?" })).toBeTruthy();
    unmount();
    expect(await third).toBe(false);
  });
});

describe("all nine confirm dialogs", () => {
  it("1. Header logout: asks styled confirm when clean, bypasses it when there are unsaved changes", async () => {
    const browserConfirm = vi.spyOn(window, "confirm");
    const LogoutProbe = () => {
      const loc = useLocation();
      return <div data-testid="at-logout">{(loc.state as { logout?: string } | null)?.logout ? "with-token" : "no"}</div>;
    };
    let dirty = false;
    const user = userEvent.setup();
    render(
      <MemoryRouter initialEntries={["/dashboard"]}>
        <ConfirmProvider>
          <Header hasUnsavedChanges={() => dirty} />
          <Routes>
            <Route path="/dashboard" element={<div>on-dashboard</div>} />
            <Route path="/logout" element={<LogoutProbe />} />
          </Routes>
        </ConfirmProvider>
      </MemoryRouter>,
    );

    // Cancel keeps the user on /dashboard.
    await user.click(screen.getByRole("link", { name: "Logout" }));
    const dialog = await screen.findByRole("dialog", { name: "Log out?" });
    expect(within(dialog).getByText("Are you sure you want to log out?")).toBeTruthy();
    await clickDialogButton(user, within(dialog).getByRole("button", { name: "Cancel" }));
    expect(screen.queryByRole("dialog")).toBeNull();
    expect(screen.getByText("on-dashboard")).toBeTruthy();

    // Confirm navigates to /logout with a logout token.
    await user.click(screen.getByRole("link", { name: "Logout" }));
    const dialog2 = await screen.findByRole("dialog", { name: "Log out?" });
    await clickDialogButton(user, within(dialog2).getByRole("button", { name: "Log out" }));
    expect(await screen.findByTestId("at-logout")).toHaveProperty("textContent", "with-token");
    expect(browserConfirm).not.toHaveBeenCalled();

    // Unsaved changes: navigates straight to /logout (so TransactionPanel's Discard changes? handles it).
    dirty = true;
    await user.click(screen.getByRole("link", { name: "Dashboard" }));
    await screen.findByText("on-dashboard");
    await user.click(screen.getByRole("link", { name: "Logout" }));
    expect(screen.queryByRole("dialog")).toBeNull();
    expect(await screen.findByTestId("at-logout")).toHaveProperty("textContent", "with-token");
    expect(browserConfirm).not.toHaveBeenCalled();
  });

  it("2 & 3. AccountSettings logout and reset credentials use styled dialogs and preserve wording", async () => {
    const browserConfirm = vi.spyOn(window, "confirm");
    const calls: string[] = [];
    api.defaults.adapter = answers((config) => {
      calls.push(`${config.method?.toUpperCase()} ${config.url}`);
      if (config.url === "/users/setup-status") return [200, { has_user: true, is_default: false, setup_code_required: false }];
      if (config.url === "/settings/tax-timezone") return [200, { timezone: "UTC", source: "setting" }];
      if (config.url === "/users/") return [200, [{ id: 1, username: "admin" }]];
      if (config.url === "/users/1") return [200, { id: 1, username: "renamed" }];
      if (config.url === "/logout") return [200, { ok: true }];
      return [200, {}];
    });
    const setMessage = vi.fn();
    const user = userEvent.setup();
    render(
      <ToastProvider>
        <ConfirmProvider>
          <AccountSettings loading={false} setLoading={vi.fn()} setMessage={setMessage} />
        </ConfirmProvider>
      </ToastProvider>,
    );
    await screen.findByText("UTC", { selector: "strong" });

    // Dialog 2: AccountSettings logout — cancel sends nothing; confirm posts /logout and navigates to /login.
    const sentTo = pageAt("/settings");
    await user.click(screen.getByRole("button", { name: "Logout" }));
    const logoutDialog = await screen.findByRole("dialog", { name: "Log out?" });
    expect(within(logoutDialog).getByText("Are you sure you want to log out?")).toBeTruthy();
    await clickDialogButton(user, within(logoutDialog).getByRole("button", { name: "Cancel" }));
    expect(calls.filter((c) => c.includes("/logout"))).toEqual([]);

    await user.click(screen.getByRole("button", { name: "Logout" }));
    const logoutDialog2 = await screen.findByRole("dialog", { name: "Log out?" });
    await clickDialogButton(user, within(logoutDialog2).getByRole("button", { name: "Log out" }));
    await waitFor(() => expect(calls).toContain("POST /logout"));
    await waitFor(() => expect(sentTo).toEqual(["/login"]));

    // Dialog 3: Reset credentials — cancel clears earlier message, sends nothing, and returns focus to Update.
    setMessage.mockClear();
    await user.type(screen.getByLabelText("New username"), "renamed");
    await user.type(screen.getByLabelText("Current password"), "old-pass");
    const updateBtn = screen.getByRole("button", { name: "Update" });
    await user.click(updateBtn);
    const resetDialog = await screen.findByRole("dialog", { name: "Reset credentials?" });
    expect(within(resetDialog).getByText("This will reset your username and password, but keep existing transactions.")).toBeTruthy();
    expect(within(resetDialog).getByText("Continue?")).toBeTruthy();
    await clickDialogButton(user, within(resetDialog).getByRole("button", { name: "Cancel" }));
    expect(setMessage).toHaveBeenCalledWith("");
    expect(document.activeElement).toBe(updateBtn);
    expect(calls.filter((c) => c.startsWith("PATCH"))).toEqual([]);

    await user.click(updateBtn);
    const resetDialog2 = await screen.findByRole("dialog", { name: "Reset credentials?" });
    await clickDialogButton(user, within(resetDialog2).getByRole("button", { name: "Continue" }));
    await waitFor(() => expect(calls).toContain("PATCH /users/1"));
    expect(setMessage).toHaveBeenCalledWith("Credentials updated successfully.");
    expect(browserConfirm).not.toHaveBeenCalled();

    // Submitting while another Settings action holds loading=true opens no confirm dialog.
    const busyView = render(
      <ToastProvider>
        <ConfirmProvider>
          <AccountSettings loading setLoading={vi.fn()} setMessage={vi.fn()} />
        </ConfirmProvider>
      </ToastProvider>,
    );
    const busyForm = busyView.container.querySelector("form.credential-update-form") as HTMLFormElement;
    fireEvent.submit(busyForm);
    expect(screen.queryByRole("dialog")).toBeNull();
    busyView.unmount();
  });

  it("4. DataManagement CSV import uses styled dialog on cancel and confirm", async () => {
    const browserConfirm = vi.spyOn(window, "confirm");
    vi.spyOn(api, "get").mockResolvedValue({ data: { is_empty: true, transaction_count: 0, message: "" } });
    const post = vi.spyOn(api, "post").mockImplementation(async (url) => {
      if (url === "/import/preview") {
        return {
          data: {
            total_rows: 1, valid_rows: 1, error_rows: 0, errors: [], warnings: [], can_import: true,
            transactions: [{
              row_number: 2, date: "2024-01-02T10:00:00Z", type: "Deposit", amount: "100",
              from_account: "External", to_account: "Bank", cost_basis_usd: null, proceeds_usd: null,
              fee_amount: "0", fee_currency: "USD",
            }],
          },
        };
      }
      return { data: { message: "Imported 1 transaction(s)." } };
    });
    const setMessage = vi.fn();
    const user = userEvent.setup();
    render(
      <ConfirmProvider>
        <DataManagement loading={false} setLoading={vi.fn()} setMessage={setMessage} />
      </ConfirmProvider>,
    );
    await user.upload(screen.getByLabelText("CSV file to import"), new File(["date\n"], "import.csv", { type: "text/csv" }));
    await user.click(screen.getByRole("button", { name: "Preview" }));
    const importBtn = await screen.findByRole("button", { name: "Import 1 Transactions" });

    await user.click(importBtn);
    const dialog = await screen.findByRole("dialog", { name: "Import transactions?" });
    expect(within(dialog).getByText("Import 1 transaction(s)? This will populate your empty database.")).toBeTruthy();
    await clickDialogButton(user, within(dialog).getByRole("button", { name: "Cancel" }));
    expect(post.mock.calls.filter(([u]) => u === "/import/execute")).toEqual([]);

    await user.click(importBtn);
    const dialog2 = await screen.findByRole("dialog", { name: "Import transactions?" });
    await clickDialogButton(user, within(dialog2).getByRole("button", { name: "Import" }));
    await waitFor(() => expect(post.mock.calls.filter(([u]) => u === "/import/execute")).toHaveLength(1));
    expect(setMessage).toHaveBeenCalledWith("Imported 1 transaction(s).");
    expect(browserConfirm).not.toHaveBeenCalled();
  });

  it("5 & 6. RiverImport exchange import and ExchangeFileChoice delete mapping use styled dialogs", async () => {
    const browserConfirm = vi.spyOn(window, "confirm");
    const own: OwnMapping = {
      name: "Example Exchange", columns: { date: "When", kind: "Type", btc: "Coins", usd: "Dollars" },
      kinds: { Bought: "buy" }, zone: "UTC", dollars_after_fee: [], send_fee_included: false, decimal_comma: false,
      day_first: false, btc_assets: ["BTC"], done: [],
    };
    const listed = [
      { id: "river", name: "River", ready_made: true, help: "" },
      { id: "own-1", name: "Example Exchange", ready_made: false, help: "", mapping: own },
    ];
    vi.spyOn(api, "get").mockResolvedValue({ data: { mappings: listed } });
    const del = vi.spyOn(api, "delete").mockResolvedValue({ data: undefined });
    const post = vi.spyOn(api, "post").mockImplementation(async (url) => {
      if (url === "/import/exchange/columns") {
        return {
          data: {
            header_row: 1,
            columns: ["When", "Type", "Coins", "Dollars"],
            samples: [["2026-01-01", "Bought", "0.1", "1000"]],
            values: { Type: ["Bought"] },
            looks_like: null,
            numbers: { Coins: "point", Dollars: "point" },
          },
        };
      }
      if (url.endsWith("/preview")) {
        return {
          data: {
            success: true, total_rows: 1, new_count: 1, matched_count: 0, discrepancy_count: 0,
            proposals: [{
              row_number: 2, date: "2026-01-01T00:00:00Z", river_tag: "Bought", type: "Buy",
              from_account: "Exchange USD", to_account: "Exchange BTC", amount: "0.1",
              cost_basis_usd: "1000", type_choices: ["Buy"], funding_choices: ["Bank", "Exchange USD"],
              basis_autofilled: false, status: "new",
            }],
            errors: [], warnings: [],
          },
        };
      }
      return { data: { success: true, imported_count: 1, skipped_existing: 0, message: "Imported 1 transaction(s)." } };
    });

    const user = userEvent.setup();
    render(
      <ToastProvider>
        <ConfirmProvider>
          <RiverImport onPreviewShown={() => undefined} />
        </ConfirmProvider>
      </ToastProvider>,
    );
    await user.selectOptions(screen.getByLabelText("Exchange file"), await screen.findByRole("option", { name: "Example Exchange" }));
    await user.upload(screen.getByLabelText("Example Exchange CSV file"), new File(["a"], "x.csv", { type: "text/csv" }));
    await screen.findByLabelText("Mapping's name");

    // Dialog 6: Delete mapping — cancel sends no DELETE; confirm deletes.
    await user.click(screen.getByRole("button", { name: "Delete this mapping" }));
    const deleteDialog = await screen.findByRole("dialog", { name: "Delete mapping?" });
    expect(within(deleteDialog).getByText("Delete your mapping “Example Exchange”? Its files can still be matched again.")).toBeTruthy();
    expect(within(deleteDialog).getByRole("button", { name: "Delete" }).className).toContain("btn-danger");
    await clickDialogButton(user, within(deleteDialog).getByRole("button", { name: "Cancel" }));
    expect(del).not.toHaveBeenCalled();

    // Dialog 5: Exchange import — cancel sends no execute; confirm executes.
    await user.click(screen.getByRole("button", { name: "Preview" }));
    const importBtn = await screen.findByRole("button", { name: "Import 1 Transaction(s)" });
    await user.click(importBtn);
    const importDialog = await screen.findByRole("dialog", { name: "Import transactions?" });
    expect(within(importDialog).getByText("Import 1 transaction(s) from Example Exchange into your ledger?")).toBeTruthy();
    await clickDialogButton(user, within(importDialog).getByRole("button", { name: "Cancel" }));
    expect(post.mock.calls.filter(([u]) => u.endsWith("/execute"))).toEqual([]);

    await user.click(importBtn);
    const importDialog2 = await screen.findByRole("dialog", { name: "Import transactions?" });
    await clickDialogButton(user, within(importDialog2).getByRole("button", { name: "Import" }));
    await waitFor(() => expect(post.mock.calls.filter(([u]) => u.endsWith("/execute"))).toHaveLength(1));

    // Confirm delete mapping works too.
    await user.click(screen.getByRole("button", { name: "Delete this mapping" }));
    const deleteDialog2 = await screen.findByRole("dialog", { name: "Delete mapping?" });
    await clickDialogButton(user, within(deleteDialog2).getByRole("button", { name: "Delete" }));
    await waitFor(() => expect(del).toHaveBeenCalledWith("/import/exchange/mappings/own-1"));
    expect(browserConfirm).not.toHaveBeenCalled();
  });

  it("7. TransactionForm delete inside TransactionPanel: Escape keeps panel open, Cancel/Confirm match existing flow", async () => {
    const browserConfirm = vi.spyOn(window, "confirm");
    const deleted: string[] = [];
    let releaseDelete: () => void = () => {};
    const baseAdapter = answers((config) => {
      if (config.url === "/accounts/") return [200, ONE_OF_EACH];
      if (config.url === "/bitcoin/price/status") return [200, { history: null }];
      if (config.url === "/settings/network") {
        return [200, { price_source: "unset", mempool_url: null, mempool_fallback: false, proxy_url: null }];
      }
      if (config.url === "/transactions/7" && config.method === "get") {
        return [200, {
          id: 7, type: "Deposit", timestamp: "2026-06-15T15:04:05Z", from_account_id: 99, to_account_id: 1,
          amount: "500", fee_amount: "0", fee_currency: "USD", cost_basis_usd: null, proceeds_usd: null,
        }];
      }
      return [200, {}];
    });
    api.defaults.adapter = async (config) => {
      if (config.url === "/transactions/7" && config.method === "delete") {
        deleted.push("deleted");
        await new Promise<void>((resolve) => {
          releaseDelete = resolve;
        });
        return { data: null, status: 204, statusText: "No Content", headers: {}, config };
      }
      return baseAdapter(config);
    };
    const onClose = vi.fn();
    const user = userEvent.setup();
    const router = createMemoryRouter([{
      path: "*",
      element: (
        <ToastProvider>
          <ConfirmProvider>
            <TransactionPanel isOpen transactionId={7} onClose={onClose} />
          </ConfirmProvider>
        </ToastProvider>
      ),
    }]);
    const panelView = render(<RouterProvider router={router} />);
    await screen.findByRole("heading", { name: "Edit Transaction" });

    // Click Delete -> confirm dialog opens; pressing Escape closes ONLY the confirm dialog, NOT the panel!
    await user.click(screen.getByRole("button", { name: "Delete" }));
    const dialog = await screen.findByRole("dialog", { name: "Delete transaction?" });
    expect(within(dialog).getByText("Are you sure you want to delete this transaction?")).toBeTruthy();
    expect(within(dialog).getByRole("button", { name: "Delete" }).className).toContain("btn-danger");
    await user.keyboard("{Escape}");
    await waitFor(() => expect(screen.queryByRole("dialog", { name: "Delete transaction?" })).toBeNull());
    expect(onClose).not.toHaveBeenCalled();
    expect(screen.getByRole("heading", { name: "Edit Transaction" })).toBeTruthy();
    expect(deleted).toEqual([]);

    // Confirming sends DELETE once; while DELETE is in flight (confirm dialog already closed,
    // pendingRef is null), submittingRef blocks a second trigger from opening another confirm.
    await user.click(screen.getByRole("button", { name: "Delete" }));
    const dialog2 = await screen.findByRole("dialog", { name: "Delete transaction?" });
    await clickDialogButton(user, within(dialog2).getByRole("button", { name: "Delete" }));
    await waitFor(() => expect(deleted).toEqual(["deleted"]));
    expect(screen.queryByRole("dialog", { name: "Delete transaction?" })).toBeNull();
    fireEvent.click(document.querySelector("#trigger-form-delete") as HTMLButtonElement);
    expect(screen.queryByRole("dialog", { name: "Delete transaction?" })).toBeNull();
    releaseDelete();
    await waitFor(() => expect(onClose).toHaveBeenCalledTimes(1));
    expect(deleted).toEqual(["deleted"]);
    expect(browserConfirm).not.toHaveBeenCalled();
    panelView.unmount();

    // Also verify direct renderForm delete cancel does not send DELETE.
    const form = await renderForm({
      book: ONE_OF_EACH,
      transaction: { id: 7, type: "Deposit", from_account_id: 99, to_account_id: 1, amount: "500" },
    });
    expect(document.querySelectorAll("#trigger-form-delete")).toHaveLength(1);
    fireEvent.click(document.querySelector("#trigger-form-delete") as HTMLButtonElement);
    const d3 = await screen.findByRole("dialog", { name: "Delete transaction?" });
    await clickDialogButton(form.user, within(d3).getByRole("button", { name: "Cancel" }));
    expect(form.writes()).toEqual([]);
  });

  it("8. LedgerReview hourly prices uses wide styled dialog for ticked and whole-year applies", async () => {
    const browserConfirm = vi.spyOn(window, "confirm");
    const answer: LedgerReviewResponse = {
      timezone: "UTC",
      total: 1,
      reminders: 0,
      recalc_error: null,
      checks: [{
        key: "day_priced_values",
        kind: "check",
        title: "Values priced at the day's price that the hour would change",
        action: "Apply.",
        explanation: ["Hourly prices differ."],
        count: 1,
        items: [{
          id: 42, date: "2024-03-01 12:00", type: "Transfer", purpose: null, source: null,
          amount: "0.10000000", unit: "BTC", accounts: ["Wallet", "Exchange BTC"],
          issue: "Priced at the day.", change: "Fee value $6.00 → $5.00.", year: 2024,
        }],
        years: [{
          year: 2024, count: 1, listed: 1, ids: [42],
          income: "0.00", basis: "0.00", proceeds: "0.00", gift_values: "0.00", fees: "-1.00",
        }],
      }],
    };
    vi.spyOn(api, "get").mockResolvedValue({ data: answer });
    const post = vi.spyOn(api, "post").mockResolvedValue({
      data: { changed: [{ id: 42 }], backup: "before-hourly.db", recalculated: true },
    });

    const user = userEvent.setup();
    render(
      <ConfirmProvider>
        <LedgerReview />
      </ConfirmProvider>,
    );
    await screen.findByText(/Dates in UTC/);

    // Tick the row and click Apply to the ticked ones -> Cancel keeps checkbox ticked; Confirm posts & unticks.
    const checkbox = screen.getByRole("checkbox") as HTMLInputElement;
    await user.click(checkbox);
    expect(checkbox.checked).toBe(true);
    await user.click(screen.getByRole("button", { name: "Apply to the ticked ones" }));
    const tickedDialog = await screen.findByRole("dialog", { name: "Apply hourly prices?" });
    expect(tickedDialog.className).not.toContain("dialog-narrow");
    expect(within(tickedDialog).getByText(
      "Change the 1 ticked transaction to the values shown and recalculate the ledger?",
    )).toBeTruthy();
    expect(within(tickedDialog).getByText(
      "This changes their tax figures. A backup copy of the database is made first.",
    )).toBeTruthy();
    await clickDialogButton(user, within(tickedDialog).getByRole("button", { name: "Cancel" }));
    expect(post).not.toHaveBeenCalled();
    expect(checkbox.checked).toBe(true);

    await user.click(screen.getByRole("button", { name: "Apply to the ticked ones" }));
    const tickedDialog2 = await screen.findByRole("dialog", { name: "Apply hourly prices?" });
    await clickDialogButton(user, within(tickedDialog2).getByRole("button", { name: "Apply" }));
    await waitFor(() => expect(post).toHaveBeenCalledWith("/review/hourly-prices", { ids: [42] }));
    await waitFor(() => expect((screen.getByRole("checkbox") as HTMLInputElement).checked).toBe(false));

    // Whole year button shows the exact tax-year totals and filed-return warning; Confirm posts /review/hourly-prices.
    await user.click(screen.getByRole("button", { name: "Apply to all of 2024" }));
    const yearDialog = await screen.findByRole("dialog", { name: "Apply hourly prices?" });
    expect(within(yearDialog).getByText(
      "Change the 1 transaction of 2024 to the price of their hour (that day's where there's none) and recalculate the ledger?",
    )).toBeTruthy();
    expect(within(yearDialog).getByText(
      "This changes 2024's totals: fee values −$1.00. If you already filed 2024, these are figures on a filed return: whether to amend is a question for a tax professional. A backup copy of the database is made first.",
    )).toBeTruthy();
    await clickDialogButton(user, within(yearDialog).getByRole("button", { name: "Apply" }));
    await waitFor(() => expect(post).toHaveBeenCalledWith("/review/hourly-prices", { year: 2024 }));
    expect(browserConfirm).not.toHaveBeenCalled();
  });

  it("9a. ConnectAiSetting Mac mode reset AI key uses styled dialog", async () => {
    const browserConfirm = vi.spyOn(window, "confirm");
    const calls: string[] = [];
    const state = { mode: "mac" as const, on: true, has_key: true, key_file: "/tmp/mcp.json" as string | null };
    api.defaults.adapter = answers((config) => {
      calls.push(`${config.method?.toUpperCase()} ${config.url}`);
      if (config.url === "/health") return [200, { version: "2.0.5" }];
      if (config.url === "/settings/ai-access" && config.method === "get") return [200, state];
      if (config.url === "/settings/ai-access/reset-key") return [200, state];
      return [200, state];
    });

    const user = userEvent.setup();
    render(
      <ToastProvider>
        <ConfirmProvider>
          <ConnectAiSetting />
        </ConfirmProvider>
      </ToastProvider>,
    );

    const resetBtn = await screen.findByRole("button", { name: "Reset key" });
    await user.click(resetBtn);
    const resetDialog = await screen.findByRole("dialog", { name: "Reset AI key?" });
    expect(within(resetDialog).getByText(
      "Reset the AI key? Copies of the old key stop working. Your AI app keeps working (it reads the new key).",
    )).toBeTruthy();
    await clickDialogButton(user, within(resetDialog).getByRole("button", { name: "Cancel" }));
    expect(calls.filter((c) => c.includes("reset-key"))).toEqual([]);

    await user.click(resetBtn);
    const resetDialog2 = await screen.findByRole("dialog", { name: "Reset AI key?" });
    await clickDialogButton(user, within(resetDialog2).getByRole("button", { name: "Reset key" }));
    await waitFor(() => expect(calls).toContain("POST /settings/ai-access/reset-key"));
    expect(browserConfirm).not.toHaveBeenCalled();
  });

  it("9b. ConnectAiSetting server mode replace and revoke AI key use styled dialogs (first Create asks nothing)", async () => {
    const browserConfirm = vi.spyOn(window, "confirm");
    const calls: string[] = [];
    let state = { mode: "server" as const, on: true, has_key: true, key_file: null as string | null };
    api.defaults.adapter = answers((config) => {
      calls.push(`${config.method?.toUpperCase()} ${config.url}`);
      if (config.url === "/health") return [200, { version: "2.0.5" }];
      if (config.url === "/settings/ai-access" && config.method === "get") return [200, state];
      if (config.url === "/settings/ai-key" && config.method === "post") {
        state = { ...state, has_key: true };
        return [200, { ...state, key: "secret-key-123" }];
      }
      if (config.url === "/settings/ai-key" && config.method === "delete") {
        state = { ...state, has_key: false };
        return [200, state];
      }
      return [200, state];
    });

    const user = userEvent.setup();
    render(
      <ToastProvider>
        <ConfirmProvider>
          <ConnectAiSetting />
        </ConfirmProvider>
      </ToastProvider>,
    );
    const newKeyBtn = await screen.findByRole("button", { name: "New key" });
    await user.click(newKeyBtn);
    const newDialog = await screen.findByRole("dialog", { name: "New AI key?" });
    expect(within(newDialog).getByText(
      "Make a new AI key? Your AI app stops working until you paste the new key into it.",
    )).toBeTruthy();
    await clickDialogButton(user, within(newDialog).getByRole("button", { name: "Cancel" }));
    expect(calls.filter((c) => c === "POST /settings/ai-key")).toEqual([]);

    await user.click(newKeyBtn);
    const newDialog2 = await screen.findByRole("dialog", { name: "New AI key?" });
    await clickDialogButton(user, within(newDialog2).getByRole("button", { name: "New key" }));
    await waitFor(() => expect(calls).toContain("POST /settings/ai-key"));

    const revokeBtn = screen.getByRole("button", { name: "Revoke" });
    await user.click(revokeBtn);
    const revokeDialog = await screen.findByRole("dialog", { name: "Revoke AI key?" });
    expect(within(revokeDialog).getByText(
      "Revoke the AI key? Your AI app can't use BitcoinTX until you create a new key.",
    )).toBeTruthy();
    expect(within(revokeDialog).getByRole("button", { name: "Revoke key" }).className).toContain("btn-danger");
    await clickDialogButton(user, within(revokeDialog).getByRole("button", { name: "Cancel" }));
    expect(calls.filter((c) => c === "DELETE /settings/ai-key")).toEqual([]);

    await user.click(revokeBtn);
    const revokeDialog2 = await screen.findByRole("dialog", { name: "Revoke AI key?" });
    await clickDialogButton(user, within(revokeDialog2).getByRole("button", { name: "Revoke key" }));
    await waitFor(() => expect(calls).toContain("DELETE /settings/ai-key"));

    // Now has_key is false: Create AI key asks no confirmation dialog.
    const createBtn = await screen.findByRole("button", { name: "Create AI key" });
    await user.click(createBtn);
    expect(screen.queryByRole("dialog")).toBeNull();
    await waitFor(() => expect(calls.filter((c) => c === "POST /settings/ai-key")).toHaveLength(2));
    expect(browserConfirm).not.toHaveBeenCalled();
  });
});
