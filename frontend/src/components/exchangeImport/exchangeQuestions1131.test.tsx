// @vitest-environment jsdom
// #1131: the column matcher asks how the file writes its fees, its times,
// and (only when its own values leave them unclear) its numbers and dates,
// with no answer picked; Preview waits for every answer. The exchange
// import and Data Management's import each say what the other is for.
import "../../test/setup";
import React, { useState } from "react";
import { fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it, vi } from "vitest";
import api from "../../api";
import { ConfirmProvider } from "../../contexts/ConfirmContext";
import { ToastProvider } from "../../contexts/ToastContext";
import { clickDialogButton } from "../../test/clickDialogButton";
import { draftFrom, emptyDraft, type Draft } from "../../utils/exchangeMapping";
import DataManagement from "../DataManagement";
import RiverImport from "../RiverImport";
import ColumnMatcher from "./ColumnMatcher";

const FILE: FileColumnsResponse = {
  header_row: 1,
  columns: ["When", "Date (UTC)", "Type", "Coins", "Dollars", "Charge"],
  samples: [["2025-04-01 09:00", "2025-04-01 14:00", "Bought", "0.01", "1,010.00", "10.00"]],
  values: { Type: ["Bought", "Sold", "Withdrew"] },
  looks_like: null,
  numbers: { Coins: "point", Dollars: "point", Charge: "point" },
};
const MATCHED: Draft = {
  ...emptyDraft(), columns: { date: "When", kind: "Type", btc: "Coins", usd: "Dollars", fee: "Charge" },
  kinds: { Bought: "buy", Sold: "sell", Withdrew: "send" },
};
const QUESTIONS = [
  ["Does a buy's dollar amount already include its fee?", "Yes, it's the total I paid", "No, the fee is on top"],
  ["Does a sell's dollar amount already have its fee taken out?", "Yes, it's what I received", "No, the fee still comes out"],
  ["Does a send's bitcoin amount include the network fee?", "Yes", "No, the fee is on top"],
];
const ZONE = "What time zone are the file's times in?";

const Matcher: React.FC<{ start?: Draft; file?: FileColumnsResponse; seen?: (draft: Draft) => void }> = (
  { start = MATCHED, file = FILE, seen = () => {} },
) => {
  const [draft, setDraft] = useState<Draft>(start);
  return (
    <ColumnMatcher file={file} draft={draft} disabled={false} saving={false}
      onChange={(next) => { setDraft(next); seen(next); }} onSave={() => {}} />
  );
};

describe("the matcher's fee questions", () => {
  it("are asked in these words, each with its two answers and neither picked", () => {
    render(<Matcher />);
    for (const [asks, yes, no] of QUESTIONS) {
      const answers = within(screen.getByRole("group", { name: asks })).getAllByRole("radio") as HTMLInputElement[];
      expect(answers.map((a) => a.labels?.[0].textContent)).toEqual([yes, no]);
      expect(answers.map((a) => a.checked)).toEqual([false, false]);
    }
    expect(screen.getByRole("status").textContent).toBe(
      "Still to answer: A buy's fee, A sell's fee, A send's network fee, Time zone.");
  });

  it("aren't asked while no fee column is matched", () => {
    render(<Matcher start={{ ...MATCHED, columns: { ...MATCHED.columns, fee: "" } }} />);
    expect(screen.queryAllByRole("radio")).toEqual([]);
    expect(screen.getByRole("status").textContent).toBe("Still to answer: Time zone.");
  });

  it("take the owner's yes or no, and the reminder goes once each is answered", async () => {
    const seen = vi.fn();
    const user = userEvent.setup();
    render(<Matcher seen={seen} />);
    await user.click(within(screen.getByRole("group", { name: QUESTIONS[0][0] })).getByLabelText(QUESTIONS[0][1]));
    await user.click(within(screen.getByRole("group", { name: QUESTIONS[1][0] })).getByLabelText(QUESTIONS[1][2]));
    await user.click(within(screen.getByRole("group", { name: QUESTIONS[2][0] })).getByLabelText(QUESTIONS[2][2]));
    expect(seen.mock.lastCall?.[0]).toMatchObject({ buyAfterFee: true, sellAfterFee: false, sendFeeIncluded: false });
    expect(screen.getByRole("status").textContent).toBe("Still to answer: Time zone.");
    await user.selectOptions(screen.getByLabelText(ZONE), "UTC");
    expect(screen.queryByRole("status")).toBeNull();
  });
});

