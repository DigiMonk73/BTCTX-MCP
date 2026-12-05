// #1145: a Status column matched and no status ticked reads every row, a
// pending or failed one as a purchase: the matcher has to ask.
import { describe, expect, it } from "vitest";
import { emptyDraft, stillToAnswer, type Draft } from "./exchangeMapping";

const FILE: FileColumnsResponse = {
  header_row: 1, columns: ["When", "Type", "Coins", "Dollars", "State"], samples: [],
  values: { State: ["Completed", "Pending", "Failed"] },
};
const MATCHED: Draft = {
  ...emptyDraft(), name: "Example Exchange", zone: "UTC",
  columns: { date: "When", kind: "Type", btc: "Coins", usd: "Dollars", status: "State" }, kinds: { Bought: "buy" },
};

describe("a Status column matched", () => {
  it("is still to answer while no status is ticked", () => {
    expect(stillToAnswer(MATCHED, FILE)).not.toEqual([]);
  });

  it("is answered once a status is ticked", () => {
    expect(stillToAnswer({ ...MATCHED, done: ["Completed"] }, FILE)).toEqual([]);
  });
});
