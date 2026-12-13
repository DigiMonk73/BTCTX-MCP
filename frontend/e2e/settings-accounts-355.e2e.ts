// Settings in sections, and its "Wallets, exchanges and banks" (#355; 2.0 spec
// 5.9, 7.4's B7b; P7's mockups, #572): one section open at a time, by its
// button or the keyboard, the open one remembered by this browser; your accounts by
// kind, Add with its help text and Q5's note, Hide, Show and Delete; each
// exchange's 1099-DA switch; with the gate open (B7a), a Buy and a Sell on an
// added exchange, and River saving into the exchange and wallet picked.
import {
  test, expect, answerConfirm, createTx, listTx, openAddForm, openSection, saveForm, seedFunds, seedKnownLedger, SAVE_ANYWAY,
} from "./fixtures";
import type { Locator, Page } from "@playwright/test";

const SECTIONS = [
  "Account", "Wallets, exchanges and banks", "Ledger Review", "Privacy & Network", "Connect an AI Assistant",
  "Data Management", "Import from an exchange", "Backup & Restore", "About BitcoinTX",
];

const WALLET_HELP =
  "A wallet is one set of keys: every address it makes is part of it. A backup of the same keys (a seed phrase, " +
  "or another device with the same keys) isn't a second wallet. If you use multiple wallets, add each one: since " +
  "2025 the IRS figures cost basis wallet by wallet.";

/** Q5's note (5.8, with P6's sentence) begins so; the unit test has every word. */
const POOLED_WALLET = "Years before you add this wallet were figured with your wallets together";
const POOLED_EXCHANGE = "Years before you add this exchange were figured with your exchange accounts together";

const toggle = (page: Page, name: string) => page.getByRole("button", { name, exact: true });

async function openAccounts(page: Page): Promise<Locator> {
  await page.getByRole("link", { name: "Settings" }).click();
  return openSection(page, "Wallets, exchanges and banks");
}

/** One kind's group in the section ("Wallets", "Exchanges", "Banks"). */
const group = (section: Locator, title: string) => section.getByRole("group", { name: title });

/** An account's row button: its name, then its kind and balance. */
const row = (section: Locator, name: string) => section.getByRole("button", { name: new RegExp(`^${name}\\b`) });

/** GET /api/accounts/, as B2b's API lists them. */
async function listed(page: Page) {
  const r = await page.request.get("/api/accounts/");
  expect(r.ok()).toBeTruthy();
  return (await r.json()) as {
    id: number; name: string; kind: string; currency: string; hidden: boolean; sends_1099da: boolean | null;
  }[];
}

test("sections start closed, open one at a time by their buttons and the keyboard, and the open one stays open for this browser", async ({
  authedPage: page,
}) => {
  await page.getByRole("link", { name: "Settings" }).click();
  for (const name of SECTIONS) await expect(toggle(page, name)).toHaveAttribute("aria-expanded", "false");
  // Each with its one-line summary, read with its button
  await expect(toggle(page, "Wallets, exchanges and banks")).toHaveAccessibleDescription(
    "1 wallet · 1 exchange · 1 bank",
  );
  await expect(toggle(page, "Ledger Review")).toHaveAccessibleDescription("Nothing to review");
  await expect(page.getByRole("region", { name: "Account" })).toHaveCount(0);
  await expect(page.getByText("Recalculate Ledger")).toBeHidden();

  await toggle(page, "Account").click();
  await expect(toggle(page, "Account")).toHaveAttribute("aria-expanded", "true");
  await expect(page.getByRole("region", { name: "Account" }).getByText("Recalculate Ledger")).toBeVisible();

  // The keyboard: Tab goes into the open section first; Enter opens a
  // section, closing the one before; Space closes it
  await toggle(page, "Account").focus();
  await page.keyboard.press("Tab");
  await expect(page.getByRole("region", { name: "Account" }).getByRole("button", { name: "Logout" })).toBeFocused();
  await toggle(page, "Ledger Review").focus();
  await page.keyboard.press("Enter");
  await expect(page.getByRole("region", { name: "Ledger review" })).toBeVisible();
  await expect(toggle(page, "Account")).toHaveAttribute("aria-expanded", "false");
  await expect(page.getByRole("region", { name: "Account" })).toHaveCount(0);
  await page.keyboard.press(" ");
  await expect(page.getByRole("region", { name: "Ledger review" })).toHaveCount(0);
  await page.keyboard.press("Enter");

  // Remembered by this browser
  await page.reload();
  await expect(toggle(page, "Ledger Review")).toHaveAttribute("aria-expanded", "true");
  for (const name of SECTIONS.filter((n) => n !== "Ledger Review")) {
    await expect(toggle(page, name)).toHaveAttribute("aria-expanded", "false");
  }
  await toggle(page, "Ledger Review").click();
  await page.reload();
  for (const name of SECTIONS) await expect(toggle(page, name)).toHaveAttribute("aria-expanded", "false");
});

