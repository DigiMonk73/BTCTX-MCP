// @vitest-environment jsdom
// Reports, for a year this version has no IRS forms for, neither final nor
// a draft (#1110): a year that is over while no draft of it ships is told a
// newer BitcoinTX brings its forms and to update when one is offered, never
// "update" alone (the newest BitcoinTX may not have them yet); the year
// that has only begun is told when its forms come; a year before
// BitcoinTX's forms that it has none. None can be exported. Asked for
// anyway, from a page whose list of years didn't load, the screen shows the
// server's refusal, which says the same.
//
// A year with a shipped draft is reportsDraftAfterTheYear1114.test.tsx's.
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
  "BitcoinTX has no IRS forms for 2027 yet. The IRS publishes them around the end of that year (usually in " +
  `December or January), and a newer BitcoinTX brings them then. ${OTHERS}`;

// GET /reports/years in 2027 from a BitcoinTX with the final forms of 2024 and 2025 and no draft of 2026
const YEARS = { ledger_years: [2027, 2026, 2025, 2024, 2023], form_years: [2024, 2025], draft_years: [] };

async function mount(years: () => Promise<unknown> = async () => ({ data: YEARS })) {
  vi.spyOn(api, "get").mockImplementation(years);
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

describe("Reports, for a year BitcoinTX has no IRS forms for", () => {
  it("a year that is over: a newer BitcoinTX brings the forms, and they can't be exported", async () => {
    await mount();
    choose("2026");
    irsReports();
    expect(notes()).toEqual([A_NEWER_ONE]);
    expect(exportButton().disabled).toBe(true);
  });

  it("the year list says so too, where the year can't be chosen", async () => {
    await mount();
    irsReports();
    expect(option("2026")?.disabled).toBe(true);
    expect(option("2026")?.textContent).toBe("2026 (IRS forms come in a newer BitcoinTX)");
    expect(option("2027")?.textContent).toBe("2027 (no IRS forms yet)");
    expect(option("2023")?.textContent).toBe("2023 (no IRS forms)");
    expect(option("2025")?.textContent).toBe("2025");
  });

  it("the year that has only begun is told when its forms come, never to update now", async () => {
    await mount();
    choose("2027");
    irsReports();
    expect(notes()).toEqual([AT_THE_YEARS_END]);
    expect(notes().join()).not.toMatch(/update/i);
    expect(exportButton().disabled).toBe(true);
  });

  it("a year before BitcoinTX's forms has none, with no \"yet\"", async () => {
    await mount();
    choose("2023");
    irsReports();
    expect(notes()).toEqual([`BitcoinTX has no IRS forms for 2023. ${OTHERS}`]);
  });

  it("the Complete Tax Report of a year without forms is offered as always", async () => {
    await mount();
    choose("2026");
    expect(notes()).toEqual([]);
    expect(option("2026")?.textContent).toBe("2026");
    expect(exportButton().disabled).toBe(false);
  });

  it("asked for anyway, when the list of years didn't load: Export shows the server's refusal", async () => {
    await mount(async () => {
      throw new Error("offline");
    });
    choose("2026");
    irsReports();
    expect(exportButton().disabled).toBe(false); // nothing is known to be missing, so nothing is greyed
    // GET /reports/irs_reports?year=2026: 400, its JSON as the Blob a download carries
    vi.mocked(downloadPdfWithAxios).mockRejectedValue({
      response: { status: 400, data: new Blob([JSON.stringify({ detail: A_NEWER_ONE })]) },
    });
    fireEvent.click(exportButton());
    expect((await screen.findByRole("alert")).textContent).toContain(A_NEWER_ONE);
  });
});
