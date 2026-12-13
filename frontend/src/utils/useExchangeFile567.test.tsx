// @vitest-environment jsdom
// B5b (#567): the exchange file the import reads, its mapping and its routes.
import "../test/setup";
import { act, renderHook, waitFor } from "@testing-library/react";
import type { AxiosResponse } from "axios";
import { describe, expect, it, vi } from "vitest";
import api from "../api";
import { MATCH_COLUMNS } from "./exchangeMapping";
import { useExchangeFile } from "./useExchangeFile";

const OWN: OwnMapping = {
  name: "Example Exchange", columns: { date: "When", kind: "Type", btc: "Coins" }, kinds: { Bought: "buy" },
  zone: "UTC", dollars_after_fee: [], send_fee_included: false, decimal_comma: false, day_first: false,
  btc_assets: ["BTC"], done: [],
};
const MAPPINGS: ExchangeMapping[] = [
  { id: "river", name: "River", ready_made: true, help: "" },
  { id: "kraken", name: "Kraken", ready_made: true, help: "" },
  { id: "own-1", name: "Example Exchange", ready_made: false, help: "", mapping: OWN },
];
const COLUMNS: FileColumnsResponse = {
  header_row: 1, columns: ["Timestamp", "Type", "Amount BTC"], samples: [], values: { Type: ["Buy", "Card"] },
  looks_like: null,
};

function answered<T>(data: T): AxiosResponse<T> {
  return { data, status: 200, statusText: "OK", headers: {}, config: {} as AxiosResponse["config"] };
}

const toast = { error: vi.fn(), success: vi.fn() };
const FILE = new File(["Timestamp,Type,Amount BTC\n"], "f.csv", { type: "text/csv" });

function setUp() {
  vi.restoreAllMocks();
  vi.spyOn(api, "get").mockResolvedValue(answered({ mappings: MAPPINGS }));
  return vi.spyOn(api, "post").mockImplementation(async (url, body) => {
    if (url === "/import/exchange/columns") return answered(COLUMNS);
    if (url === "/import/exchange/mappings") { // as the server answers: the mapping saved, under its new id
      const mapping = body as OwnMapping;
      return answered({ id: "own-2", name: mapping.name, ready_made: false, help: "", mapping });
    }
    throw new Error(`unexpected ${url}`);
  });
}