test("a link to a section opens it, in place of the one left open, as if its button were pressed", async ({
  authedPage: page,
}) => {
  await page.getByRole("link", { name: "Settings" }).click();
  await toggle(page, "Account").click();
  await page.goto("/settings#privacy");
  await expect(toggle(page, "Privacy & Network")).toHaveAttribute("aria-expanded", "true");
  await expect(page.getByRole("region", { name: "Privacy & network" })).toBeVisible();
  await expect(toggle(page, "Account")).toHaveAttribute("aria-expanded", "false");
  // The link's "#" goes, and what's open now is what a reload shows
  await expect(page).toHaveURL(/\/settings$/);
  await page.reload();
  await expect(toggle(page, "Privacy & Network")).toHaveAttribute("aria-expanded", "true");
  await toggle(page, "Account").click();
  await page.reload();
  await expect(toggle(page, "Account")).toHaveAttribute("aria-expanded", "true");
  await expect(toggle(page, "Privacy & Network")).toHaveAttribute("aria-expanded", "false");
});

test("your accounts by kind, each with its kind and balance, its details behind its row", async ({
  authedPage: page,
}) => {
  await seedKnownLedger(page.request);
  const section = await openAccounts(page);
  await expect(group(section, "Wallets")).toBeVisible();
  await expect(row(group(section, "Wallets"), "Wallet")).toHaveAccessibleName("Wallet Wallet 0.50990000 BTC");
  await expect(row(group(section, "Exchanges"), "Exchange")).toHaveAccessibleName(
    "Exchange Exchange $15,980.00 · 0.15000000 BTC",
  );
  await expect(row(group(section, "Banks"), "Bank")).toHaveAccessibleName("Bank Bank $80,000.00");
  await expect(section.getByText("BTC Fees")).toHaveCount(0);

  const wallet = row(section, "Wallet");
  await expect(wallet).toHaveAttribute("aria-expanded", "false");
  await wallet.click();
  await expect(wallet).toHaveAttribute("aria-expanded", "true");
  const details = section.getByRole("region", { name: "Wallet" });
  await expect(details.getByRole("button", { name: "Hide" })).toBeVisible();
  // In use: no Delete, and why
  await expect(details.getByRole("button", { name: "Delete" })).toHaveCount(0);
  await expect(details).toContainText("This account has transactions, so it can't be deleted. Hide it instead: its history stays.");
  await wallet.click();
  await expect(details).toHaveCount(0);
});

