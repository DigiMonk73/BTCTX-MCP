// Editing one field changes only that field; the time survives to the second
// in every timezone (the v0.9.1 bug shifted it by the UTC offset).
import { test, expect, answerConfirm, createTx, listTx, seedFunds, saveForm, DELETE_ANYWAY, type TxPayload } from "./fixtures";
import type { Page } from "@playwright/test";

// 03:04:05 UTC: the previous evening in Chicago, midday in Tokyo.
const TS = "2024-06-15T03:04:05Z";

const NUMERIC = ["amount", "fee_amount", "cost_basis_usd", "proceeds_usd", "gross_proceeds_usd",
  "realized_gain_usd", "fmv_usd"];

function normalize(tx: Record<string, unknown>) {
  const out: Record<string, unknown> = { ...tx };
  // The form sends 0 for fields it doesn't use, so an API-created null reads
  // back as 0 after a UI save (finding F5); treat them as the same here.
  for (const k of NUMERIC) out[k] = Number(out[k] ?? 0);
  out.timestamp = new Date(tx.timestamp as string).toISOString();
  delete out.updated_at;
  return out;
}

/** Open the most recently added transaction in the edit panel. */
async function openEdit(page: Page, type: string) {
  await page.getByRole("link", { name: "Transactions" }).click();
  await page.getByLabel("Sort transactions").selectOption("CREATION_DESC");
  const row = page.getByRole("listitem").first();
  await expect(row).toContainText(type);
  await row.getByRole("button", { name: "Edit" }).click();
  await expect(page.getByRole("heading", { name: "Edit Transaction" })).toBeVisible();
  await expect(page.getByLabel("Transaction Type")).toHaveValue(type);
  await expect(page.getByLabel("Transaction Type")).toBeDisabled();
}

const CASES: Array<{
  name: string;
  tx: TxPayload;
  field: string;
  value: string;
  changes: Record<string, unknown>;
}> = [
  {
    name: "Deposit (income): change the amount",
    tx: { type: "Deposit", timestamp: TS, from_account_id: 99, to_account_id: 2, amount: "0.01",
      cost_basis_usd: "600.00", source: "Income", fee_amount: "0", fee_currency: "BTC" },
    field: "Amount", value: "0.02", changes: { amount: 0.02 },
  },
  {
    name: "Withdrawal (spent): change the proceeds",
    tx: { type: "Withdrawal", timestamp: TS, from_account_id: 4, to_account_id: 99, amount: "0.1",
      proceeds_usd: "6000", purpose: "Spent", fee_amount: "0", fee_currency: "BTC" },
    field: "Proceeds (USD)", value: "6500",
    changes: { gross_proceeds_usd: 6500, proceeds_usd: 6500, realized_gain_usd: 4500 },
  },
  {
    name: "Transfer with a BTC fee: change the amount received",
    tx: { type: "Transfer", timestamp: TS, from_account_id: 4, to_account_id: 2, amount: "0.5",
      fee_amount: "0.0001", fee_currency: "BTC" },
    field: "Amount (To)", value: "0.4998", changes: { fee_amount: 0.0002, fee_usd: "10.00" }, // the fee changed, so it is valued again
  },
  {
    name: "Buy: change the fee",
    tx: { type: "Buy", timestamp: TS, from_account_id: 1, to_account_id: 4, amount: "0.1",
      cost_basis_usd: "6000.00", fee_amount: "5", fee_currency: "USD" },
    field: "Fee (USD)", value: "7", changes: { fee_amount: 7 },
  },
  {
    name: "Sell: change the gross proceeds",
    tx: { type: "Sell", timestamp: TS, from_account_id: 4, to_account_id: 3, amount: "0.1",
      gross_proceeds_usd: "6000", fee_amount: "10", fee_currency: "USD" },
    field: "Gross Proceeds (USD)", value: "6100",
    changes: { gross_proceeds_usd: 6100, proceeds_usd: 6090, realized_gain_usd: 4090 },
  },
];

for (const c of CASES) {
  test(`edit ${c.name}; nothing else changes`, async ({ authedPage: page }) => {
    await seedFunds(page.request);
    const created = await createTx(page.request, c.tx);
    const before = normalize(created);

    await openEdit(page, c.tx.type as string);
    // The form shows the stored time as local wall-clock time, to the second.
    const local = await page.evaluate((iso) => {
      const d = new Date(iso);
      const p = (n: number) => String(n).padStart(2, "0");
      return `${d.getFullYear()}-${p(d.getMonth() + 1)}-${p(d.getDate())}T${p(d.getHours())}:${p(d.getMinutes())}:${p(d.getSeconds())}`;
    }, TS);
    await expect(page.getByLabel("Date & Time")).toHaveValue(local);

    await page.getByLabel(c.field).fill(c.value);
    await saveForm(page, "Update Transaction");

    const after = normalize((await listTx(page.request)).find((t) => t.id === created.id)!);
    expect(after).toEqual({ ...before, ...c.changes });
  });
}

