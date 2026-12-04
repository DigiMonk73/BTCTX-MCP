// @vitest-environment jsdom
// River's Account activity file (#1130): no mapping reads it, so where its
// columns would be matched the card says the refusal the import gives, and
// offers neither the matcher nor a preview.
import "../../test/setup";
import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it, vi } from "vitest";
import api from "../../api";
import { ToastProvider } from "../../contexts/ToastContext";
import { MANY, ONE_OF_EACH } from "../../test/books";
import RiverImport from "../RiverImport";

const REFUSAL = "This is River's Account activity file. BitcoinTX reads the Bitcoin activity file instead: on " +
  "river.com, open Documents, make a custom statement, and choose Bitcoin activity as the document type.";
const OWN: OwnMapping = {
  name: "River by hand", columns: { date: "Date", kind: "Transaction Type", btc: "Received Amount" },
  kinds: { Buy: "buy" }, zone: "UTC", dollars_after_fee: [], send_fee_included: false, decimal_comma: false,
  day_first: false, btc_assets: ["BTC"], done: [],
};
const MAPPINGS: ExchangeMapping[] = [
  { id: "river", name: "River", ready_made: true, help: "", checked: true },
  { id: "own-1", name: "River by hand", ready_made: false, help: "", checked: true, mapping: OWN },
];
const COLUMNS: FileColumnsResponse = {
  header_row: 1, columns: ["Date", "Transaction Type", "Received Amount"],
  samples: [["2025-01-06 15:30:00", "Buy", "0.002"]],
  values: { Date: ["2025-01-06 15:30:00"], "Transaction Type": ["Buy"], "Received Amount": ["0.002"] },
  looks_like: null,
};
const FILE = new File(["a"], "river.csv", { type: "text/csv" });

function card(columns: FileColumnsResponse, book?: AccountBook) {
  vi.restoreAllMocks();
  vi.spyOn(api, "get").mockResolvedValue({ data: { mappings: MAPPINGS } });
  const post = vi.spyOn(api, "post").mockImplementation(async (url) => {
    if (url === "/import/exchange/columns") return { data: columns };
    throw new Error(`unexpected ${url}`);
  });
  render(<ToastProvider><RiverImport onPreviewShown={() => undefined} book={book} /></ToastProvider>);
  return { user: userEvent.setup(), post };
}

async function chosen(user: ReturnType<typeof userEvent.setup>, option: string, input: string) {
  await screen.findByRole("option", { name: option });
  await user.selectOptions(screen.getByLabelText("Exchange file"), option);
  await user.upload(screen.getByLabelText(input), FILE);
}

describe("River's Account activity file on the import's card", () => {
  it("is refused where its columns would be matched, with no matcher and no preview", async () => {
    const { user, post } = card({ ...COLUMNS, refused: REFUSAL });
    await chosen(user, "Another exchange: match its columns", "Exchange CSV file");
    const refusal = await screen.findByRole("alert");
    expect(refusal.textContent).toBe(REFUSAL);
    expect(screen.queryByLabelText("Date")).toBeNull();
    expect(screen.queryByLabelText("Mapping's name")).toBeNull();
    const preview = screen.getByRole("button", { name: "Preview" }) as HTMLButtonElement;
    expect(preview.disabled).toBe(true);
    // Why it can't be clicked is the refusal, for a screen reader too
    expect(preview.getAttribute("aria-describedby")).toBe(refusal.id);
    expect(post.mock.calls.map(([url]) => url)).toEqual(["/import/exchange/columns"]);
  });

  it("says both why Preview waits, with the file's exchange still to choose", async () => {
    const twoExchanges = [...ONE_OF_EACH, ...MANY.filter((a) => a.exchange === "Kraken")];
    const { user } = card({ ...COLUMNS, refused: REFUSAL }, twoExchanges);
    await chosen(user, "Another exchange: match its columns", "Exchange CSV file");
    const refusal = await screen.findByRole("alert");
    const waiting = screen.getByText("Choose the exchange first.");
    expect(screen.getByRole("button", { name: "Preview" }).getAttribute("aria-describedby"))
      .toBe(`${waiting.id} ${refusal.id}`);
  });

  it("is refused for a mapping saved earlier too, whose columns it has", async () => {
    const { user } = card({ ...COLUMNS, refused: REFUSAL });
    await chosen(user, "River by hand", "River by hand CSV file");
    expect((await screen.findByRole("alert")).textContent).toBe(REFUSAL);
    expect(screen.queryByLabelText("Date")).toBeNull();
    expect((screen.getByRole("button", { name: "Preview" }) as HTMLButtonElement).disabled).toBe(true);
    // The mapping itself is the owner's to keep or delete
    expect(screen.getByRole("button", { name: "Delete this mapping" })).toBeTruthy();
  });

  it("says beside River's file which one to download, without River's menus click by click", async () => {
    card(COLUMNS);
    expect(screen.getByText(/^Download your Bitcoin activity CSV from river\.com, then upload it here\. Transactions/))
      .toBeTruthy();
  });

  it("leaves any other file's matcher and preview as they were", async () => {
    const { user } = card(COLUMNS);
    await chosen(user, "River by hand", "River by hand CSV file");
    expect(await screen.findByLabelText("Date")).toBeTruthy();
    expect(screen.queryByRole("alert")).toBeNull();
    const preview = screen.getByRole("button", { name: "Preview" }) as HTMLButtonElement;
    expect(preview.disabled).toBe(false);
    expect(preview.hasAttribute("aria-describedby")).toBe(false);
  });
});