describe("the matcher's time zone", () => {
  it("starts on Choose…, then UTC and this computer's zone, with its hint", () => {
    render(<Matcher />);
    const select = screen.getByLabelText(ZONE) as HTMLSelectElement;
    expect(select.value).toBe("");
    expect(Array.from(select.options).slice(0, 2).map((o) => o.text)).toEqual(["Choose…", "UTC"]);
    expect(Array.from(select.options).map((o) => o.text)).toContain("Each date says its own zone");
    expect(screen.getByText("Most exchanges use UTC. A column named like 'Date (UTC)' says so, and a date that shows "
      + "its own zone is read in it.")).toBeTruthy();
    expect(screen.queryByText("Set from the column name")).toBeNull();
  });

  it("is UTC, and says where from, when the date's column is named for it", () => {
    render(<Matcher start={{ ...MATCHED, columns: { ...MATCHED.columns, date: "Date (UTC)", fee: "" } }} />);
    expect((screen.getByLabelText(ZONE) as HTMLSelectElement).value).toBe("UTC");
    expect(screen.getByText("Set from the column name")).toBeTruthy();
    expect(screen.queryByRole("status")).toBeNull();
    fireEvent.change(screen.getByLabelText(ZONE), { target: { value: "America/Chicago" } });
    expect(screen.queryByText("Set from the column name")).toBeNull();
  });

  it("shows a saved mapping's zone even where the browser doesn't list it", () => {
    render(<Matcher start={{ ...MATCHED, zone: "Antarctica/Troll" }} />);
    expect((screen.getByLabelText(ZONE) as HTMLSelectElement).value).toBe("Antarctica/Troll");
  });
});

describe("the matcher's number and date questions", () => {
  it("aren't asked when the file's own values settle them", () => {
    render(<Matcher file={{ ...FILE, date_orders: { When: "month" } }} />);
    expect(screen.queryByLabelText("Numbers are written")).toBeNull();
    expect(screen.queryByLabelText("Dates are written")).toBeNull();
  });

  it("are asked, with no answer picked, when the file's values leave them unclear", () => {
    const seen = vi.fn();
    const unclear = { ...FILE, numbers: { Coins: "point", Dollars: "unclear" }, date_orders: { When: "unclear" } } as const;
    render(<Matcher file={unclear} start={{ ...MATCHED, columns: { ...MATCHED.columns, fee: "" }, zone: "UTC" }} seen={seen} />);
    const numbers = screen.getByLabelText("Numbers are written") as HTMLSelectElement;
    const dates = screen.getByLabelText("Dates are written") as HTMLSelectElement;
    expect([numbers.value, dates.value]).toEqual(["", ""]);
    expect(Array.from(dates.options).map((o) => o.text)).toEqual([
      "Choose…", "Month first (04/01/2025 is April 1)", "Day first (04/01/2025 is 4 January)"]);
    expect(screen.getByRole("status").textContent).toBe(
      "Still to answer: How numbers are written, How dates are written.");
    fireEvent.change(numbers, { target: { value: "comma" } });
    fireEvent.change(dates, { target: { value: "day" } });
    expect(seen.mock.lastCall?.[0]).toMatchObject({ decimalComma: true, dayFirst: true });
    expect(screen.queryByRole("status")).toBeNull();
  });

  it("show a saved mapping's own answers, whatever the file's values say", () => {
    const saved: OwnMapping = {
      name: "Example Exchange", columns: { date: "When", kind: "Type", btc: "Coins", usd: "Dollars" },
      kinds: { Bought: "buy" }, zone: "UTC", dollars_after_fee: [], send_fee_included: false, decimal_comma: true,
      day_first: true, btc_assets: ["BTC"], done: [],
    };
    render(<Matcher file={{ ...FILE, date_orders: { When: "month" } }} start={draftFrom(saved)} />);
    expect((screen.getByLabelText("Numbers are written") as HTMLSelectElement).value).toBe("comma");
    expect((screen.getByLabelText("Dates are written") as HTMLSelectElement).value).toBe("day");
    expect(screen.queryByRole("status")).toBeNull();
  });
});

