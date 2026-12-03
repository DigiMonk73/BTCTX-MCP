// @vitest-environment jsdom
// Reports, for a year this version has no IRS forms for (#1110). Above all
// the year whose shipped preview of the IRS's drafts has ended (1 January
// after the year) before a version with its final forms is installed: the
// screen says a newer BitcoinTX brings them and to update when one is
// offered, never "update" alone (the newest BitcoinTX may not have them
// yet), and the forms can't be exported. The year that has only begun is
// told when its forms come, and a year before BitcoinTX's forms that it has
// none. The day before the cut-off the year is still the IRS's draft. A
// page left open over the cut-off still asks for the forms: it shows the
// server's refusal, which says the same.
import "../test/setup";
import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";
import api, { downloadPdfWithAxios } from "../api";
import ToastContainer from "../components/ToastContainer";
import { ToastProvider } from "../contexts/ToastContext";
import Reports from "./Reports";

vi.mock("../api", async (original) => ({
  ...(await original<typeof import("../api")>()),
  downloadPdfWithAxios: vi.fn(),
}));

const OTHERS = "The Complete Tax Report and Transaction History work for any year.";
const A_NEWER_ONE =
  "BitcoinTX has no IRS forms for 2026 yet. A newer BitcoinTX brings the final ones once the IRS has published " +
  `them (usually in December or January): update when one is offered. ${OTHERS}`;
const AT_THE_YEARS_END =
  "BitcoinTX has no IRS forms for 2027 yet. The IRS publishes them around the end of the year (usually in " +
  `December or January), and a newer BitcoinTX brings them then. ${OTHERS}`;

// GET /reports/years as the server answers it on each side of the cut-off
const THE_DAY_BEFORE = { ledger_years: [2026, 2025, 2024, 2023], form_years: [2024, 2025, 2026], draft_years: [2026] };
const FROM_THE_CUT_OFF = { ledger_years: [2027, 2026, 2025, 2024, 2023], form_years: [2024, 2025], draft_years: [] };

async function mount(years: unknown) {
  vi.spyOn(api, "get").mockResolvedValue({ data: years });
  render(<ToastProvider><Reports /><ToastContainer /></ToastProvider>);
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

  it("from the cut-off: a newer BitcoinTX brings the forms, and they can't be exported", async () => {
    await mount(FROM_THE_CUT_OFF);
    choose("2026");
    irsReports();
    expect(notes()).toEqual([A_NEWER_ONE]);
    expect(exportButton().disabled).toBe(true);
  });

  it("from the cut-off: the year list says so too, where the year can't be chosen", async () => {
    await mount(FROM_THE_CUT_OFF);
    irsReports();
    expect(option("2026")?.disabled).toBe(true);
    expect(option("2026")?.textContent).toBe("2026 (IRS forms come in a newer BitcoinTX)");
    expect(option("2027")?.textContent).toBe("2027 (no IRS forms yet)");
    expect(option("2023")?.textContent).toBe("2023 (no IRS forms yet)");
    expect(option("2025")?.textContent).toBe("2025");
  });

  it("the year that has only begun is told when its forms come, never to update now", async () => {
    await mount(FROM_THE_CUT_OFF);
    choose("2027");
    irsReports();
    expect(notes()).toEqual([AT_THE_YEARS_END]);
    expect(notes().join()).not.toMatch(/update/i);
    expect(exportButton().disabled).toBe(true);
  });

  it("a year before BitcoinTX's forms has none, with no \"yet\"", async () => {
    await mount(FROM_THE_CUT_OFF);
    choose("2023");
    irsReports();
    expect(notes()).toEqual([`BitcoinTX has no IRS forms for 2023. ${OTHERS}`]);
  });

  it("from the cut-off: the Complete Tax Report of that year is offered as always", async () => {
    await mount(FROM_THE_CUT_OFF);
    choose("2026");
    expect(notes()).toEqual([]);
    expect(option("2026")?.textContent).toBe("2026");
    expect(exportButton().disabled).toBe(false);
  });

  it("a page left open over the cut-off: Export shows the server's refusal, which says the same", async () => {
    await mount(THE_DAY_BEFORE);
    choose("2026");
    irsReports();
    // GET /reports/irs_reports?year=2026 from 1 January: 400, its JSON as the Blob a download carries
    vi.mocked(downloadPdfWithAxios).mockRejectedValue({
      response: { status: 400, data: new Blob([JSON.stringify({ detail: A_NEWER_ONE })]) },
    });
    fireEvent.click(exportButton());
    expect((await screen.findByRole("alert")).textContent).toContain(A_NEWER_ONE);
  });
});