test("a Gift made Inherited asks for the date of death and the value again (#154)", async ({ authedPage: page }) => {
  await createTx(page.request, {
    type: "Deposit", timestamp: TS, from_account_id: 99, to_account_id: 2, amount: "0.01", fee_amount: "0",
    fee_currency: "BTC", source: "Gift", cost_basis_usd: "50.00", acquired_at: "2015-01-01",
  });
  await openEdit(page, "Deposit");
  await expect(page.getByLabel("Date originally acquired")).toHaveValue("2015-01-01");
  await page.getByLabel("Source").selectOption("Inherited");
  // The giver's purchase date isn't a date of death, nor their cost a value at death
  await expect(page.getByLabel("Date of death")).toHaveValue("");
  await expect(page.getByLabel("Cost Basis (USD)")).toHaveValue("");
  await page.getByRole("button", { name: "Update Transaction" }).click();
  await expect(page.getByText("Enter the date of death.")).toBeVisible();
  expect((await listTx(page.request))[0]).toMatchObject({ source: "Gift", cost_basis_usd: "50.00" });
});

test("a rebate valued from the price, made My BTC, asks for what the coins cost (#955)", async ({ authedPage: page }) => {
  // Left without a value: BitcoinTX fills it in from the price
  const rebate = await createTx(page.request, {
    type: "Deposit", timestamp: TS, from_account_id: 99, to_account_id: 2, amount: "0.005", fee_amount: "0",
    fee_currency: "BTC", source: "Rebate",
  });
  expect(rebate.cost_basis_from_price).toBe(true);
  await openEdit(page, "Deposit");
  await expect(page.locator(".field-origin")).toHaveText(/^From the price:/);
  await page.getByLabel("Source").selectOption("MyBTC");
  // Its value when received isn't what your own coins cost you: the form
  // empties the field and its own check asks (the server's is pytest's)
  await expect(page.getByLabel("Cost Basis (USD)")).toHaveValue("");
  await page.getByRole("button", { name: "Update Transaction" }).click();
  await expect(page.getByText("Enter this deposit's cost basis (type 0 if unknown).")).toBeVisible();
  expect((await listTx(page.request))[0]).toMatchObject({ source: "Rebate", cost_basis_from_price: true });

  await page.getByLabel("Cost Basis (USD)").fill("120");
  await saveForm(page, "Update Transaction");
  expect((await listTx(page.request))[0]).toMatchObject({
    source: "MyBTC", cost_basis_usd: "120.00", cost_basis_from_price: false,
  });
});

test("a My BTC deposit made a Rebate is valued from the price again (#998)", async ({ authedPage: page }) => {
  await createTx(page.request, {
    type: "Deposit", timestamp: TS, from_account_id: 99, to_account_id: 2, amount: "0.005", fee_amount: "0",
    fee_currency: "BTC", source: "MyBTC", cost_basis_usd: "120.00", acquired_at: "2015-01-01",
  });
  await openEdit(page, "Deposit");
  await expect(page.getByLabel("Cost Basis (USD)")).toHaveValue("120");
  await page.getByLabel("Source").selectOption("Rebate");
  // What your coins cost isn't their value when received: filled in from the price
  await expect(page.getByLabel("Cost Basis (USD)")).toHaveValue("");
  await saveForm(page, "Update Transaction");
  const saved = (await listTx(page.request))[0];
  expect(saved).toMatchObject({ source: "Rebate", cost_basis_from_price: true });
  expect(saved.cost_basis_usd).not.toBe("120.00");
});

test("saving an edit without changes changes nothing", async ({ authedPage: page }) => {
  await seedFunds(page.request);
  const created = await createTx(page.request, CASES[4].tx);
  await openEdit(page, "Sell");
  await saveForm(page, "Update Transaction", { warning: false }); // moving nothing, it doesn't ask
  const after = (await listTx(page.request)).find((t) => t.id === created.id)!;
  expect(normalize(after)).toEqual(normalize(created));
});