describe("useExchangeFile", () => {
  it("reads River's file by River's own routes, as before", async () => {
    setUp();
    const { result } = renderHook(() => useExchangeFile(toast));
    await waitFor(() => expect(result.current.mappings).toEqual(MAPPINGS));
    expect(result.current.urls).toEqual({ preview: "/import/river/preview", execute: "/import/river/execute" });
    const form = new FormData();
    result.current.addMapping(form);
    expect(form.has("mapping_id") || form.has("mapping")).toBe(false);
    expect(result.current.name).toBe("River");
  });

  it("reads a ready-made mapping's file by its id on the exchange routes", async () => {
    setUp();
    const { result } = renderHook(() => useExchangeFile(toast));
    await waitFor(() => expect(result.current.mappings).toBeDefined());
    await act(async () => result.current.choose("kraken", null));
    expect(result.current.urls).toEqual({ preview: "/import/exchange/preview", execute: "/import/exchange/execute" });
    const form = new FormData();
    result.current.addMapping(form);
    expect(form.get("mapping_id")).toBe("kraken");
    expect(result.current.matching).toBe(false);
  });

  it("matches another exchange's columns, guessing what their names say, and sends the draft", async () => {
    setUp();
    const { result } = renderHook(() => useExchangeFile(toast));
    await waitFor(() => expect(result.current.mappings).toBeDefined());
    await act(async () => result.current.choose(MATCH_COLUMNS, FILE));
    expect(result.current.columns).toEqual(COLUMNS);
    expect(result.current.draft.columns).toMatchObject({ date: "Timestamp", kind: "Type", btc: "Amount BTC" });
    expect(result.current.draft.kinds).toEqual({ Buy: "buy" });
    // The file's zone is asked, never assumed (#1131): no preview until it's said
    expect(result.current.ready).toBe(false);
    act(() => result.current.setDraft({ ...result.current.draft, zone: "America/Chicago" }));
    expect(result.current.ready).toBe(true);
    const form = new FormData();
    result.current.addMapping(form);
    expect(JSON.parse(String(form.get("mapping")))).toMatchObject({
      columns: { date: "Timestamp" }, kinds: { Buy: "buy" }, zone: "America/Chicago" });
  });

  it("opens a saved mapping in the matcher, and saving a new one chooses it", async () => {
    const posted = setUp();
    const { result } = renderHook(() => useExchangeFile(toast));
    await waitFor(() => expect(result.current.mappings).toBeDefined());
    await act(async () => result.current.choose("own-1", FILE));
    expect(result.current.matching).toBe(true);
    expect(result.current.draft.name).toBe("Example Exchange");
    await act(async () => result.current.choose(MATCH_COLUMNS, FILE));
    act(() => result.current.setDraft({ ...result.current.draft, name: "Another one" }));
    await act(async () => result.current.save());
    expect(posted).toHaveBeenCalledWith("/import/exchange/mappings", expect.objectContaining({ name: "Another one" }));
    expect(result.current.chosenId).toBe("own-2");
  });

  // #1131's review: a saved mapping reads its files as it was saved, whatever a file's own values say
  it("sends and saves a saved mapping's own number and date answers, never what the file's cells say", async () => {
    const stored = { ...OWN, decimal_comma: false, day_first: true };
    setUp();
    vi.spyOn(api, "get").mockResolvedValue(answered({ mappings: [{ ...MAPPINGS[2], mapping: stored }] }));
    vi.spyOn(api, "post").mockResolvedValue(answered({
      ...COLUMNS, columns: ["When", "Type", "Coins"], numbers: { Coins: "comma" }, date_orders: { When: "month" } }));
    const put = vi.spyOn(api, "put").mockResolvedValue(answered({ ...MAPPINGS[2], mapping: stored }));
    const { result } = renderHook(() => useExchangeFile(toast));
    await waitFor(() => expect(result.current.mappings).toBeDefined());
    await act(async () => result.current.choose("own-1", FILE));
    expect(result.current.ready).toBe(true);
    const form = new FormData();
    result.current.addMapping(form);
    expect(JSON.parse(String(form.get("mapping")))).toEqual(stored);
    await act(async () => result.current.save());
    expect(put).toHaveBeenCalledWith("/import/exchange/mappings/own-1", stored);
  });

  it("holds a mapping just saved as a saved one: its answers are the stored ones from then on", async () => {
    setUp();
    const { result } = renderHook(() => useExchangeFile(toast));
    await waitFor(() => expect(result.current.mappings).toBeDefined());
    await act(async () => result.current.choose(MATCH_COLUMNS, FILE));
    expect(result.current.draft.saved).toBe(false);
    act(() => result.current.setDraft({ ...result.current.draft, name: "Another one" }));
    await act(async () => result.current.save());
    expect(result.current.draft).toMatchObject({ saved: true, name: "Another one" });
  });

  // #1131's re-check: the draft kept after a delete was still read as the saved mapping it no longer is
  it("holds the matching kept after a delete as a new one: its numbers and dates are the file's, or asked", async () => {
    const stored = { ...OWN, decimal_comma: false, day_first: false };
    setUp();
    vi.spyOn(api, "get").mockResolvedValue(answered({ mappings: [{ ...MAPPINGS[2], mapping: stored }] }));
    vi.spyOn(api, "post").mockResolvedValue(answered({
      ...COLUMNS, columns: ["When", "Type", "Coins"], numbers: { Coins: "unclear" }, date_orders: { When: "day" } }));
    vi.spyOn(api, "delete").mockResolvedValue(answered(undefined));
    const { result } = renderHook(() => useExchangeFile(toast));
    await waitFor(() => expect(result.current.mappings).toBeDefined());
    await act(async () => result.current.choose("own-1", FILE));
    expect(result.current.ready).toBe(true);
    await act(async () => result.current.remove());
    expect(result.current.chosenId).toBe(MATCH_COLUMNS);
    expect(result.current.draft).toMatchObject({
      saved: false, name: "Example Exchange", zone: "UTC", decimalComma: null, dayFirst: null });
    // The numbers are asked, as of any new matching of this file, and the dates are the file's own
    expect(result.current.ready).toBe(false);
    act(() => result.current.setDraft({ ...result.current.draft, decimalComma: true }));
    const form = new FormData();
    result.current.addMapping(form);
    expect(JSON.parse(String(form.get("mapping")))).toMatchObject({ decimal_comma: true, day_first: true });
  });

  // #1142: deleting a saved mapping also clears savedNumbers so a file's settled numbers win again
  it("after deleting a saved mapping, a file's settled numbers take effect instead of the old saved false", async () => {
    const stored = { ...OWN, decimal_comma: false, day_first: false };
    setUp();
    vi.spyOn(api, "get").mockResolvedValue(answered({ mappings: [{ ...MAPPINGS[2], mapping: stored }] }));
    vi.spyOn(api, "post").mockResolvedValue(answered({
      ...COLUMNS, columns: ["When", "Type", "Coins"], numbers: { Coins: "comma" }, date_orders: {},
    }));
    vi.spyOn(api, "delete").mockResolvedValue(answered(undefined));
    const { result } = renderHook(() => useExchangeFile(toast));
    await waitFor(() => expect(result.current.mappings).toBeDefined());
    await act(async () => result.current.choose("own-1", FILE));
    await act(async () => result.current.remove());
    expect(result.current.draft).toMatchObject({ saved: false, savedNumbers: false, savedDates: false });
    expect(result.current.ready).toBe(true);
    const form = new FormData();
    result.current.addMapping(form);
    expect(JSON.parse(String(form.get("mapping")))).toMatchObject({ decimal_comma: true, day_first: null });
  });

  // The review of that fix: an answer for the file's columns that arrives after the delete brought the saved draft back
  it("drops a file's columns that arrive after its mapping is deleted: the deleted mapping's draft never comes back", async () => {
    const stored = { ...OWN, decimal_comma: false, day_first: false };
    setUp();
    vi.spyOn(api, "get").mockResolvedValue(answered({ mappings: [{ ...MAPPINGS[2], mapping: stored }] }));
    let arrive: (answer: AxiosResponse<FileColumnsResponse>) => void = () => {};
    vi.spyOn(api, "post").mockReturnValue(new Promise((resolve) => { arrive = resolve; }));
    vi.spyOn(api, "delete").mockResolvedValue(answered(undefined));
    const { result } = renderHook(() => useExchangeFile(toast));
    await waitFor(() => expect(result.current.mappings).toBeDefined());
    act(() => { void result.current.choose("own-1", FILE); });
    await act(async () => result.current.remove());
    await act(async () => arrive(answered({
      ...COLUMNS, columns: ["When", "Type", "Coins"], numbers: { Coins: "comma" }, date_orders: { When: "day" } })));
    expect(result.current.chosenId).toBe(MATCH_COLUMNS);
    expect(result.current.draft.saved).toBe(false);
    // No columns read for this choice yet, so nothing can be previewed by the deleted mapping's answers
    expect(result.current.columns).toBeNull();
    expect(result.current.ready).toBe(false);
  });

  it("keeps the owner's matching for a new file with the same columns, and guesses again for other columns", async () => {
    setUp();
    const { result } = renderHook(() => useExchangeFile(toast));
    await waitFor(() => expect(result.current.mappings).toBeDefined());
    await act(async () => result.current.choose(MATCH_COLUMNS, FILE));
    act(() => result.current.setDraft({ ...result.current.draft, name: "Mine", kinds: { Buy: "buy", Card: "leave out" } }));
    await act(async () => result.current.fileChosen(FILE));
    expect(result.current.draft).toMatchObject({ name: "Mine", kinds: { Buy: "buy", Card: "leave out" } });
    vi.spyOn(api, "post").mockResolvedValue(answered({ ...COLUMNS, columns: ["Other", "Columns"], values: {} }));
    await act(async () => result.current.fileChosen(FILE));
    expect(result.current.draft.name).toBe("");
  });

  it("never lets a late answer for an earlier file replace a newer one's columns", async () => {
    setUp();
    let answerFirst: (v: AxiosResponse<FileColumnsResponse>) => void = () => {};
    const { result } = renderHook(() => useExchangeFile(toast));
    await waitFor(() => expect(result.current.mappings).toBeDefined());
    const posted = vi.spyOn(api, "post");
    posted.mockImplementationOnce(() => new Promise((resolve) => { answerFirst = resolve as typeof answerFirst; }));
    posted.mockResolvedValueOnce(answered({ ...COLUMNS, header_row: 2 }));
    let first: Promise<void> = Promise.resolve();
    await act(async () => { first = result.current.choose(MATCH_COLUMNS, FILE); });
    await act(async () => result.current.fileChosen(FILE));
    await act(async () => { answerFirst(answered({ ...COLUMNS, header_row: 1 })); await first; });
    expect(result.current.columns?.header_row).toBe(2);
  });

  it("names an own mapping by its draft when the list can't be read again", async () => {
    setUp();
    const { result } = renderHook(() => useExchangeFile(toast));
    await waitFor(() => expect(result.current.mappings).toBeDefined());
    await act(async () => result.current.choose(MATCH_COLUMNS, FILE));
    act(() => result.current.setDraft({ ...result.current.draft, name: "Another one" }));
    vi.spyOn(api, "get").mockRejectedValue(new Error("offline"));
    await act(async () => result.current.save());
    expect(result.current.name).toBe("Another one");
  });

  it("can't preview a matched file until it says what each column holds", async () => {
    setUp();
    vi.spyOn(api, "post").mockResolvedValue(answered({ ...COLUMNS, columns: ["When", "Coins"], values: {} }));
    const { result } = renderHook(() => useExchangeFile(toast));
    await waitFor(() => expect(result.current.mappings).toBeDefined());
    await act(async () => result.current.choose(MATCH_COLUMNS, FILE));
    expect(result.current.ready).toBe(false);
  });
});
