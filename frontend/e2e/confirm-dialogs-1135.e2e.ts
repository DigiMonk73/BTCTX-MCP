// Styled confirmation dialogs (#1135): Escape inside TransactionPanel closes
// only the confirm dialog (never the panel underneath), deleting a saved
// exchange mapping uses the styled dialog, and narrow phone viewports keep
// both buttons inside the dialog and screen without native browser confirms.
import type { Locator } from "@playwright/test";
import {
  test, expect, answerConfirm, createTx, listTx, openSection, seedFunds, DELETE_ANYWAY, SAVE_ANYWAY, PASSWORD,
} from "./fixtures";

const RIVER_2025_CSV =
  "Date,Sent Amount,Sent Currency,Received Amount,Received Currency,Fee Amount,Fee Currency,Tag\n" +
  "2025-03-05 12:00:00,100.00,USD,0.00100000,BTC,1.00,USD,Buy\n";

async function within(inner: Locator, outer: Locator | number) {
  const box = await inner.boundingBox();
  const frame = typeof outer === "number" ? { x: 0, width: outer } : await outer.boundingBox();
  expect(box).not.toBeNull();
  expect(frame).not.toBeNull();
  expect(box!.x).toBeGreaterThanOrEqual(frame!.x);
  expect(box!.x + box!.width).toBeLessThanOrEqual(frame!.x + frame!.width);
}

test("Delete confirm: Escape keeps Edit Transaction open; confirming chains to past-year dialog", async ({
  authedPage: page,
}) => {
  await seedFunds(page.request);
  await createTx(page.request, {
    type: "Sell", timestamp: "2024-06-15T03:04:05Z", from_account_id: 4, to_account_id: 3,
    amount: "0.1", gross_proceeds_usd: "9000", fee_amount: "0", fee_currency: "USD",
  });
  page.on("dialog", () => { throw new Error("no browser confirm any more"); });

  await page.getByRole("link", { name: "Transactions" }).click();
  await page.getByRole("listitem").filter({ hasText: "Sell" }).getByRole("button", { name: "Edit" }).click();
  await expect(page.getByRole("heading", { name: "Edit Transaction" })).toBeVisible();

  await page.getByRole("button", { name: "Delete" }).click();
  const confirm = page.getByRole("dialog", { name: "Delete transaction?" });
  await expect(confirm).toBeVisible();
  await expect(confirm.getByRole("button", { name: "Cancel" })).toBeFocused();
  await page.keyboard.press("Escape");
  await expect(confirm).toHaveCount(0);
  // Panel behind it must stay open and nothing was deleted.
  await expect(page.getByRole("heading", { name: "Edit Transaction" })).toBeVisible();
  expect(await listTx(page.request)).toHaveLength(3);

  // Confirming chains cleanly into PastYearDialog; cancelling PastYearDialog keeps the row.
  await page.getByRole("button", { name: "Delete" }).click();
  await answerConfirm(page, "Delete transaction?", "Delete", "Are you sure you want to delete this transaction?");
  const pastYear = page.getByRole("dialog", { name: "Change an earlier tax year?" });
  await expect(pastYear).toBeVisible();
  await pastYear.getByRole("button", { name: "Cancel" }).click();
  await expect(pastYear).toHaveCount(0);
  expect(await listTx(page.request)).toHaveLength(3);

  // Confirming both deletes the past-year Sell.
  await page.getByRole("button", { name: "Delete" }).click();
  await answerConfirm(page, "Delete transaction?", "Delete", "Are you sure you want to delete this transaction?");
  await pastYear.getByRole("button", { name: DELETE_ANYWAY }).click();
  await expect(page.getByRole("heading", { name: "Edit Transaction" })).toHaveCount(0);
  expect(await listTx(page.request)).toHaveLength(2);
});

test("Delete mapping uses the styled dialog on cancel and confirm", async ({ authedPage: page }) => {
  const created = await page.request.post("/api/import/exchange/mappings", {
    data: {
      name: "Test Exchange",
      columns: { date: "When", kind: "Type", btc: "Coins", usd: "Dollars" },
      kinds: { Bought: "buy" },
      zone: "UTC",
      dollars_after_fee: [],
      send_fee_included: false,
      decimal_comma: false,
      day_first: false,
      btc_assets: ["BTC"],
      done: [],
    },
  });
  expect(created.status()).toBe(200);
  page.on("dialog", () => { throw new Error("no browser confirm any more"); });

  await page.getByRole("link", { name: "Settings" }).click();
  const card = await openSection(page, "Import from an exchange");
  await card.getByLabel("Exchange file").selectOption({ label: "Test Exchange" });
  await card.getByLabel("Test Exchange CSV file").setInputFiles({
    name: "sample.csv",
    mimeType: "text/csv",
    buffer: Buffer.from("When,Type,Coins,Dollars\n2026-01-01 10:00:00,Bought,0.01,1000\n"),
  });
  const del = card.getByRole("button", { name: "Delete this mapping" });
  await expect(del).toBeVisible();

  await del.click();
  await answerConfirm(
    page,
    "Delete mapping?",
    "Cancel",
    "Delete your mapping “Test Exchange”? Its files can still be matched again.",
  );
  await expect(card.getByLabel("Exchange file").locator("option", { hasText: "Test Exchange" })).toHaveCount(1);

  await del.click();
  await answerConfirm(
    page,
    "Delete mapping?",
    "Delete",
    "Delete your mapping “Test Exchange”? Its files can still be matched again.",
  );
  await expect(card.getByLabel("Exchange file").locator("option", { hasText: "Test Exchange" })).toHaveCount(0);
});