test("add a wallet and an exchange: their help texts, Q5's note, the 1099-DA question, the server's refusal, the new rows", async ({
  authedPage: page,
}) => {
  await seedKnownLedger(page.request);
  const section = await openAccounts(page);
  const wallets = group(section, "Wallets");

  const addWalletButton = wallets.getByRole("button", { name: "Add a wallet" });
  await addWalletButton.click();
  await expect(addWalletButton).toHaveAttribute("aria-expanded", "true");
  const addWallet = section.getByRole("form", { name: "Add a wallet" });
  await expect(addWallet.getByLabel("Name")).toBeFocused();
  await expect(addWallet).toContainText(WALLET_HELP);
  await expect(addWallet).toContainText(POOLED_WALLET); // Wallet has transactions
  await expect(addWallet.getByRole("group")).toHaveCount(0); // no 1099-DA question (#708)
  await addWallet.getByLabel("Name").fill("wallet");
  await addWallet.getByRole("button", { name: "Add", exact: true }).click();
  await expect(section.getByRole("alert")).toHaveText(
    "'wallet' always means your first wallet in files (CSV, River, BitcoinTX 1.x): choose another name.",
  );
  await addWallet.getByLabel("Name").fill("Coldcard");
  await addWallet.getByRole("button", { name: "Add", exact: true }).click();
  await expect(addWallet).toHaveCount(0);
  await expect(addWalletButton).toBeFocused(); // the keyboard back where the form opened from
  await expect(row(wallets, "Coldcard")).toHaveAccessibleName("Coldcard Wallet 0.00000000 BTC");
  await expect(toggle(page, "Wallets, exchanges and banks")).toHaveAccessibleDescription(
    "2 wallets · 1 exchange · 1 bank",
  );

  const exchanges = group(section, "Exchanges");
  await exchanges.getByRole("button", { name: "Add an exchange" }).click();
  const addExchange = section.getByRole("form", { name: "Add an exchange" });
  await expect(addExchange).toContainText(
    "BitcoinTX keeps an exchange's dollars and bitcoin as two accounts, 'name USD' and 'name BTC'.",
  );
  await expect(addExchange).toContainText(POOLED_EXCHANGE);
  // Asked whether it sends a Form 1099-DA before any sale is saved (#708), Yes chosen, in 5.9's help
  const question = addExchange.getByRole("group", { name: "Does this exchange send you a Form 1099-DA?" });
  await expect(question.getByRole("radio", { name: "Yes" })).toBeChecked();
  await expect(question.getByRole("radio", { name: "No" })).not.toBeChecked();
  await expect(question).toHaveAccessibleDescription(
    "An exchange in the US sends one for your sales from 2025; one outside the US usually doesn't. " +
    "It decides the Form 8949 box, not the gain.",
  );
  await addExchange.getByLabel("Name").fill("Kraken");
  await expect(addExchange).toContainText("two accounts, 'Kraken USD' and 'Kraken BTC'.");
  await addExchange.getByRole("button", { name: "Add", exact: true }).click();
  await expect(row(exchanges, "Kraken")).toHaveAccessibleName("Kraken Exchange $0.00 · 0.00000000 BTC");
  // Another, answered No: its switch is off from the start
  await exchanges.getByRole("button", { name: "Add an exchange" }).click();
  await addExchange.getByLabel("Name").fill("Abroad");
  await addExchange.getByRole("radio", { name: "No" }).check();
  await addExchange.getByRole("button", { name: "Add", exact: true }).click();
  await expect(addExchange).toHaveCount(0);
  await row(exchanges, "Abroad").click();
  await expect(section.getByRole("region", { name: "Abroad" }).getByLabel("This exchange sends me a Form 1099-DA"))
    .not.toBeChecked();

  const added = (await listed(page)).filter((a) => a.id >= 100);
  expect(added.map((a) => [a.id, a.name, a.kind, a.currency, a.sends_1099da])).toEqual([
    [100, "Coldcard", "wallet", "BTC", null], [101, "Kraken USD", "exchange", "USD", true],
    [102, "Kraken BTC", "exchange", "BTC", true], [103, "Abroad USD", "exchange", "USD", false],
    [104, "Abroad BTC", "exchange", "BTC", false],
  ]);

  // A bank: no help text, no note, no 1099-DA question; Cancel adds nothing
  await group(section, "Banks").getByRole("button", { name: "Add a bank" }).click();
  const addBank = section.getByRole("form", { name: "Add a bank" });
  await expect(addBank.getByRole("note")).toHaveCount(0);
  await expect(addBank.getByRole("group")).toHaveCount(0);
  await addBank.getByRole("button", { name: "Cancel" }).click();
  await expect(addBank).toHaveCount(0);
  await expect(group(section, "Banks").getByRole("button", { name: "Add a bank" })).toBeFocused();
  expect(await listed(page)).toHaveLength(11);
});

test("a new user's second wallet, before any transaction, gets no note", async ({ authedPage: page }) => {
  const section = await openAccounts(page);
  await group(section, "Wallets").getByRole("button", { name: "Add a wallet" }).click();
  const addWallet = section.getByRole("form", { name: "Add a wallet" });
  await expect(addWallet).toContainText(WALLET_HELP);
  await expect(addWallet).not.toContainText(POOLED_WALLET);
});

