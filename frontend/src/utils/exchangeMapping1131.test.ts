// #1131: what the column matcher asks about how a file writes things. A
// fee counted twice, a time in the wrong zone or a number read the other
// way moves a figure, so no answer is assumed: each is the owner's, or what
// the file says itself (a column named for UTC, cells only one format reads).
import { describe, expect, it } from "vitest";
import {
  draftFrom, emptyDraft, mappingFrom, namedForUtc, reading, stillToAnswer, type Draft,
} from "./exchangeMapping";

const file = (more: Partial<FileColumnsResponse> = {}): FileColumnsResponse => ({
  header_row: 1, columns: ["When", "Type", "Coins", "Dollars", "Charge", "Miner"], samples: [], values: {}, ...more,
});
const MATCHED: Draft = {
  ...emptyDraft(), name: "Example Exchange", columns: { date: "When", kind: "Type", btc: "Coins", usd: "Dollars" },
  kinds: { Bought: "buy", Sold: "sell", Withdrew: "send" },
};
const withFee: Draft = { ...MATCHED, columns: { ...MATCHED.columns, fee: "Charge" } };

describe("the fee questions", () => {
  it("aren't asked while no fee column is matched: no fee is read, so no answer changes a figure", () => {
    expect(reading(MATCHED, file()).asked).toEqual(["zone"]);
    expect(mappingFrom({ ...MATCHED, zone: "UTC" }, file())).toMatchObject({ dollars_after_fee: [], send_fee_included: false });
  });

  it("are asked, one for each kind in use, once a fee column is matched, with no answer given for them", () => {
    const read = reading(withFee, file());
    expect(read.asked).toEqual(["buy", "sell", "send", "zone"]);
    expect([read.buyAfterFee, read.sellAfterFee, read.sendFeeIncluded]).toEqual([null, null, null]);
    expect(stillToAnswer(withFee, file())).toEqual(["A buy's fee", "A sell's fee", "A send's network fee", "Time zone"]);
  });

  it("leave out a kind no word is read as", () => {
    const buysOnly = { ...withFee, kinds: { Bought: "buy" as const, Card: "" as const } };
    expect(reading(buysOnly, file()).asked).toEqual(["buy", "zone"]);
  });

  it("ask only a send's with the network fee's own column: a buy's or a sell's fee is never read from it", () => {
    const draft = { ...MATCHED, columns: { ...MATCHED.columns, fee_btc: "Miner" } };
    expect(reading(draft, file()).asked).toEqual(["send", "zone"]);
  });

  it("are answered yes or no, and the mapping says each answer", () => {
    const answered = { ...withFee, zone: "UTC", buyAfterFee: true, sellAfterFee: false, sendFeeIncluded: true };
    expect(stillToAnswer(answered, file())).toEqual([]);
    expect(mappingFrom(answered, file())).toMatchObject({ dollars_after_fee: ["buy"], send_fee_included: true });
    const others = { ...answered, buyAfterFee: false, sellAfterFee: true, sendFeeIncluded: false };
    expect(mappingFrom(others, file())).toMatchObject({ dollars_after_fee: ["sell"], send_fee_included: false });
  });

  it("send no answer for a question no longer asked, whatever was answered before", () => {
    const answered = { ...MATCHED, zone: "UTC", buyAfterFee: true, sellAfterFee: true, sendFeeIncluded: true };
    expect(mappingFrom(answered, file())).toMatchObject({ dollars_after_fee: [], send_fee_included: false });
  });
});

