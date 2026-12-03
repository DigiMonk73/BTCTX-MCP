// @vitest-environment jsdom
// Reports, for a year whose shipped preview of the IRS's draft forms has
// ended (1 January after the year) while this version has no final forms
// for it (#1110): the screen says to update BitcoinTX and that the other
// two reports still work, and the forms can't be exported. The day before,
// the year is still the IRS's draft, marked a preview.
import "../test/setup";
import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";
import api from "../api";
import { ToastProvider } from "../contexts/ToastContext";
import Reports from "./Reports";

// GET /reports/years as the server answers it on each side of the cut-off
const THE_DAY_BEFORE = { ledger_years: [2026, 2025, 2024, 2023], form_years: [2024, 2025, 2026], draft_years: [2026] };
const FROM_THE_CUT_OFF = { ledger_years: [2027, 2026, 2025, 2024, 2023], form_years: [2024, 2025], draft_years: [] };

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

describe("Reports, once a year's preview of the IRS's drafts has ended", () => {
  it("the day before: the year is the IRS's draft, a preview that says when it ends", async () => {
    await mount(THE_DAY_BEFORE);
    choose("2026");
    irsReports();
    expect(option("2026")?.textContent).toBe("2026 – IRS draft (preview, not for filing)");
    expect(notes()).toEqual([
      "Preview: these are the IRS's draft 2026 forms, marked DRAFT — DO NOT FILE on every page. Don't file them: " +
        "update BitcoinTX for the final forms once the IRS publishes them. The preview ends on January 1, 2027.",
    ]);
    expect(exportButton().disabled).toBe(false);
  });

  it("from the cut-off: it says to update BitcoinTX, and the forms can't be exported", async () => {
    await mount(FROM_THE_CUT_OFF);
    choose("2026");
    irsReports();
    expect(notes()).toEqual([
      "Update BitcoinTX to get the final IRS forms for 2026 (the IRS usually publishes them in December or " +
        "January). The Complete Tax Report and Transaction History work for any year.",
    ]);
    expect(exportButton().disabled).toBe(true);
    expect(option("2026")?.disabled).toBe(true);
    expect(option("2026")?.textContent).not.toContain("draft");
  });

  it("from the cut-off: the Complete Tax Report of that year is offered as always", async () => {
    await mount(FROM_THE_CUT_OFF);
    choose("2026");
    expect(notes()).toEqual([]);
    expect(option("2026")?.textContent).toBe("2026");
    expect(exportButton().disabled).toBe(false);
  });
});
