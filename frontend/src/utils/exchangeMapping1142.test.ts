// #1142: a mapping saved from a file that doesn't settle how numbers or dates
// are written stores null ("not yet said") instead of forcing false, and asks
// the first time a later file depends on them.
import { describe, expect, it } from "vitest";
import { draftFrom, emptyDraft, mappingFrom, reading, stillToAnswer, type Draft } from "./exchangeMapping";

const file = (more: Partial<FileColumnsResponse> = {}): FileColumnsResponse => ({
  header_row: 1,
  columns: ["When", "Type", "Coins", "Dollars"],
  samples: [["05/05/2025 10:00", "Bought", "1", "1000"]],
  values: { Type: ["Bought"] },
  looks_like: null,
  ...more,
});

const NEW_DRAFT: Draft = {
  ...emptyDraft(),
  name: "Example Exchange",
  columns: { date: "When", kind: "Type", btc: "Coins", usd: "Dollars" },
  kinds: { Bought: "buy" },
  zone: "UTC",
};

describe("unsettled number and date formats (#1142)", () => {
  it("stores null (not false) when a new mapping's file doesn't depend on numbers or dates", () => {
    const read = reading(NEW_DRAFT, file());
    expect(read.asked).toEqual(["zone"]);
    expect([read.decimalComma, read.dayFirst]).toEqual([null, null]);
    expect(stillToAnswer(NEW_DRAFT, file())).toEqual([]);

    const saved = mappingFrom(NEW_DRAFT, file());
    expect([saved.decimal_comma, saved.day_first]).toEqual([null, null]);
  });

  it("stores the settled format beside null for the unsettled one", () => {
    const pointOnly = file({ numbers: { Coins: "point", Dollars: "point" } });
    expect(mappingFrom(NEW_DRAFT, pointOnly)).toMatchObject({ decimal_comma: false, day_first: null });

    const dayOnly = file({ date_orders: { When: "day" } });
    expect(mappingFrom(NEW_DRAFT, dayOnly)).toMatchObject({ decimal_comma: null, day_first: true });
  });

  it("reusing a saved mapping with null formats asks on the first ambiguous file and blocks Preview/Save", () => {
    const unsetSaved = mappingFrom(NEW_DRAFT, file());
    expect([unsetSaved.decimal_comma, unsetSaved.day_first]).toEqual([null, null]);

    // A second file whose dates are ambiguous (04/01/2025): asked and blocked until answered.
    const ambigDates = file({ date_orders: { When: "unclear" } });
    const draft = draftFrom(unsetSaved);
    expect(reading(draft, ambigDates)).toMatchObject({ asked: ["zone", "dates"], decimalComma: null, dayFirst: null });
    expect(stillToAnswer(draft, ambigDates)).toEqual(["How dates are written"]);

    const answered = { ...draft, dayFirst: true };
    expect(stillToAnswer(answered, ambigDates)).toEqual([]);
    expect(mappingFrom(answered, ambigDates)).toMatchObject({ decimal_comma: null, day_first: true });

    // A file whose cells settle day-first and comma-decimals: read cleanly without asking.
    const settled = file({ numbers: { Dollars: "comma" }, date_orders: { When: "day" } });
    expect(reading(draft, settled)).toMatchObject({ asked: ["zone"], decimalComma: true, dayFirst: true });
    expect(stillToAnswer(draft, settled)).toEqual([]);
    expect(mappingFrom(draft, settled)).toMatchObject({ decimal_comma: true, day_first: true });
  });

  it("a saved mapping with one format saved and one null keeps the saved one fixed while asking for the null one", () => {
    const halfSaved: OwnMapping = {
      name: "Half Saved",
      columns: { date: "When", kind: "Type", btc: "Coins", usd: "Dollars" },
      kinds: { Bought: "buy" },
      zone: "UTC",
      dollars_after_fee: [],
      send_fee_included: false,
      decimal_comma: false,
      day_first: null,
      btc_assets: ["BTC"],
      done: [],
    };
    const draft = draftFrom(halfSaved);

    // Opposite numbers in the file never override the saved decimal_comma: false; ambiguous dates are asked.
    const nextFile = file({ numbers: { Dollars: "comma" }, date_orders: { When: "unclear" } });
    expect(reading(draft, nextFile)).toMatchObject({
      asked: ["zone", "numbers", "dates"],
      decimalComma: false,
      dayFirst: null,
    });
    expect(stillToAnswer(draft, nextFile)).toEqual(["How dates are written"]);

    // When dates don't depend on day_first, only saved numbers stays shown; dates stays null.
    const isoFile = file({ numbers: { Dollars: "comma" } });
    expect(reading(draft, isoFile)).toMatchObject({
      asked: ["zone", "numbers"],
      decimalComma: false,
      dayFirst: null,
    });
    expect(mappingFrom(draft, isoFile)).toMatchObject({ decimal_comma: false, day_first: null });
  });

  it("never leaks a stale hidden draft answer when switching to a file that doesn't depend on the format", () => {
    const stale: Draft = { ...NEW_DRAFT, decimalComma: true, dayFirst: true };
    expect(reading(stale, file())).toMatchObject({ asked: ["zone"], decimalComma: null, dayFirst: null });
    expect(mappingFrom(stale, file())).toMatchObject({ decimal_comma: null, day_first: null });
  });
});