describe("the file's time zone", () => {
  it("is always asked, and has no answer until the owner gives one", () => {
    expect(reading(MATCHED, file()).zone).toBe("");
    expect(stillToAnswer(MATCHED, file())).toEqual(["Time zone"]);
    expect(reading({ ...MATCHED, zone: "America/Chicago" }, file())).toMatchObject({
      zone: "America/Chicago", zoneFromColumn: false });
  });

  it.each(["Date (UTC)", "Time (UTC)", "Date & Time (UTC)", "timestamp_utc", "UTC date", "Created At UTC", "Date(UTC)",
    "Date [UTC]", " date and time utc "])(
    "is UTC when the date's column is named %s", (name) => {
      const draft = { ...MATCHED, columns: { ...MATCHED.columns, date: name } };
      expect(reading(draft, file())).toMatchObject({ zone: "UTC", zoneFromColumn: true });
      expect(stillToAnswer(draft, file())).toEqual([]);
      expect(mappingFrom(draft, file()).zone).toBe("UTC");
    });

  it("is UTC when the time's own column is named for it, beside a date column of plain words", () => {
    const draft = { ...MATCHED, columns: { ...MATCHED.columns, date: "Date", time: "Time (UTC)" } };
    expect(reading(draft, file())).toMatchObject({ zone: "UTC", zoneFromColumn: true });
    expect(namedForUtc(["Date (UTC)", "Time"])).toBe(true);
    expect(namedForUtc(["Date (UTC)", "Time (UTC)"])).toBe(true);
  });

  // The strictest rule that knows a genuine name: plain words for a date or a time, and UTC. Each of these was
  // taken for UTC, or could be, by a looser one (the review of #1131): a wrong zone moves every time by hours
  it.each([
    "Timestamp", "Date", "Outcome", "Date (local)", "Date (GMT)",
    "Date (UTC+2)", "Date (UTC -05:00)", "Date (UTC+0)", "Date UTC-5", "Date (EST/UTC-5)",
    "Date (UTC\u22125)", "Date (UTC\u201305:00)", "Time (UTC \u2014 5)", "Datum (UTC\uFF0B2)",
    "Date (UTC offset -5)", "Date (UTC, +02:00)", "Date (UTC) +2", "Date (UTC plus 2)",
    "Date (non-UTC)", "Local time (not UTC)", "Date (UTC/GMT+8)", "UTC8", "Date UTC2",
    "Date (UTC) (UTC)", "Date-UTC", "(UTC", "Settled (UTC)",
  ])("is still asked when the date's column is named %s", (name) => {
    const draft = { ...MATCHED, columns: { ...MATCHED.columns, date: name } };
    expect(reading(draft, file())).toMatchObject({ zone: "", zoneFromColumn: false });
    expect(stillToAnswer(draft, file())).toEqual(["Time zone"]);
  });

  it.each([
    [["Date (local)", "Time UTC"]], [["Date (UTC)", "Time (EST)"]], [["When", "Time (UTC)"]],
    [["Date (UTC)", "Time (UTC+1)"]], [["Date", "Time"]], [[undefined, null]],
  ])("is still asked when the date's and the time's columns are named %j: both must be plain", (names) => {
    expect(namedForUtc(names)).toBe(false);
  });

  it("is the owner's answer over the column's name, and the name's again once they take it back", () => {
    const named = { ...MATCHED, columns: { ...MATCHED.columns, date: "Date (UTC)" } };
    expect(reading({ ...named, zone: "America/Chicago" }, file())).toMatchObject({
      zone: "America/Chicago", zoneFromColumn: false });
    expect(reading({ ...named, zone: "" }, file())).toMatchObject({ zone: "UTC", zoneFromColumn: true });
  });

  it("is asked again when the column that said UTC is no longer the date's", () => {
    const named = { ...MATCHED, columns: { ...MATCHED.columns, date: "Date (UTC)" } };
    const moved = { ...named, columns: { ...named.columns, date: "When" } };
    expect(stillToAnswer(moved, file())).toEqual(["Time zone"]);
  });
});

describe("how numbers are written", () => {
  const utc = { ...MATCHED, zone: "UTC" };

  it("isn't asked when the cells of the columns matched can only be read one way", () => {
    const point = file({ numbers: { Coins: "point", Dollars: "point" } });
    expect(reading(utc, point)).toMatchObject({ asked: ["zone"], decimalComma: false });
    const comma = file({ numbers: { Coins: "comma" } });
    expect(reading(utc, comma)).toMatchObject({ asked: ["zone"], decimalComma: true });
    expect(mappingFrom(utc, comma).decimal_comma).toBe(true);
  });

  it("is asked when a matched column's cells leave it unclear, or two columns disagree", () => {
    const unsettled: FileColumnsResponse["numbers"][] = [
      { Dollars: "unclear" }, { Coins: "point", Dollars: "unclear" }, { Coins: "point", Dollars: "comma" }];
    for (const numbers of unsettled) {
      const read = reading(utc, file({ numbers }));
      expect([read.asked, read.decimalComma]).toEqual([["zone", "numbers"], null]);
      expect(stillToAnswer(utc, file({ numbers }))).toEqual(["How numbers are written"]);
    }
    expect(mappingFrom({ ...utc, decimalComma: true }, file({ numbers: { Dollars: "unclear" } })).decimal_comma).toBe(true);
    expect(stillToAnswer({ ...utc, decimalComma: false }, file({ numbers: { Dollars: "unclear" } }))).toEqual([]);
  });

  it("looks only at the columns matched as numbers", () => {
    const read = reading(utc, file({ numbers: { Coins: "point", Charge: "unclear", When: "comma" } }));
    expect(read).toMatchObject({ asked: ["zone"], decimalComma: false });
    const feeToo = { ...utc, columns: { ...utc.columns, fee_btc: "Charge" }, kinds: { Bought: "buy" as const } };
    expect(reading(feeToo, file({ numbers: { Coins: "point", Charge: "unclear" } })).asked).toEqual(["zone", "numbers"]);
  });

  it("isn't asked when no cell depends on it: stays unset (null) until a file does (#1142)", () => {
    expect(reading(utc, file())).toMatchObject({ asked: ["zone"], decimalComma: null });
  });

  it("is what the cells say over an earlier answer", () => {
    expect(reading({ ...utc, decimalComma: true }, file({ numbers: { Coins: "point" } })).decimalComma).toBe(false);
  });
});

