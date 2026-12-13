// The importer for any exchange's file (B5b, #567), in Settings' "Import
// from an exchange": the list offers River and "Other exchange CSV" alone
// (#1131), and another exchange's file is matched, every fee and time-zone
// question answered, previewed, its mapping saved, imported and found
// again. The files are made up.
import { test, expect, answerConfirm, listTx, openSection, SAVE_ANYWAY } from "./fixtures";
import type { Locator, Page } from "@playwright/test";

const OTHER_CSV = "Other exchange CSV (match its columns)";

// The six rows the hidden Kraken mapping reads from testdata/exchange_files/kraken_ledgers.csv, as a plain file
const KRAKEN_STYLE = [
  "Date (UTC),Type,BTC,USD,Fee,Fee Currency",
  "2025-01-03 10:15:30,Buy,0.00500000,500.00,1.30,USD",
  "2025-02-10 08:00:00,Sell,0.00200000,210.00,0.55,USD",
  "2025-02-15 12:30:00,Buy,0.00098000,100.00,1.49,USD",
  "2025-03-01 09:05:00,Withdrawal,0.00200000,,0.00001500,BTC",
  "2025-03-05 18:45:00,Deposit,0.00100000,,,",
  "2025-03-13 00:00:00,Reward,0.00000123,,,",
].join("\n") + "\n";

const OTHER_EXCHANGE = [
  "Exported by Example Exchange",
  "When,Type,Coins,Dollars,Charge,Charge In,Ref,State",
  "2025-04-01 09:00,Bought,0.01000000,\"1,010.00\",10.00,USD,r-1,done",
  "2025-04-03 09:00,Withdrew,0.00200000,,0.00001000,BTC,r-3,done",
  "2025-04-04 09:00,Bought,0.01000000,\"1,010.00\",10.00,USD,r-4,waiting",
].join("\n") + "\n";

async function openImport(page: Page) {
  await page.getByRole("link", { name: "Settings" }).click();
  return openSection(page, "Import from an exchange");
}

/** Answer one of the matcher's fee questions: each has its own Yes and No. */
async function answer(card: Locator, question: string, reply: string) {
  await card.getByRole("group", { name: question }).getByLabel(reply, { exact: true }).check();
}

/** Click Import of `count` rows, confirming the styled dialog and the past-year warning when it asks (the samples' rows are dated 2025). */
async function importRows(page: Page, count: number, exchangeName: string) {
  const card = page.getByRole("region", { name: "Import from an exchange" });
  await card.getByRole("button", { name: `Import ${count} Transaction(s)` }).click();
  await answerConfirm(
    page,
    "Import transactions?",
    "Import",
    `Import ${count} transaction(s) from ${exchangeName} into your ledger?`,
  );
  const saveAnyway = page.getByRole("button", { name: SAVE_ANYWAY });
  const imported = page.getByText(new RegExp(`Imported ${count} transaction`, "i"));
  await expect.poll(async () => (await saveAnyway.isVisible()) || (await imported.isVisible())).toBe(true);
  if (await saveAnyway.isVisible()) await saveAnyway.click();
  await expect(imported).toBeVisible();
}

test("the list offers River and Other exchange CSV; a Kraken-style file is matched, imported and found again", async ({ authedPage: page }) => {
  const card = await openImport(page);
  await expect(card.getByText(/This adds transactions to the ledger you already have\./)).toBeVisible();
  // No ready-made mapping but River's: the others wait for a real export to be checked against (#1131)
  await expect(card.getByLabel("Exchange file").locator("option")).toHaveText(["River", OTHER_CSV]);
  await card.getByLabel("Exchange file").selectOption({ label: OTHER_CSV });
  await card.getByLabel("Exchange CSV file").setInputFiles({
    name: "kraken2025.csv", mimeType: "text/csv", buffer: Buffer.from(KRAKEN_STYLE),
  });
  // Each column is guessed from its name, and "Buy" and "Sell" from the words
  for (const [label, column] of [["Date", "Date (UTC)"], ["Kind of row", "Type"], ["Bitcoin amount", "BTC"],
    ["Dollar amount (if any)", "USD"], ["Fee (if any)", "Fee"], ["Fee currency (if any)", "Fee Currency"]]) {
    await expect(card.getByLabel(label, { exact: true })).toHaveValue(column);
  }
  await expect(card.getByLabel("“Buy” is")).toHaveValue("buy");
  await expect(card.getByLabel("“Sell” is")).toHaveValue("sell");
  await expect(card.getByRole("status")).toHaveText("Still to answer: A buy's fee, A sell's fee.");
  // The column's name says UTC; nothing else is answered for the owner
  await expect(card.getByLabel("What time zone are the file's times in?")).toHaveValue("UTC");
  await expect(card.getByText("Set from the column name")).toBeVisible();
  await expect(card.getByLabel("Numbers are written")).toHaveCount(0);
  await expect(card.getByLabel("Dates are written")).toHaveCount(0);
  await card.getByLabel("“Withdrawal” is").selectOption("send");
  await card.getByLabel("“Deposit” is").selectOption("receive");
  await card.getByLabel("“Reward” is").selectOption("reward");
  await expect(card.getByRole("status")).toHaveText("Still to answer: A buy's fee, A sell's fee, A send's network fee.");
  await expect(card.getByRole("button", { name: "Preview" })).toBeDisabled();
  await answer(card, "Does a buy's dollar amount already include its fee?", "No, the fee is on top");
  await answer(card, "Does a sell's dollar amount already have its fee taken out?", "No, the fee still comes out");
  await answer(card, "Does a send's bitcoin amount include the network fee?", "No, the fee is on top");
  await expect(card.getByRole("status")).toHaveCount(0);

  // A mapping of the owner's may take the name of a ready-made one the list doesn't offer
  await card.getByLabel("Mapping's name").fill("Kraken");
  await card.getByRole("button", { name: "Save this mapping" }).click();
  await expect(page.getByText("Saved “Kraken”.")).toBeVisible();
  await card.getByRole("button", { name: "Preview" }).click();
  await expect(card.getByText("6 rows in file")).toBeVisible();
  await expect(card.getByText("6 new")).toBeVisible();

  page.on("dialog", () => { throw new Error("no browser confirm any more"); });
  await importRows(page, 6, "Kraken");
  const saved = await listTx(page.request);
  const buy = saved.find((t) => t.type === "Buy" && Number(t.amount) === 0.005)!;
  expect([Number(buy.cost_basis_usd), Number(buy.fee_amount)]).toEqual([500, 1.3]);

  // The same file again: everything is already in the ledger
  await card.getByLabel("Kraken CSV file").setInputFiles({
    name: "kraken2025.csv", mimeType: "text/csv", buffer: Buffer.from(KRAKEN_STYLE),
  });
  await card.getByRole("button", { name: "Preview" }).click();
  await expect(card.getByText("6 already in ledger")).toBeVisible();
  await expect(card.getByText("0 new")).toBeVisible();
});