test("hide, show and delete an unused account; your first wallet is hidden, never deleted", async ({
  authedPage: page,
}) => {
  // Never the browser's own box (#651)
  const dialogs: string[] = [];
  page.on("dialog", async (d) => {
    dialogs.push(d.message());
    await d.dismiss();
  });
  const made = await page.request.post("/api/accounts/", { data: { kind: "wallet", name: "Phone" } });
  expect(made.status()).toBe(201);
  const section = await openAccounts(page);
  const wallets = group(section, "Wallets");

  await row(wallets, "Phone").click();
  await section.getByRole("region", { name: "Phone" }).getByRole("button", { name: "Hide" }).click();
  await expect(row(wallets, "Phone")).toHaveCount(0);
  // The keyboard goes where the row went: its group's folded list of hidden ones
  await expect(wallets.getByRole("button", { name: "Show hidden (1)" })).toBeFocused();
  await expect(toggle(page, "Wallets, exchanges and banks")).toHaveAccessibleDescription(
    "1 wallet · 1 exchange · 1 bank · 1 hidden",
  );
  const more = wallets.getByRole("button", { name: "Show hidden (1)" });
  await expect(more).toHaveAttribute("aria-expanded", "false");
  await more.click();
  await expect(more).toHaveAttribute("aria-expanded", "true");
  await expect(row(wallets, "Phone")).toHaveAccessibleName("Phone Wallet Hidden 0.00000000 BTC");
  expect((await listed(page)).find((a) => a.name === "Phone")?.hidden).toBe(true);

  await row(wallets, "Phone").click();
  const phone = section.getByRole("region", { name: "Phone" });
  await phone.getByRole("button", { name: "Show" }).click();
  await expect(wallets.getByRole("button", { name: /^Show hidden/ })).toHaveCount(0);
  await expect(row(wallets, "Phone")).toHaveAccessibleName("Phone Wallet 0.00000000 BTC");
  await expect(row(wallets, "Phone")).toBeFocused();

  await row(wallets, "Phone").click();
  const remove = section.getByRole("region", { name: "Phone" }).getByRole("button", { name: "Delete" });
  // BitcoinTX's own dialog: Escape deletes nothing and gives the keyboard back to Delete
  await remove.press("Enter");
  const asked = page.getByRole("dialog", { name: "Delete Phone?" });
  await expect(asked).toContainText(
    "This deletes the wallet Phone. Only an account with no transactions can be deleted, and it has none.",
  );
  await expect(asked.getByRole("button", { name: "Cancel" })).toBeFocused();
  await page.keyboard.press("Escape");
  await expect(asked).toHaveCount(0);
  await expect(remove).toBeFocused();
  await remove.click();
  await asked.getByRole("button", { name: "Delete Phone" }).click();
  await expect(asked).toHaveCount(0);
  await expect(row(wallets, "Phone")).toHaveCount(0);
  await expect(wallets.getByRole("button", { name: "Add a wallet" })).toBeFocused();
  expect((await listed(page)).map((a) => a.name)).not.toContain("Phone");

  // Unused, but your first wallet: Hide only
  await row(wallets, "Wallet").click();
  const first = section.getByRole("region", { name: "Wallet" });
  await expect(first.getByRole("button", { name: "Delete" })).toHaveCount(0);
  await expect(first).toContainText("Your first bank, wallet and exchange can't be deleted. Hide one you don't use.");
  expect(dialogs).toEqual([]);
});

// River's file: a send of River's to the wallet (row 2) and a buy (row 3)
const RIVER_CSV = [
  "Date,Sent Amount,Sent Currency,Received Amount,Received Currency,Fee Amount,Fee Currency,Tag",
  "2026-02-15 10:00:00,0.00100000,BTC,,,0.00000500,BTC,",
  "2026-02-03 15:30:00,148.50,USD,0.00180000,BTC,1.50,USD,Buy",
].join("\n") + "\n";

/** From now on, the text fields of each form the page sends (Chromium keeps
 * no body of a request with a file for Playwright to read). */
async function recordForms(page: Page) {
  await page.evaluate(() => {
    const sent: Record<string, string>[] = [];
    Object.assign(window, { sentForms: sent });
    const send = XMLHttpRequest.prototype.send;
    XMLHttpRequest.prototype.send = function (body) {
      if (body instanceof FormData) {
        sent.push(Object.fromEntries([...body.entries()].filter((e): e is [string, string] => typeof e[1] === "string")));
      }
      return send.call(this, body);
    };
  });
}

const sentForms = (page: Page) => page.evaluate(() => (window as unknown as { sentForms: Record<string, string>[] }).sentForms);