describe("how dates are written", () => {
  const utc = { ...MATCHED, zone: "UTC" };

  it("isn't asked when the date column's cells settle it, or none depends on it", () => {
    expect(reading(utc, file({ date_orders: { When: "month" } }))).toMatchObject({ asked: ["zone"], dayFirst: false });
    expect(reading(utc, file({ date_orders: { When: "day" } }))).toMatchObject({ asked: ["zone"], dayFirst: true });
    expect(reading(utc, file())).toMatchObject({ asked: ["zone"], dayFirst: null });
    expect(mappingFrom(utc, file({ date_orders: { When: "day" } })).day_first).toBe(true);
  });

  it("is asked when the date column's cells leave it unclear (04/01/2025)", () => {
    const unclear = file({ date_orders: { When: "unclear" } });
    expect(reading(utc, unclear)).toMatchObject({ asked: ["zone", "dates"], dayFirst: null });
    expect(stillToAnswer(utc, unclear)).toEqual(["How dates are written"]);
    expect(mappingFrom({ ...utc, dayFirst: true }, unclear).day_first).toBe(true);
    expect(stillToAnswer({ ...utc, dayFirst: false }, unclear)).toEqual([]);
  });

  it("looks only at the date's column", () => {
    expect(reading(utc, file({ date_orders: { Dollars: "unclear" } })).asked).toEqual(["zone"]);
  });
});

describe("a saved mapping", () => {
  const saved: OwnMapping = {
    name: "Example Exchange", columns: { date: "When", kind: "Type", btc: "Coins", usd: "Dollars", fee: "Charge" },
    kinds: { Bought: "buy", Sold: "sell" }, zone: "America/Chicago", dollars_after_fee: ["buy"],
    send_fee_included: false, decimal_comma: true, day_first: true, btc_assets: ["BTC"], done: [],
  };

  it("keeps its answers: nothing is asked again", () => {
    expect(stillToAnswer(draftFrom(saved), file({ numbers: { Dollars: "unclear" }, date_orders: { When: "unclear" } }))).toEqual([]);
    expect(mappingFrom(draftFrom(saved), file())).toEqual(saved);
  });

  // The review of #1131: the file's cells took a saved mapping's place, and a figure moved that nobody declared
  it.each<[string, Partial<FileColumnsResponse>]>([
    ["settle them the other way", { numbers: { Coins: "point", Dollars: "point" }, date_orders: { When: "month" } }],
    ["leave them unclear", { numbers: { Dollars: "unclear" }, date_orders: { When: "unclear" } }],
    ["agree", { numbers: { Dollars: "comma" }, date_orders: { When: "day" } }],
    ["don't depend on them", {}],
  ])("reads its numbers and dates as it was saved, when a file's cells %s", (_, said) => {
    expect(mappingFrom(draftFrom(saved), file(said))).toEqual(saved);
    const other = { ...saved, decimal_comma: false, day_first: false };
    const opposite = { numbers: { Dollars: "comma" as const }, date_orders: { When: "day" as const } };
    expect(mappingFrom(draftFrom(other), file(opposite))).toEqual(other);
  });

  it("shows both answers, to see and to change: the owner's change is what's read, and taken back it's asked", () => {
    const settled = file({ numbers: { Dollars: "point" }, date_orders: { When: "month" } });
    expect(reading(draftFrom(saved), settled).asked).toEqual(["buy", "sell", "zone", "numbers", "dates"]);
    expect(mappingFrom({ ...draftFrom(saved), decimalComma: false }, settled)).toMatchObject({ decimal_comma: false, day_first: true });
    expect(stillToAnswer({ ...draftFrom(saved), dayFirst: null }, settled)).toEqual(["How dates are written"]);
  });

  it("is asked a fee question that never applied to it, once an edit makes it apply", () => {
    const draft = draftFrom(saved);
    expect([draft.buyAfterFee, draft.sellAfterFee, draft.sendFeeIncluded]).toEqual([true, false, null]);
    const sends = { ...draft, kinds: { ...draft.kinds, Withdrew: "send" as const } };
    expect(stillToAnswer(sends, file())).toEqual(["A send's network fee"]);
  });

  it("saved without a fee column has no fee answer, and is asked each when one is matched", () => {
    const columns = { date: "When", kind: "Type", btc: "Coins", usd: "Dollars" };
    const draft = draftFrom({ ...saved, columns, dollars_after_fee: [] });
    expect(stillToAnswer(draft, file())).toEqual([]);
    const feeMatched = { ...draft, columns: { ...draft.columns, fee: "Charge" } };
    expect(stillToAnswer(feeMatched, file())).toEqual(["A buy's fee", "A sell's fee"]);
  });
});
