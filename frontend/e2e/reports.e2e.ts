// Reports: each export downloads the right file with the right figures.
import { test, expect, seedKnownLedger, pdfText } from "./fixtures";
import type { Page } from "@playwright/test";
import { readFileSync, writeFileSync } from "node:fs";

async function exportReport(page: Page, report: string, year: string) {
  await page.getByRole("link", { name: "Reports" }).click();
  await page.getByLabel("Tax Year").selectOption(year);
  await page.getByLabel(report).check();
  const download = page.waitForEvent("download");
  await page.getByRole("button", { name: "Export" }).click();
  const d = await download;
  return { name: d.suggestedFilename(), file: (await d.path())! };
}

test("export needs a year", async ({ authedPage: page }) => {
  await page.getByRole("link", { name: "Reports" }).click();
  await expect(page.getByText("BitcoinTX is software, not tax, legal or financial advice.")).toBeVisible();
  await page.getByRole("button", { name: "Export" }).click();
  await expect(page.getByText("Please enter a valid year (e.g. 2024).")).toBeVisible();
});

test("the tax year is a list from the first transaction to this year; IRS forms only where they exist", async ({ authedPage: page }) => {
  await seedKnownLedger(page.request);
  await page.getByRole("link", { name: "Reports" }).click();
  const year = page.getByLabel("Tax Year");
  const thisYear = new Date().getFullYear();
  await expect(year.locator("option").nth(1)).toHaveText(String(thisYear));
  await expect(year.locator("option").last()).toHaveText("2023");
  await expect(year.locator('option[value="2023"]')).toBeEnabled();

  // No IRS forms for 2023 (final forms ship from 2024): it can't be picked for them.
  await year.selectOption("2023");
  await page.getByLabel("IRS Reports (Form 8949, Schedule D, etc.)").check();
  await expect(year.locator('option[value="2023"]')).toBeDisabled();
  await expect(page.getByText("BitcoinTX has no IRS forms for 2023. The Complete Tax Report")).toBeVisible();
  await expect(page.getByRole("button", { name: "Export" })).toBeDisabled();
  await year.selectOption("2024");
  await expect(page.getByRole("button", { name: "Export" })).toBeEnabled();
});

test("complete tax report PDF", async ({ authedPage: page }) => {
  await seedKnownLedger(page.request);
  const { name, file } = await exportReport(page, "Complete Tax Report", "2024");
  expect(name).toBe("CompleteTaxReport_2024.pdf");
  expect(readFileSync(file).subarray(0, 4).toString()).toBe("%PDF");
  const text = pdfText(file);
  if (process.env.E2E_DUMP) writeFileSync(`${process.env.E2E_DUMP}/${name}.txt`, text);
  test.info().attach("text", { body: text });
  expect(text).toContain("2024");
  // Long-term sale: proceeds, basis, gain.
  expect(text).toMatch(/\$9,000\.00[\s\S]*\$2,000\.00[\s\S]*\$7,000\.00/);
  expect(text).toMatch(/\$500\.00/); // income
  expect(text).toMatch(/\$13,498\.00/); // basis still held at year end
  expect(text).toMatch(/\$20,454\.61 per BTC/);
});

test("IRS Form 8949 / Schedule D PDF", async ({ authedPage: page }) => {
  await seedKnownLedger(page.request);
  const { name, file } = await exportReport(page, "IRS Reports (Form 8949, Schedule D, etc.)", "2024");
  expect(name).toBe("IRSReports(Form8949,ScheduleD,etc.)_2024.pdf");
  expect(readFileSync(file).subarray(0, 4).toString()).toBe("%PDF");
  const text = pdfText(file);
  if (process.env.E2E_DUMP) writeFileSync(`${process.env.E2E_DUMP}/${name}.txt`, text);
  test.info().attach("text", { body: text });
  // Form 8949 Part II row for the long-term sale: description, acquired,
  // sold, proceeds, basis, gain; then the same totals on the Part's line 2
  // "Totals" and on Schedule D.
  const row = /0\.10000000 BTC\s+01\/10\/2023\s+03\/01\/2024\s+9,?000\.00\s+2,?000\.00\s+7,?000\.00/g;
  expect(text.match(row)).toHaveLength(1);
  expect(text.match(/9,?000\.00\s+2,?000\.00\s+7,?000\.00/g)).toHaveLength(3);
  // No short-term sales in 2024.
  expect(text).not.toMatch(/0\.25000000 BTC/);
});

test("transaction history PDF, chosen in Format", async ({ authedPage: page }) => {
  await seedKnownLedger(page.request);
  await page.getByRole("link", { name: "Reports" }).click();
  await page.getByLabel("Tax Year").selectOption("2023");
  await page.getByLabel("Transaction History").check();
  await page.getByLabel("Format").selectOption("pdf");
  const download = page.waitForEvent("download");
  await page.getByRole("button", { name: "Export" }).click();
  const d = await download;
  expect(d.suggestedFilename()).toBe("TransactionHistory_2023.pdf");
  const file = (await d.path())!;
  expect(readFileSync(file).subarray(0, 4).toString()).toBe("%PDF");
  const text = pdfText(file);
  expect(text).toContain("Transaction History");
  expect(text).toMatch(/Page 1 of \d/);
  // The other reports are PDF only: no choice
  for (const other of ["Complete Tax Report", "IRS Reports (Form 8949, Schedule D, etc.)"]) {
    await page.getByLabel(other).check();
    await expect(page.getByLabel("Format")).toHaveValue("pdf");
    await expect(page.getByRole("combobox", { name: "Format" })).toHaveCount(0);
  }
  // Back on the history, it starts as a CSV again
  await page.getByLabel("Transaction History").check();
  await expect(page.getByLabel("Format")).toHaveValue("csv");
});

test("transaction history CSV", async ({ authedPage: page }) => {
  await seedKnownLedger(page.request);
  const { name, file } = await exportReport(page, "Transaction History", "2023");
  expect(name).toBe("TransactionHistory_2023.csv");
  await expect(page.getByLabel("Format")).toHaveValue("csv");
  const text = readFileSync(file, "utf8");
  test.info().attach("csv", { body: text });
  const lines = text.trim().split(/\r?\n/);
  // Header + the 2023 rows: deposit, buy, sell, transfer.
  expect(lines).toHaveLength(5);
  expect(text).toContain("Sell");
  expect(text).toContain("Transfer");
  expect(text).not.toContain("2024-");
});