for (const width of [375, 320]) {
  test.describe(`confirm dialog on phone at ${width} px`, () => {
    test.use({ viewport: { width, height: 812 } });

    test("Cancel and confirm buttons stay inside the dialog and screen", async ({ authedPage: page }) => {
      page.on("dialog", () => { throw new Error("no browser confirm any more"); });
      await page.getByRole("link", { name: "Logout" }).click();
      const dialog = page.getByRole("dialog", { name: "Log out?" });
      await expect(dialog).toBeVisible();
      await within(dialog, width);
      await within(dialog.getByRole("button", { name: "Cancel" }), dialog);
      await within(dialog.getByRole("button", { name: "Log out" }), dialog);
      await dialog.getByRole("button", { name: "Cancel" }).click();
      await expect(dialog).toHaveCount(0);
    });
  });
}

test("stray second click right after River Import confirm does not answer the past-year dialog", async ({
  authedPage: page,
}) => {
  await page.setViewportSize({ width: 1280, height: 800 });
  page.on("dialog", () => { throw new Error("no browser confirm any more"); });
  const executes: string[] = [];
  page.on("request", (req) => {
    if (req.method() === "POST" && req.url().includes("/api/import/river/execute")) executes.push(req.url());
  });

  await page.getByRole("link", { name: "Settings" }).click();
  const card = await openSection(page, "Import from an exchange");
  await card.getByLabel("River CSV file").setInputFiles({
    name: "river-2025.csv",
    mimeType: "text/csv",
    buffer: Buffer.from(RIVER_2025_CSV),
  });
  await card.getByRole("button", { name: "Preview" }).click();
  await card.getByRole("button", { name: "Import 1 Transaction(s)" }).click();

  const confirm = page.getByRole("dialog", { name: "Import transactions?" });
  const importBtn = confirm.getByRole("button", { name: "Import", exact: true });
  await expect(importBtn).not.toHaveClass(/dialog-click-guard/);
  const box = (await importBtn.boundingBox())!;

  // Wait for the 409 response before polling the dialog so Playwright never enters backoff past 500 ms.
  const pastYear409 = page.waitForResponse(
    (res) => res.url().includes("/api/import/river/execute") && res.status() === 409,
  );
  await page.mouse.click(box.x + box.width / 2, box.y + box.height - 2);
  await pastYear409;
  const pastYear = page.getByRole("dialog", { name: "Change an earlier tax year?" });
  const saveAnyway = pastYear.getByRole("button", { name: SAVE_ANYWAY });
  await expect(saveAnyway).toHaveClass(/dialog-click-guard/);
  const saveBox = (await saveAnyway.boundingBox())!;
  await page.mouse.click(saveBox.x + saveBox.width / 2, saveBox.y + saveBox.height / 2);

  await expect(pastYear).toBeVisible();
  expect(executes.filter((u) => u.includes("confirm="))).toEqual([]);
  expect(await listTx(page.request)).toHaveLength(0);

  await pastYear.getByRole("button", { name: "Cancel" }).click();
  await expect(pastYear).toHaveCount(0);
  expect(await listTx(page.request)).toHaveLength(0);
});