test("a few sats start as plain digits, never 5e-8, and save unchanged (#101)", async ({ authedPage: page }) => {
  await seedFunds(page.request);
  const created = await createTx(page.request, {
    type: "Withdrawal", timestamp: TS, from_account_id: 4, to_account_id: 99, amount: "0.00000005",
    purpose: "Spent", gross_proceeds_usd: "0.01", fee_amount: "0.00000003", fee_currency: "BTC", fee_usd: "0.01",
  });
  expect([created.amount, created.fee_amount]).toEqual(["0.00000005", "0.00000003"]); // the API writes them out
  await openEdit(page, "Withdrawal");
  await expect(page.getByLabel("Amount", { exact: true })).toHaveValue("0.00000005");
  await expect(page.getByLabel("Fee (BTC)")).toHaveValue("0.00000003");
  // The same amount typed again is no change: Escape closes without asking
  await page.getByLabel("Amount", { exact: true }).fill("0.00000005");
  await page.keyboard.press("Escape");
  await expect(page.getByRole("heading", { name: "Edit Transaction" })).toHaveCount(0);
  await expect(page.getByRole("heading", { name: "Discard changes?" })).toHaveCount(0);
  await openEdit(page, "Withdrawal");
  await saveForm(page, "Update Transaction", { warning: false });
  const after = (await listTx(page.request)).find((t) => t.id === created.id)!;
  expect(normalize(after)).toEqual(normalize(created));
});

test("delete asks once, then removes the transaction", async ({ authedPage: page }) => {
  await seedFunds(page.request);
  await createTx(page.request, CASES[4].tx);
  page.on("dialog", () => { throw new Error("no browser confirm any more"); });
  await openEdit(page, "Sell");
  await page.getByRole("button", { name: "Delete" }).click();
  await answerConfirm(page, "Delete transaction?", "Delete", "Are you sure you want to delete this transaction?");
  // A sale of an earlier tax year: the past-year dialog asks too (2.0 spec 5.8)
  await page.getByRole("button", { name: DELETE_ANYWAY }).click();
  await expect(page.getByRole("heading", { name: "Edit Transaction" })).toHaveCount(0);
  expect((await listTx(page.request)).map((t) => t.type).sort()).toEqual(["Buy", "Deposit"]);
  await expect(page.getByRole("listitem").filter({ hasText: "Sell" })).toHaveCount(0);
});

test("deleting a buy a later sell spends is refused, says why, and changes nothing", async ({ authedPage: page }) => {
  await seedFunds(page.request);
  await createTx(page.request, CASES[4].tx);
  const before = await listTx(page.request);
  page.on("dialog", () => { throw new Error("no browser confirm any more"); });
  await page.getByRole("link", { name: "Transactions" }).click();
  await page.getByRole("listitem").filter({ hasText: "Buy" }).getByRole("button", { name: "Edit" }).click();
  await expect(page.getByRole("heading", { name: "Edit Transaction" })).toBeVisible();
  await page.getByRole("button", { name: "Delete" }).click();
  await answerConfirm(page, "Delete transaction?", "Delete", "Are you sure you want to delete this transaction?");
  await expect(page.getByText(
    /Failed to delete transaction: Not deleted: later transactions depend on this one\. Not enough BTC to sell/,
  )).toBeVisible();
  expect(await listTx(page.request)).toEqual(before);
});

test("cancelling delete keeps the transaction", async ({ authedPage: page }) => {
  await seedFunds(page.request);
  await createTx(page.request, CASES[4].tx);
  const deletes: string[] = [];
  page.on("request", (req) => {
    if (req.method() === "DELETE" && req.url().includes("/api/transactions/")) deletes.push(req.url());
  });
  page.on("dialog", () => { throw new Error("no browser confirm any more"); });
  await openEdit(page, "Sell");
  await page.getByRole("button", { name: "Delete" }).click();
  await answerConfirm(page, "Delete transaction?", "Cancel", "Are you sure you want to delete this transaction?");
  expect(deletes).toEqual([]);
  expect(await listTx(page.request)).toHaveLength(3);
});

test("a saved value says where it came from: From the price, or Typed (#145)", async ({ authedPage: page }) => {
  // An income deposit with its value left blank: BitcoinTX fills it in from the price
  await createTx(page.request, {
    type: "Deposit", timestamp: TS, from_account_id: 99, to_account_id: 2, amount: "0.1",
    fee_amount: "0", fee_currency: "BTC", source: "Income",
  });
  await openEdit(page, "Deposit");
  const basis = page.getByLabel("Cost Basis (USD)");
  const origin = page.locator(".field-origin");
  await expect(origin).toHaveText(/^From the price: \$[\d,]+\.\d\d, the day's price \(00:00 UTC\) on Jun 15, 2024 · .+\. Type a value to replace it\.$/);
  await basis.fill("1234.56"); // being changed: the note goes
  await expect(origin).toHaveCount(0);
  await saveForm(page, "Update Transaction");

  await openEdit(page, "Deposit");
  await expect(page.locator(".field-origin")).toHaveText("Typed: you typed this value; it's kept as it is.");
});
