// @vitest-environment jsdom
// A file whose header names a column twice (#1054): the matching screen says
// so before anything is matched, in the sentence the import refuses the file
// with once that column is matched (#1033), and offers the name once.
import "../../test/setup";
import React from "react";
import { render, screen, within } from "@testing-library/react";
import { describe, expect, it } from "vitest";
import { emptyDraft } from "../../utils/exchangeMapping";
import ColumnMatcher from "./ColumnMatcher";

const TWICE = "The header has the column Type more than once (columns B and D): BitcoinTX can't tell which one to "
  + "read. Remove or rename the others.";
const FILE: FileColumnsResponse = {
  header_row: 1,
  columns: ["When", "Type", "Coins", "Type"],
  samples: [["2025-04-01 09:00", "Bought", "0.01", "trade"]],
  values: { When: ["2025-04-01 09:00"], Type: ["Bought"], Coins: ["0.01"] },
  looks_like: null,
  twice: [TWICE],
};

const matcher = (file: FileColumnsResponse) => (
  <ColumnMatcher file={file} draft={emptyDraft()} disabled={false} saving={false} onChange={() => {}} onSave={() => {}} />
);

describe("ColumnMatcher, a column named twice", () => {
  it("says which column, where, and that a column nothing is matched to can stay", () => {
    render(matcher(FILE));
    const said = screen.getAllByRole("status").map((note) => note.textContent);
    expect(said).toContain(`${TWICE} A column you don't match below can stay as it is.`);
  });

  it("offers the name once, and still shows each column's own rows", () => {
    render(matcher(FILE));
    const offered = within(screen.getByLabelText("Date")).getAllByRole("option").map((o) => o.textContent);
    expect(offered).toEqual(["Choose a column", "When", "Type", "Coins"]);
    const cells = within(screen.getByRole("table", { name: "The file's first rows" })).getAllByRole("cell");
    expect(cells.map((c) => c.textContent)).toEqual(["2025-04-01 09:00", "Bought", "0.01", "trade"]);
  });

  it("offers once a name the header writes in two cases, as it first writes it", () => {
    render(matcher({ ...FILE, columns: ["When", "Type", "Coins", "TYPE"] }));
    const offered = within(screen.getByLabelText("Kind of row")).getAllByRole("option").map((o) => o.textContent);
    expect(offered.slice(1)).toEqual(["When", "Type", "Coins"]);
  });

  it("says nothing for a file that names each column once, or an answer without the list", () => {
    render(matcher({ ...FILE, columns: ["When", "Type", "Coins"], twice: undefined }));
    expect(screen.getAllByRole("status").map((note) => note.textContent)).toEqual([
      "Still to answer: Date, Kind of row, Bitcoin amount, Time zone.",
    ]);
  });
});