test("River: with one of each nothing is asked; with two of each the file's exchange and wallet, never a hidden one", async ({
  authedPage: page,
}) => {
  await page.getByRole("link", { name: "Settings" }).click();
  const river = await openSection(page, "Import from an exchange");
  await expect(river.getByLabel("River CSV file")).toBeVisible();
  await expect(river.getByLabel("Exchange", { exact: true })).toHaveCount(0);
  await expect(river.getByLabel("Wallet for sends and receives")).toHaveCount(0);

  for (const [kind, name] of [["wallet", "Coldcard"], ["exchange", "Kraken"], ["wallet", "Old phone"]]) {
    expect((await page.request.post("/api/accounts/", { data: { kind, name } })).status()).toBe(201);
  }
  const phone = (await listed(page)).find((a) => a.name === "Old phone")!;
  expect((await page.request.put(`/api/accounts/${phone.id}`, { data: { hidden: true } })).ok()).toBeTruthy();
  await page.reload();

  // Asked, the first shown wallet chosen (Q8); no exchange is named River, so none is chosen (#707)
  const exchange = river.getByLabel("Exchange", { exact: true });
  const wallet = river.getByLabel("Wallet for sends and receives");
  await expect(exchange).toHaveValue("");
  await expect(exchange.getByRole("option")).toHaveText(["Choose an exchange", "Exchange", "Kraken"]);
  await expect(river.getByRole("note").filter({ hasText: "in another one before 2.0?" })).toBeVisible();
  await expect(wallet).toHaveValue("2");
  // A hidden one is still yours: offered, never chosen for you
  await expect(wallet.getByRole("option")).toHaveText(["Wallet", "Coldcard", "Old phone (hidden)"]);

  // The choice goes with the file's preview
  await exchange.selectOption({ label: "Kraken" });
  await wallet.selectOption({ label: "Coldcard" });
  await river.getByLabel("River CSV file").setInputFiles({
    name: "river.csv", mimeType: "text/csv", buffer: Buffer.from(RIVER_CSV),
  });
  await recordForms(page);
  await river.getByRole("button", { name: "Preview" }).click();
  await expect(river.getByText("2 rows in file")).toBeVisible();
  expect(await sentForms(page)).toEqual([{ exchange_account_id: "102", wallet_account_id: "100" }]);

  // The rows name them (B5a's preview), and a row's type change keeps the file's
  const riverRow = (n: number) => river.getByRole("row").filter({ has: page.getByLabel(`Include row ${n}`) });
  await expect(riverRow(2)).toContainText("Kraken BTC→ Coldcard");
  await expect(riverRow(3).getByRole("group", { name: "Buy funding source" }).getByRole("button"))
    .toHaveText(["Bank", "Kraken USD"]);
  await expect(riverRow(3)).toContainText("→ Kraken BTC");
  await riverRow(2).getByLabel("Transaction type").selectOption("Withdrawal");
  await expect(riverRow(2)).toContainText("Kraken BTC→ External");
  await riverRow(2).getByLabel("Transaction type").selectOption("Transfer");
  await expect(riverRow(2)).toContainText("Kraken BTC→ Coldcard");

  // A new pick makes a new preview
  await wallet.selectOption({ label: "Wallet" });
  await expect.poll(() => sentForms(page)).toHaveLength(2);
  expect((await sentForms(page))[1]).toEqual({ exchange_account_id: "102", wallet_account_id: "2" });
  await expect(wallet).toHaveValue("2");

  // One that fails leaves the pick as the preview on screen has it
  await page.route("**/api/import/river/preview", (route) =>
    route.fulfill({ status: 500, json: { detail: "Down for a moment." } }));
  await wallet.selectOption({ label: "Coldcard" });
  await expect.poll(() => sentForms(page)).toHaveLength(3);
  await expect(page.getByText("Down for a moment.")).toBeVisible();
  await expect(wallet).toHaveValue("2");
});

/** What the switch moves for that sale (long-term, bought on the exchange in 2023): from K, reported without its
 * basis, to L, on no 1099-DA (5.7); the box a sentence of its own (5.8). Its time is Chicago's, the test's tax timezone. */
const BOX_MOVE = "2025-03-03 09:00 · Sell · 0.10000000 BTC — Form 8949 box K → L.";

