// @vitest-environment jsdom
// Reports, for the year whose IRS forms BitcoinTX ships as the IRS's drafts
// (#1114, the owner's decision, 2026-12-03): the draft stays offered until
// BitcoinTX has that year's final forms, no longer only until 1 January
// after the year. Once the year is over, the screen says more than
// "preview": these are still the IRS's drafts, not for filing, and a newer
// BitcoinTX brings the final ones (the words a year without forms gets,
// utils/irsForms.ts). No place promises a version or a date.
import "../test/setup";
import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";
import api from "../api";
import { ToastProvider } from "../contexts/ToastContext";
import Reports from "./Reports";

// GET /reports/years from a BitcoinTX that ships 2026's drafts, in 2026 and from 1 January 2027
const DURING = { ledger_years: [2026, 2025, 2024, 2023], form_years: [2024, 2025, 2026], draft_years: [2026] };
const AFTER = { ledger_years: [2027, 2026, 2025, 2024, 2023], form_years: [2024, 2025, 2026], draft_years: [2026] };

const PREVIEW =
  "Preview: these are the IRS's draft 2026 forms, marked DRAFT — DO NOT FILE on every page. Don't file them: a " +
  "newer BitcoinTX brings the final ones once the IRS has published them (usually in December or January).";
const STILL_DRAFTS =
  "These are still the IRS's draft 2026 forms, marked DRAFT — DO NOT FILE on every page: BitcoinTX has no final " +
  "ones yet. Don't file them. A newer BitcoinTX brings the final ones once the IRS has published them (usually in " +
  "December or January): update when one is offered.";

async function mount(years: unknown) {
  vi.spyOn(api, "get").mockResolvedValue({ data: years });
  render(<ToastProvider><Reports /></ToastProvider>);
  await waitFor(() => expect(option("2025")).not.toBeNull());
}

const option = (year: string) =>
  document.querySelector<HTMLOptionElement>(`#report-tax-year option[value="${year}"]`);
const choose = (year: string) => fireEvent.change(screen.getByLabelText("Tax year"), { target: { value: year } });
const irsReports = () => fireEvent.click(screen.getByLabelText(/^IRS Reports/));
const notes = () => Array.from(document.querySelectorAll(".note-warning")).map((n) => n.textContent);
const exportButton = () => screen.getByRole("button", { name: "Export" }) as HTMLButtonElement;

afterEach(() => vi.restoreAllMocks());

describe("Reports, for the year BitcoinTX ships the IRS's draft forms of", () => {
  it("during the year: a preview, not for filing, with no day it ends on", async () => {
    await mount(DURING);
    choose("2026");
    irsReports();
    expect(option("2026")?.textContent).toBe("2026 – IRS draft (preview, not for filing)");
    expect(notes()).toEqual([PREVIEW]);
    expect(notes().join()).not.toMatch(/ends on|January 1/);
    expect(exportButton().disabled).toBe(false);
  });

  it("once the year is over: still offered, still the IRS's drafts, and it says so", async () => {
    await mount(AFTER);
    choose("2026");
    irsReports();
    expect(option("2026")?.disabled).toBe(false);
    expect(option("2026")?.textContent).toBe("2026 – still the IRS's draft (not for filing)");
    expect(notes()).toEqual([STILL_DRAFTS]);
    expect(exportButton().disabled).toBe(false);
  });

  it("once the year is over: the year that has only begun has no forms yet, as before", async () => {
    await mount(AFTER);
    irsReports();
    expect(option("2027")?.disabled).toBe(true);
    expect(option("2027")?.textContent).toBe("2027 (no IRS forms yet)");
  });

  it("the draft's words show only for IRS Reports", async () => {
    await mount(AFTER);
    choose("2026");
    expect(option("2026")?.textContent).toBe("2026");
    expect(notes()).toEqual([]);
  });
});
