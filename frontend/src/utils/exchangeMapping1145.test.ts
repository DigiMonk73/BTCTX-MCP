// #1145: a Status column matched and no status ticked read every row, a
// pending or failed purchase as a buy. Nothing ticked is no answer: the
// matcher asks, of a mapping saved before the question too; a file whose
// rows all count has no Status column matched.
import { describe, expect, it } from "vitest";
import {
  STATUS_HINT, STATUS_QUESTION, draftFrom, emptyDraft, mappingFrom, stillToAnswer, type Draft,
} from "./exchangeMapping";

const FILE: FileColumnsResponse = {
  header_row: 1, columns: ["When", "Type", "Coins", "Dollars", "State"], samples: [],
  values: { State: ["Completed", "Pending", "Failed"] },
};
const NO_STATUS_COLUMN: Draft = {
  ...emptyDraft(), name: "Example Exchange", zone: "UTC",
  columns: { date: "When", kind: "Type", btc: "Coins", usd: "Dollars" }, kinds: { Bought: "buy" },
};
const MATCHED: Draft = { ...NO_STATUS_COLUMN, columns: { ...NO_STATUS_COLUMN.columns, status: "State" } };

describe("a Status column matched", () => {
  it("says its question and its hint in these words", () => {
    expect(STATUS_QUESTION).toBe("A completed row's status");
    expect(STATUS_HINT).toBe("Tick each status that means a row completed: the rows of any other status are left out. "
      + "If every row counts, match no Status column.");
  });

  it("is still to answer while no status is ticked", () => {
    expect(stillToAnswer(MATCHED, FILE)).toEqual([STATUS_QUESTION]);
  });

  it("is named before the questions about how the file writes things", () => {
    expect(stillToAnswer({ ...MATCHED, zone: "" }, FILE)).toEqual([STATUS_QUESTION, "Time zone"]);
  });

  it("is answered once a status is ticked, and unanswered again when the tick is taken back", () => {
    const ticked = { ...MATCHED, done: ["Completed"] };
    expect(stillToAnswer(ticked, FILE)).toEqual([]);
    expect(mappingFrom(ticked, FILE).done).toEqual(["Completed"]);
    expect(stillToAnswer({ ...ticked, done: [] }, FILE)).toEqual([STATUS_QUESTION]);
  });

  it("isn't asked with no Status column matched: every row counts", () => {
    expect(stillToAnswer(NO_STATUS_COLUMN, FILE)).toEqual([]);
    expect(stillToAnswer({ ...MATCHED, columns: { ...MATCHED.columns, status: "" } }, FILE)).toEqual([]);
  });
});

describe("a saved mapping's Status column", () => {
  const saved = (done: string[]) => draftFrom({ ...mappingFrom({ ...MATCHED, done: ["x"] }, FILE), done });

  it("asks when it was saved with no status ticked: the question was never put to it", () => {
    expect(saved([]).saved).toBe(true);
    expect(stillToAnswer(saved([]), FILE)).toEqual([STATUS_QUESTION]);
  });

  it("keeps the statuses it was saved with, and asks nothing", () => {
    expect(saved(["Completed"]).done).toEqual(["Completed"]);
    expect(stillToAnswer(saved(["Completed"]), FILE)).toEqual([]);
  });
});