test("an exchange's 1099-DA switch: in 5.9's words, and past years' boxes move only once the owner says so", async ({
  authedPage: page,
}) => {
  // A 2025 sale on the exchange: the switch decides its Form 8949 box (5.7), in a year before this one
  await seedFunds(page.request);
  await createTx(page.request, {
    type: "Sell", timestamp: "2025-03-03T15:00:00Z", from_account_id: 4, to_account_id: 3,
    amount: "0.1", gross_proceeds_usd: "9000", fee_amount: "0", fee_currency: "USD",
  });
  const switchOf = async (id: number) => (await listed(page)).find((a) => a.id === id)?.sends_1099da;
  const section = await openAccounts(page);
  await row(group(section, "Exchanges"), "Exchange").click();
  const details = section.getByRole("region", { name: "Exchange" });
  const box = details.getByLabel("This exchange sends me a Form 1099-DA");
  await expect(box).toBeChecked(); // on by default (the owner's decision, 2026-10-15)
  await expect(box).toHaveAccessibleDescription(
    "An exchange in the US sends one for your sales from 2025; one outside the US usually doesn't. " +
    "It decides the Form 8949 box, not the gain.",
  );
  // A bank or a wallet has none
  for (const [kind, name] of [["Wallets", "Wallet"], ["Banks", "Bank"]]) {
    await row(group(section, kind), name).click();
    const other = section.getByRole("region", { name });
    await expect(other.getByRole("button", { name: "Hide" })).toBeVisible();
    await expect(other.getByRole("checkbox")).toHaveCount(0);
  }
  await row(group(section, "Exchanges"), "Exchange").click();

  // Off: asked first, the box as saved while it asks, and Cancel saves nothing
  await box.click();
  const dialog = page.getByRole("dialog", { name: "Change an earlier tax year?" });
  await expect(dialog).toContainText("tax year 2025");
  await expect(dialog).toContainText(BOX_MOVE);
  await expect(box).toBeChecked();
  await dialog.getByRole("button", { name: "Cancel" }).click();
  await expect(dialog).toHaveCount(0);
  await expect(box).toBeChecked();
  await expect(box).toBeFocused();
  expect(await switchOf(4)).toBe(true);

  // Saved anyway: off, for both of the exchange's accounts
  await box.click();
  await dialog.getByRole("button", { name: SAVE_ANYWAY }).click();
  await expect(dialog).toHaveCount(0);
  await expect(box).not.toBeChecked();
  expect([await switchOf(3), await switchOf(4)]).toEqual([false, false]);
});

/** The newest transaction's row on Transactions, opened for an edit. */
async function editNewest(page: Page, type: string) {
  await page.getByRole("link", { name: "Transactions" }).click();
  await page.getByLabel("Sort transactions").selectOption("CREATION_DESC");
  const newest = page.getByRole("listitem").first();
  await expect(newest).toContainText(type);
  await newest.getByRole("button", { name: "Edit" }).click();
  await expect(page.getByRole("heading", { name: "Edit Transaction" })).toBeVisible();
}