describe("the matcher's Save", () => {
  const save = () => screen.getByRole("button", { name: "Save this mapping" }) as HTMLButtonElement;

  it("waits, like Preview, for every answer: a mapping is never saved with one nobody gave", async () => {
    const user = userEvent.setup();
    render(<Matcher start={{ ...MATCHED, name: "Example Exchange", kinds: { Bought: "buy" } }} />);
    expect(screen.getByRole("status").textContent).toBe("Still to answer: A buy's fee, Time zone.");
    expect(save().disabled).toBe(true);
    await user.click(screen.getByLabelText("No, the fee is on top"));
    expect(save().disabled).toBe(true);
    await user.selectOptions(screen.getByLabelText(ZONE), "UTC");
    expect(save().disabled).toBe(false);
    await user.selectOptions(screen.getByLabelText(ZONE), "");
    expect(save().disabled).toBe(true);
  });
});

const PREVIEW = {
  success: true, total_rows: 1, new_count: 1, matched_count: 0, discrepancy_count: 0, errors: [], warnings: [],
  past_years_dated: [],
  proposals: [{
    row_number: 2, date: "2025-04-01T09:00:00Z", type: "Buy", from_account: "Exchange USD", to_account: "Exchange BTC",
    amount: "0.01", cost_basis_usd: "1000.00", type_choices: [], funding_choices: ["Bank", "Exchange USD"],
    basis_autofilled: false, status: "new",
  }],
};

function card(columns: FileColumnsResponse = { ...FILE, values: { Type: ["Bought"] } }) {
  vi.restoreAllMocks();
  const mappings = { data: { mappings: [{ id: "river", name: "River", ready_made: true, help: "" }] } };
  vi.spyOn(api, "get").mockResolvedValue(mappings);
  const post = vi.spyOn(api, "post").mockImplementation(async (url) => ({
    data: url === "/import/exchange/columns" ? columns : PREVIEW }));
  render(<ToastProvider><RiverImport onPreviewShown={() => undefined} /></ToastProvider>);
  return { user: userEvent.setup(), post };
}

describe("the import's card", () => {
  it("says it adds to the ledger in use, and where a new ledger starts", () => {
    card();
    expect(screen.getByText("This adds transactions to the ledger you already have. To start a new, empty ledger "
      + "from BitcoinTX's own CSV or its template, use Data Management.")).toBeTruthy();
  });

  it("offers another exchange's CSV by its new name, with what happens next", async () => {
    const { user } = card();
    await user.selectOptions(screen.getByLabelText("Exchange file"),
      await screen.findByRole("option", { name: "Other exchange CSV (match its columns)" }));
    expect(screen.getByText("Choose the file, then say which column holds what. The file needs one row per "
      + "transaction. Nothing is saved until you've checked the preview, and you can save the matching for next time.")).toBeTruthy();
  });

  it("keeps Preview off until every question is answered, then sends the answers", async () => {
    const { user, post } = card();
    await user.selectOptions(screen.getByLabelText("Exchange file"),
      await screen.findByRole("option", { name: "Other exchange CSV (match its columns)" }));
    await user.upload(screen.getByLabelText("Exchange CSV file"), new File(["a"], "x.csv", { type: "text/csv" }));
    await user.selectOptions(await screen.findByLabelText("Date"), "When");
    await user.selectOptions(screen.getByLabelText("Bitcoin amount"), "Coins");
    await user.selectOptions(screen.getByLabelText("Dollar amount (if any)"), "Dollars");
    await user.selectOptions(screen.getByLabelText("Fee (if any)"), "Charge");
    const previewButton = screen.getByRole("button", { name: "Preview" }) as HTMLButtonElement;
    expect(screen.getByRole("status").textContent).toBe("Still to answer: A buy's fee, Time zone.");
    expect(previewButton.disabled).toBe(true);
    // The line that says why is the button's description
    expect(previewButton.getAttribute("aria-describedby")).toBe(screen.getByRole("status").id);
    await user.click(screen.getByLabelText("Yes, it's the total I paid"));
    expect(previewButton.disabled).toBe(true);
    await user.selectOptions(screen.getByLabelText(ZONE), "UTC");
    expect(previewButton.disabled).toBe(false);
    expect(previewButton.getAttribute("aria-describedby")).toBeNull();
    await user.click(previewButton);
    const sent = post.mock.calls.find(([url]) => url === "/import/exchange/preview")!;
    expect(JSON.parse(String((sent[1] as FormData).get("mapping")))).toMatchObject({
      zone: "UTC", dollars_after_fee: ["buy"], send_fee_included: false, decimal_comma: false, day_first: false });
  });

  it("drops a preview when an answer is taken back, even one the mapping would send the same without", async () => {
    const unclear = { ...FILE, values: { Type: ["Bought"] }, numbers: { Coins: "point" as const, Dollars: "unclear" as const } };
    const { user } = card(unclear);
    await user.selectOptions(screen.getByLabelText("Exchange file"),
      await screen.findByRole("option", { name: "Other exchange CSV (match its columns)" }));
    await user.upload(screen.getByLabelText("Exchange CSV file"), new File(["a"], "x.csv", { type: "text/csv" }));
    await user.selectOptions(await screen.findByLabelText("Date"), "Date (UTC)");
    await user.selectOptions(screen.getByLabelText("Bitcoin amount"), "Coins");
    await user.selectOptions(screen.getByLabelText("Dollar amount (if any)"), "Dollars");
    await user.selectOptions(screen.getByLabelText("Numbers are written"), "point");
    await user.click(screen.getByRole("button", { name: "Preview" }));
    expect(await screen.findByRole("button", { name: "Import 1 Transaction(s)" })).toBeTruthy();
    // "1,234.56" is what an unanswered question is sent as: the mapping is the same, the answer is gone
    await user.selectOptions(screen.getByLabelText("Numbers are written"), "");
    expect(screen.queryByRole("button", { name: "Import 1 Transaction(s)" })).toBeNull();
    expect((screen.getByRole("button", { name: "Preview" }) as HTMLButtonElement).disabled).toBe(true);
  });
});

