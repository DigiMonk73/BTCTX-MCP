// Styled confirmation dialogs (#1135): Escape inside TransactionPanel closes
// only the confirm dialog (never the panel underneath), deleting a saved
// exchange mapping uses the styled dialog, and narrow phone viewports keep
// both buttons inside the dialog and screen without native browser confirms.
import type { Locator } from "@playwright/test";
import {
  test, expect, answerConfirm, createTx, listTx, openSection, seedFunds, DELETE_ANYWAY,
} from "./fixtures";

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