test("another exchange's file: its columns matched, its questions answered, previewed, and the mapping saved", async ({ authedPage: page }) => {
  const card = await openImport(page);
  await card.getByLabel("Exchange file").selectOption({ label: OTHER_CSV });
  await card.getByLabel("Exchange CSV file").setInputFiles({
    name: "example.csv", mimeType: "text/csv", buffer: Buffer.from(OTHER_EXCHANGE),
  });
  await expect(card.getByRole("table", { name: "The file's first rows" })).toContainText("1,010.00");
  // "Type", "State" and "Ref" are guessed from their names; the rest the owner says, the time zone too
  await expect(card.getByLabel("Kind of row", { exact: true })).toHaveValue("Type");
  await expect(card.getByLabel("What time zone are the file's times in?")).toHaveValue("");
  // The Status column matched, its completed status is asked: none ticked would read every row (#1145)
  await expect(card.getByRole("status")).toHaveText("Still to answer: Date, Bitcoin amount, A completed row's status, Time zone.");
  await expect(card.getByText("Tick each status that means a row completed: the rows of any other status are left out. "
    + "If every row counts, match no Status column.")).toBeVisible();
  await expect(card.getByRole("button", { name: "Preview" })).toBeDisabled();
  await card.getByLabel("Date", { exact: true }).selectOption("When");
  await card.getByLabel("Bitcoin amount", { exact: true }).selectOption("Coins");
  await card.getByLabel("Dollar amount (if any)", { exact: true }).selectOption("Dollars");
  // No fee question until a fee column is matched
  await expect(card.getByRole("group", { name: /fee/ })).toHaveCount(0);
  await card.getByLabel("Fee (if any)", { exact: true }).selectOption("Charge");
  await card.getByLabel("Fee currency (if any)", { exact: true }).selectOption("Charge In");
  await card.getByLabel("“Bought” is").selectOption("buy");
  await card.getByLabel("“Withdrew” is").selectOption("send");
  await expect(card.getByRole("status")).toHaveText(
    "Still to answer: A completed row's status, A buy's fee, A send's network fee, Time zone.");
  await card.getByLabel("done", { exact: true }).check();
  await expect(card.getByRole("status")).toHaveText("Still to answer: A buy's fee, A send's network fee, Time zone.");
  await expect(card.getByRole("button", { name: "Preview" })).toBeDisabled();
  await answer(card, "Does a buy's dollar amount already include its fee?", "Yes, it's the total I paid");
  await answer(card, "Does a send's bitcoin amount include the network fee?", "No, the fee is on top");
  await card.getByLabel("What time zone are the file's times in?").selectOption("UTC");
  await expect(card.getByRole("status")).toHaveCount(0);

  await card.getByRole("button", { name: "Preview" }).click();
  await expect(card.getByText("3 rows in file")).toBeVisible();
  await expect(card.getByText("2 new")).toBeVisible();
  await expect(card.getByText(/Row 5 is waiting, not completed/)).toBeVisible();

  await card.getByLabel("Mapping's name").fill("Example Exchange");
  await card.getByRole("button", { name: "Save this mapping" }).click();
  await expect(page.getByText("Saved “Example Exchange”.")).toBeVisible();
  await expect(card.getByLabel("Exchange file")).toHaveValue(/^own-\d+$/);
  await expect(card.getByLabel("Exchange file").locator("option", { hasText: "Example Exchange" })).toHaveCount(1);

  page.on("dialog", () => { throw new Error("no browser confirm any more"); });
  await card.getByRole("button", { name: "Preview" }).click();
  await importRows(page, 2, "Example Exchange");
  const buy = (await listTx(page.request)).find((t) => t.type === "Buy")!;
  // 1,010.00 paid with its 10.00 fee in it: 1,000.00 bought the coins
  expect([Number(buy.cost_basis_usd), Number(buy.fee_amount)]).toEqual([1000, 10]);
});
