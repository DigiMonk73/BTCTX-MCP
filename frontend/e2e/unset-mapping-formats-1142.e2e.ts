// #1142: a saved exchange mapping made from a file that doesn't settle how
// numbers or dates are written stores null instead of forcing false, and asks
// the first time a later file depends on them. All files are synthetic.
import { test, expect, openSection } from "./fixtures";

const OTHER_CSV = "Other exchange CSV (match its columns)";

// File 1: 05/05/2025 (same either way) and whole numbers (1, 1000) -> settles neither format.
const FIRST_FILE = [
  "When,Type,Coins,Dollars",
  "05/05/2025 10:00,Bought,1,1000",
].join("\n") + "\n";

// File 2: 04/01/2025 (month first = Apr 1, day first = Jan 4) and whole numbers -> dates unclear.
const SECOND_FILE = [
  "When,Type,Coins,Dollars",
  "04/01/2025 10:00,Bought,1,1000",
].join("\n") + "\n";

// File 3: ISO date and ambiguous number ("1,000") -> numbers unclear while saved day_first stays fixed.
const THIRD_FILE = [
  "When,Type,Coins,Dollars",
  '2025-06-01 10:00,Bought,1,"1,000"',
].join("\n") + "\n";

interface ListedMapping {
  name: string;
  mapping?: { decimal_comma: boolean | null; day_first: boolean | null } | null;
}

test("saved mapping from an unsettled file asks on the first ambiguous date or number instead of guessing (#1142)", async ({ authedPage: page }) => {
  await page.getByRole("link", { name: "Settings" }).click();
  const card = await openSection(page, "Import from an exchange");

  // 1. Match and save on File 1 (05/05/2025, whole numbers): neither format question is asked.
  await card.getByLabel("Exchange file").selectOption({ label: OTHER_CSV });
  await card.getByLabel("Exchange CSV file").setInputFiles({
    name: "first.csv", mimeType: "text/csv", buffer: Buffer.from(FIRST_FILE),
  });
  await card.getByLabel("Date", { exact: true }).selectOption("When");
  await card.getByLabel("Bitcoin amount", { exact: true }).selectOption("Coins");
  await card.getByLabel("Dollar amount (if any)", { exact: true }).selectOption("Dollars");
  await card.getByLabel("What time zone are the file's times in?").selectOption("UTC");
  await expect(card.getByLabel("Numbers are written")).toHaveCount(0);
  await expect(card.getByLabel("Dates are written")).toHaveCount(0);
  await expect(card.getByRole("status")).toHaveCount(0);

  await card.getByLabel("Mapping's name").fill("Unset Formats Ex");
  const createSave = page.waitForResponse(
    (res) => res.url().endsWith("/api/import/exchange/mappings") && res.request().method() === "POST" && res.status() === 200,
  );
  const reloadAfterCreate = page.waitForResponse(
    (res) => res.url().endsWith("/api/import/exchange/mappings") && res.request().method() === "GET" && res.status() === 200,
  );
  await card.getByRole("button", { name: "Save this mapping" }).click();
  await createSave;
  await reloadAfterCreate;
  await expect(card.getByLabel("Exchange file")).toHaveValue(/^own-\d+$/);

  // Verify the saved mapping on the server stores null/null, not false/false.
  const listed1 = await (await page.request.get("/api/import/exchange/mappings")).json() as { mappings: ListedMapping[] };
  const saved1 = listed1.mappings.find((m) => m.name === "Unset Formats Ex");
  expect(saved1?.mapping?.decimal_comma).toBeNull();
  expect(saved1?.mapping?.day_first).toBeNull();

  // 2. Reuse the saved mapping on File 2 (04/01/2025): Dates are written is asked, Preview & Save disabled.
  await card.getByLabel("Unset Formats Ex CSV file").setInputFiles({
    name: "second.csv", mimeType: "text/csv", buffer: Buffer.from(SECOND_FILE),
  });
  await expect(card.getByLabel("Dates are written")).toHaveValue("");
  await expect(card.getByLabel("Numbers are written")).toHaveCount(0);
  await expect(card.getByRole("status")).toHaveText("Still to answer: How dates are written.");
  await expect(card.getByRole("button", { name: "Preview" })).toBeDisabled();
  await expect(card.getByRole("button", { name: "Save this mapping" })).toBeDisabled();

  // 3. Choose Day first: Preview reads 4 January 2025, and saving stores day_first=true with decimal_comma=null.
  await card.getByLabel("Dates are written").selectOption("day");
  await expect(card.getByRole("status")).toHaveCount(0);
  await expect(card.getByRole("button", { name: "Preview" })).toBeEnabled();

  const previewResponse = page.waitForResponse(
    (res) => res.url().endsWith("/api/import/exchange/preview") && res.request().method() === "POST",
  );
  await card.getByRole("button", { name: "Preview" }).click();
  const previewBody = await (await previewResponse).json() as { proposals: { date: string }[] };
  expect(previewBody.proposals[0].date).toMatch(/^2025-01-04T10:00:00/);
  await expect(card.getByRole("cell", { name: /1\/4\/2025/ })).toBeVisible();
  await expect(card.getByRole("cell", { name: /4\/1\/2025/ })).toHaveCount(0);

  // Wait for PUT and the reload GET rather than toast text (the first save's toast is still mounted for 5s).
  const updateSave = page.waitForResponse(
    (res) => /\/api\/import\/exchange\/mappings\/own-\d+$/.test(res.url()) && res.request().method() === "PUT" && res.status() === 200,
  );
  const reloadAfterUpdate = page.waitForResponse(
    (res) => res.url().endsWith("/api/import/exchange/mappings") && res.request().method() === "GET" && res.status() === 200,
  );
  await card.getByRole("button", { name: "Save this mapping" }).click();
  await updateSave;
  await reloadAfterUpdate;
  await expect(card.getByRole("button", { name: "Save this mapping" })).toBeEnabled();

  const listed2 = await (await page.request.get("/api/import/exchange/mappings")).json() as { mappings: ListedMapping[] };
  const saved2 = listed2.mappings.find((m) => m.name === "Unset Formats Ex");
  expect(saved2?.mapping?.decimal_comma).toBeNull();
  expect(saved2?.mapping?.day_first).toBe(true);

  // 4. Reuse on File 3 (ISO date, ambiguous "1,000"): saved day_first stays shown, Numbers are written is asked.
  await card.getByLabel("Unset Formats Ex CSV file").setInputFiles({
    name: "third.csv", mimeType: "text/csv", buffer: Buffer.from(THIRD_FILE),
  });
  await expect(card.getByLabel("Dates are written")).toHaveValue("day");
  await expect(card.getByLabel("Numbers are written")).toHaveValue("");
  await expect(card.getByRole("status")).toHaveText("Still to answer: How numbers are written.");
  await expect(card.getByRole("button", { name: "Preview" })).toBeDisabled();
});