test("a second exchange added in Settings takes a Buy and a Sell, which keep it when edited", async ({
  authedPage: page,
}) => {
  await seedFunds(page.request);
  const section = await openAccounts(page);
  await group(section, "Exchanges").getByRole("button", { name: "Add an exchange" }).click();
  await section.getByRole("form", { name: "Add an exchange" }).getByLabel("Name").fill("Kraken");
  await section.getByRole("form", { name: "Add an exchange" }).getByRole("button", { name: "Add", exact: true }).click();
  await expect(row(group(section, "Exchanges"), "Kraken")).toBeVisible();
  const accounts = await listed(page);
  const krakenUsd = accounts.find((a) => a.name === "Kraken USD")!.id;
  const krakenBtc = accounts.find((a) => a.name === "Kraken BTC")!.id;
  // Dollars onto Kraken from the bank, as the owner would move them
  await createTx(page.request, {
    type: "Transfer", timestamp: "2026-01-05T15:00:00Z", from_account_id: 1, to_account_id: krakenUsd,
    amount: "5000", fee_amount: "0", fee_currency: "USD",
  });

  await openAddForm(page, "Buy");
  await page.getByLabel("Exchange", { exact: true }).selectOption({ label: "Kraken" });
  await page.getByLabel("Paid from").selectOption({ label: "Kraken USD" });
  await page.getByLabel("Amount USD").fill("3000");
  await page.getByLabel("Amount BTC").fill("0.05");
  await saveForm(page);
  await openAddForm(page, "Sell");
  await page.getByLabel("Exchange", { exact: true }).selectOption({ label: "Kraken" });
  await page.getByLabel("Amount BTC").fill("0.02");
  await page.getByLabel("Gross Proceeds (USD)").fill("1500");
  await saveForm(page);
  // Kraken's Buy and Sell by type (the list is newest first, and the two may be a second apart or not)
  const saved = async () => Object.fromEntries((await listTx(page.request))
    .filter((t) => (t.type === "Buy" || t.type === "Sell") && [krakenUsd, krakenBtc].includes(Number(t.from_account_id)))
    .map((t) => [t.type, [t.from_account_id, t.to_account_id, Number(t.amount),
      ...(t.type === "Buy" ? [Number(t.cost_basis_usd)] : [])]]));
  expect(await saved()).toEqual({ Buy: [krakenUsd, krakenBtc, 0.05, 3000], Sell: [krakenBtc, krakenUsd, 0.02] });

  // Edited, each keeps Kraken: never your first exchange's accounts by default
  await editNewest(page, "Sell");
  await expect(page.getByLabel("Exchange", { exact: true })).toHaveValue(String(krakenBtc));
  await page.getByLabel("Amount BTC").fill("0.03");
  await saveForm(page, "Update Transaction");
  const buy = page.getByRole("listitem").filter({ hasText: "+0.05000000 BTC" });
  await buy.getByRole("button", { name: "Edit" }).click();
  await expect(page.getByLabel("Exchange", { exact: true })).toHaveValue(String(krakenBtc));
  await expect(page.getByLabel("Paid from")).toHaveValue(String(krakenUsd));
  await page.getByLabel("Amount USD").fill("3100");
  await saveForm(page, "Update Transaction");
  // Both edits saved, and both kept Kraken's accounts
  expect(await saved()).toEqual({ Buy: [krakenUsd, krakenBtc, 0.05, 3100], Sell: [krakenBtc, krakenUsd, 0.03] });
});

test("River with two exchanges and two wallets saves into the ones picked", async ({ authedPage: page }) => {
  page.on("dialog", () => { throw new Error("no browser confirm any more"); });
  await seedFunds(page.request);
  for (const [kind, name] of [["wallet", "Coldcard"], ["exchange", "Kraken"]]) {
    expect((await page.request.post("/api/accounts/", { data: { kind, name } })).status()).toBe(201);
  }
  const accounts = await listed(page);
  const id = (name: string) => accounts.find((a) => a.name === name)!.id;
  await page.getByRole("link", { name: "Settings" }).click();
  const river = await openSection(page, "Import from an exchange");
  await river.getByLabel("Exchange", { exact: true }).selectOption({ label: "Kraken" });
  await river.getByLabel("Wallet for sends and receives").selectOption({ label: "Coldcard" });
  await river.getByLabel("River CSV file").setInputFiles({
    name: "river.csv", mimeType: "text/csv", buffer: Buffer.from(RIVER_CSV),
  });
  await river.getByRole("button", { name: "Preview" }).click();
  await expect(river.getByText("2 rows in file")).toBeVisible();
  await river.getByRole("button", { name: "Import 2 Transaction(s)" }).click();
  await answerConfirm(page, "Import transactions?", "Import", "Import 2 transaction(s) from River into your ledger?");
  // From 2027 its 2026 rows are in an earlier tax year: the import asks first (B6c), and the test says yes
  const saveAnyway = page.getByRole("button", { name: SAVE_ANYWAY });
  const imported = page.getByText("Imported 2 transaction(s).");
  await expect.poll(async () => (await saveAnyway.isVisible()) || (await imported.isVisible())).toBe(true);
  if (await saveAnyway.isVisible()) await saveAnyway.click();
  await expect(imported).toBeVisible();

  // The buy into Kraken's bitcoin, paid from the bank: no sale before it left Kraken's dollars
  // to pay it (#655); the send from Kraken to Coldcard
  const fromRiver = (await listTx(page.request)).filter((t) => t.timestamp && String(t.timestamp).startsWith("2026-02"))
    .map((t) => [t.type, t.from_account_id, t.to_account_id]);
  expect(fromRiver).toEqual(expect.arrayContaining([
    ["Buy", id("Bank"), id("Kraken BTC")], ["Transfer", id("Kraken BTC"), id("Coldcard")],
  ]));
  expect(fromRiver).toHaveLength(2);
});