test("stray second click after past-year Delete leaves the past-year dialog open on short and desktop viewports", async ({
  authedPage: page,
}) => {
  await seedFunds(page.request);
  await createTx(page.request, {
    type: "Sell", timestamp: "2024-06-15T03:04:05Z", from_account_id: 4, to_account_id: 3,
    amount: "0.1", gross_proceeds_usd: "9000", fee_amount: "0", fee_currency: "USD",
  });
  page.on("dialog", () => { throw new Error("no browser confirm any more"); });
  const deletes: string[] = [];
  page.on("request", (req) => {
    if (req.method() === "DELETE" && req.url().includes("/api/transactions/")) deletes.push(req.url());
  });

  // Short viewport: "Delete anyway" sits behind the confirm button; guard blocks an immediate click on it.
  await page.setViewportSize({ width: 640, height: 260 });
  await page.getByRole("link", { name: "Transactions" }).click();
  await page.getByRole("listitem").filter({ hasText: "Sell" }).getByRole("button", { name: "Edit" }).click();
  await expect(page.getByRole("heading", { name: "Edit Transaction" })).toBeVisible();
  await page.getByRole("button", { name: "Delete" }).click();

  const confirm = page.getByRole("dialog", { name: "Delete transaction?" });
  const deleteBtn = confirm.getByRole("button", { name: "Delete", exact: true });
  await expect(deleteBtn).not.toHaveClass(/dialog-click-guard/);
  const shortBox = (await deleteBtn.boundingBox())!;
  const delete409 = page.waitForResponse(
    (res) => res.request().method() === "DELETE" && res.url().includes("/api/transactions/") && res.status() === 409,
  );
  await page.mouse.click(shortBox.x + shortBox.width / 2, shortBox.y + shortBox.height - 2);
  await delete409;
  const pastYear = page.getByRole("dialog", { name: "Change an earlier tax year?" });
  const deleteAnyway = pastYear.getByRole("button", { name: DELETE_ANYWAY });
  await expect(deleteAnyway).toHaveClass(/dialog-click-guard/);
  const anywayBox = (await deleteAnyway.boundingBox())!;
  await page.mouse.click(anywayBox.x + anywayBox.width / 2, anywayBox.y + anywayBox.height / 2);

  await expect(pastYear).toBeVisible();
  expect(deletes.filter((u) => u.includes("confirm="))).toEqual([]);
  expect(await listTx(page.request)).toHaveLength(3);
  await pastYear.getByRole("button", { name: "Cancel" }).click();
  await expect(pastYear).toHaveCount(0);

  // Desktop viewport with a dirty form: hold DELETE while double-clicking so click 2 is guaranteed
  // to hit .transaction-panel-overlay (never silently swallowed by an already-open PastYearDialog).
  let holdDelete = true;
  let releaseHeldDelete: () => void = () => {};
  await page.route("**/api/transactions/*", async (route) => {
    if (holdDelete && route.request().method() === "DELETE") {
      holdDelete = false;
      await new Promise<void>((resolve) => {
        releaseHeldDelete = resolve;
      });
    }
    await route.fallback();
  });

  await page.setViewportSize({ width: 1280, height: 800 });
  await page.getByLabel("Gross Proceeds (USD)").fill("9500");
  await page.getByRole("button", { name: "Delete" }).click();
  const desktopDeleteBtn = confirm.getByRole("button", { name: "Delete", exact: true });
  await expect(desktopDeleteBtn).not.toHaveClass(/dialog-click-guard/);
  const deskBox = (await desktopDeleteBtn.boundingBox())!;
  await page.mouse.dblclick(deskBox.x + deskBox.width / 2, deskBox.y + deskBox.height / 2, { delay: 40 });
  await expect(page.getByRole("dialog", { name: "Discard changes?" })).toHaveCount(0);
  await expect(page.getByRole("heading", { name: "Edit Transaction" })).toBeVisible();
  releaseHeldDelete();

  await expect(pastYear).toBeVisible();
  await expect(page.getByRole("dialog", { name: "Discard changes?" })).toHaveCount(0);
  await expect(page.getByRole("heading", { name: "Edit Transaction" })).toBeVisible();
  expect(deletes.filter((u) => u.includes("confirm="))).toEqual([]);
  expect(await listTx(page.request)).toHaveLength(3);
});

test("double-clicking Settings Account Update does not confirm Reset credentials unread", async ({
  authedPage: page,
}) => {
  await page.setViewportSize({ width: 1280, height: 720 });
  page.on("dialog", () => { throw new Error("no browser confirm any more"); });
  const patches: string[] = [];
  page.on("request", (req) => {
    if (req.method() === "PATCH" && req.url().includes("/api/users/")) patches.push(req.url());
  });

  await page.getByRole("link", { name: "Settings" }).click();
  const account = await openSection(page, "Account");
  await account.getByLabel("New username").fill("renamed");
  await account.getByLabel("Current password").fill(PASSWORD);
  await account.getByRole("button", { name: "Update" }).click();

  const dialog = page.getByRole("dialog", { name: "Reset credentials?" });
  const contBtn = dialog.getByRole("button", { name: "Continue", exact: true });
  await expect(contBtn).toHaveClass(/dialog-click-guard/);
  const contBox = (await contBtn.boundingBox())!;
  await page.mouse.click(contBox.x + contBox.width / 2, contBox.y + contBox.height / 2);

  await expect(dialog).toBeVisible();
  expect(patches).toEqual([]);
});

test("navigating Back cancels an open confirm dialog and sends no request", async ({ authedPage: page }) => {
  page.on("dialog", () => { throw new Error("no browser confirm any more"); });
  const logouts: string[] = [];
  page.on("request", (req) => {
    if (req.method() === "POST" && req.url().includes("/api/logout")) logouts.push(req.url());
  });

  await expect(page).toHaveURL(/\/dashboard$/);
  await page.getByRole("link", { name: "Settings" }).click();
  await expect(page).toHaveURL(/\/settings$/);
  const account = await openSection(page, "Account");
  await account.getByRole("button", { name: "Logout" }).click();
  await expect(page.getByRole("dialog", { name: "Log out?" })).toBeVisible();

  await page.goBack();
  await expect(page).toHaveURL(/\/dashboard$/);
  await expect(page.getByRole("dialog", { name: "Log out?" })).toHaveCount(0);
  expect(logouts).toEqual([]);
});