describe("deleting a mapping", () => {
  it("drops a preview made while the delete was on its way: it read the file by the deleted mapping", async () => {
    vi.restoreAllMocks();
    const own: OwnMapping = {
      name: "Example Exchange", columns: { date: "When", kind: "Type", btc: "Coins", usd: "Dollars" },
      kinds: { Bought: "buy" }, zone: "UTC", dollars_after_fee: [], send_fee_included: false, decimal_comma: false,
      day_first: false, btc_assets: ["BTC"], done: [],
    };
    const listed = [{ id: "river", name: "River", ready_made: true, help: "" },
      { id: "own-1", name: "Example Exchange", ready_made: false, help: "", mapping: own }];
    const get = vi.spyOn(api, "get").mockResolvedValue({ data: { mappings: listed } });
    vi.spyOn(api, "post").mockImplementation(async (url) => ({
      data: url === "/import/exchange/columns" ? { ...FILE, values: { Type: ["Bought"] } } : PREVIEW }));
    let gone: (answer: { data: undefined }) => void = () => {};
    vi.spyOn(api, "delete").mockReturnValue(new Promise((resolve) => { gone = resolve; }));
    const browserConfirm = vi.spyOn(window, "confirm");
    render(
      <ToastProvider>
        <ConfirmProvider>
          <RiverImport onPreviewShown={() => undefined} />
        </ConfirmProvider>
      </ToastProvider>,
    );
    const user = userEvent.setup();
    await user.selectOptions(screen.getByLabelText("Exchange file"), await screen.findByRole("option", { name: "Example Exchange" }));
    await user.upload(screen.getByLabelText("Example Exchange CSV file"), new File(["a"], "x.csv", { type: "text/csv" }));
    await screen.findByLabelText("Mapping's name");
    await user.click(screen.getByRole("button", { name: "Delete this mapping" }));
    const dialog = await screen.findByRole("dialog", { name: "Delete mapping?" });
    await clickDialogButton(user, within(dialog).getByRole("button", { name: "Delete" }));
    expect(browserConfirm).not.toHaveBeenCalled();
    await user.click(screen.getByRole("button", { name: "Preview" }));
    expect(await screen.findByRole("button", { name: "Import 1 Transaction(s)" })).toBeTruthy();
    get.mockResolvedValue({ data: { mappings: [listed[0]] } });
    gone({ data: undefined });
    await waitFor(() => expect(screen.queryByRole("option", { name: "Example Exchange" })).toBeNull());
    await waitFor(() => expect(screen.queryByRole("button", { name: "Import 1 Transaction(s)" })).toBeNull());
  });
});

describe("Data Management's import", () => {
  it("says it is a fresh start, and where an exchange's transactions are added", () => {
    render(<DataManagement loading={false} setLoading={() => {}} setMessage={() => {}} />);
    expect(screen.getByText(/^A fresh start:/).textContent?.replace(/\s+/g, " ")).toBe(
      "A fresh start: loads BitcoinTX's own CSV (the template, or an export from Backup & Restore) into an empty "
      + "ledger, all rows or none. To add an exchange's transactions to the ledger you already have, use Import "
      + "from an exchange.");
  });
});
