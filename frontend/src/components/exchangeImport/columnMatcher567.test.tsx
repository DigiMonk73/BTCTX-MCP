// @vitest-environment jsdom
// B5b (#567): the column matcher for another exchange's file. It shows each
// column the importer reads, the file's words for a kind of row with what
// each means, and how the file writes its times, dollars and numbers; it
// says what's still to answer, and saves the mapping once it has a name.
import "../../test/setup";
import React, { useState } from "react";
import { fireEvent, render, screen } from "@testing-library/react";
import { describe, expect, it, vi } from "vitest";
import { STATUS_HINT, STATUS_QUESTION, emptyDraft, guessColumns, type Draft } from "../../utils/exchangeMapping";
import ColumnMatcher from "./ColumnMatcher";

const FILE: FileColumnsResponse = {
  header_row: 3,
  columns: ["When", "Type", "Coins", "Dollars", "State"],
  samples: [["2025-04-01 09:00", "Bought", "0.01", "1,010.00", "done"]],
  values: { When: ["2025-04-01 09:00"], Type: ["Bought", "Withdrew", "Card"], Coins: ["0.01"], Dollars: ["1,010.00"],
    State: ["done", "waiting"] },
  looks_like: null,
};

const Matcher: React.FC<{ start?: Draft; onSave?: (draft: Draft) => void; seen?: (draft: Draft) => void }> = (
  { start, onSave = () => {}, seen = () => {} },
) => {
  const [draft, setDraft] = useState<Draft>(start ?? { ...emptyDraft(), columns: guessColumns(FILE.columns) });
  return (
    <ColumnMatcher file={FILE} draft={draft} disabled={false} saving={false}
      onChange={(next) => { setDraft(next); seen(next); }} onSave={() => onSave(draft)} />
  );
};

describe("ColumnMatcher", () => {
  it("says what's still to answer, and saves only once nothing is", () => {
    const save = vi.fn();
    render(<Matcher onSave={save} />);
    expect(screen.getByRole("status").textContent).toBe("Still to answer: Date, Bitcoin amount, A completed row's status, Time zone.");
    fireEvent.change(screen.getByLabelText("Date"), { target: { value: "When" } });
    fireEvent.change(screen.getByLabelText("Bitcoin amount"), { target: { value: "Coins" } });
    expect(screen.getByRole("status").textContent).toBe("Still to answer: What each kind of row is, A completed row's status, Time zone.");
    fireEvent.change(screen.getByLabelText("“Bought” is"), { target: { value: "buy" } });
    // The file's State column is matched by its name, so its completed status is asked (#1145)
    expect(screen.getByRole("status").textContent).toBe("Still to answer: A completed row's status, Time zone.");
    fireEvent.click(screen.getByLabelText("done"));
    expect(screen.getByRole("status").textContent).toBe("Still to answer: Time zone.");
    fireEvent.change(screen.getByLabelText("What time zone are the file's times in?"), { target: { value: "UTC" } });
    expect(screen.queryByRole("status")).toBeNull();
    const button = screen.getByRole("button", { name: "Save this mapping" }) as HTMLButtonElement;
    expect(button.disabled).toBe(true);
    fireEvent.change(screen.getByLabelText("Mapping's name"), { target: { value: "Example Exchange" } });
    expect(button.disabled).toBe(false);
    fireEvent.click(button);
    expect(save).toHaveBeenCalledTimes(1);
  });

  it("keeps Save off while a Status column is matched and no status is ticked (#1145)", () => {
    const answered: Draft = {
      ...emptyDraft(), name: "Example Exchange", zone: "UTC", kinds: { Bought: "buy" },
      columns: { date: "When", kind: "Type", btc: "Coins", status: "State" },
    };
    render(<Matcher start={answered} />);
    const button = screen.getByRole("button", { name: "Save this mapping" }) as HTMLButtonElement;
    expect(screen.getByRole("status").textContent).toBe("Still to answer: A completed row's status.");
    expect(button.disabled).toBe(true);
    fireEvent.click(screen.getByLabelText("done"));
    expect(screen.queryByRole("status")).toBeNull();
    expect(button.disabled).toBe(false);
    fireEvent.click(screen.getByLabelText("done"));
    expect(button.disabled).toBe(true);
    // Another column matched as the Status: the ticks were the last column's words, so it's asked again
    fireEvent.click(screen.getByLabelText("done"));
    fireEvent.change(screen.getByLabelText("Status (if any)"), { target: { value: "Dollars" } });
    expect(screen.getByRole("status").textContent).toBe("Still to answer: A completed row's status.");
    expect(button.disabled).toBe(true);
    // No Status column matched: every row counts, and nothing is asked
    fireEvent.change(screen.getByLabelText("Status (if any)"), { target: { value: "" } });
    expect(screen.queryByRole("status")).toBeNull();
    expect(button.disabled).toBe(false);
  });

  it("lists the words of the kind column, each with what it means", () => {
    const seen = vi.fn();
    render(<Matcher seen={seen} />);
    expect(screen.getAllByRole("combobox").length).toBeGreaterThan(3);
    for (const word of ["Bought", "Withdrew", "Card"]) expect(screen.getByLabelText(`“${word}” is`)).toBeTruthy();
    fireEvent.change(screen.getByLabelText("“Withdrew” is"), { target: { value: "send" } });
    expect(seen.mock.lastCall?.[0].kinds).toEqual({ Withdrew: "send" });
  });

  it("asks which of the status column's words mean a completed row", () => {
    const seen = vi.fn();
    render(<Matcher seen={seen} />);
    fireEvent.change(screen.getByLabelText("Status (if any)"), { target: { value: "State" } });
    const group = screen.getByRole("group", { name: STATUS_QUESTION });
    expect(group.textContent).toContain(STATUS_HINT);
    fireEvent.click(screen.getByLabelText("done"));
    expect(seen.mock.lastCall?.[0].done).toEqual(["done"]);
  });

  it("takes the file's zone as the owner says it", () => {
    const seen = vi.fn();
    render(<Matcher seen={seen} />);
    fireEvent.change(screen.getByLabelText("What time zone are the file's times in?"), { target: { value: "America/Chicago" } });
    expect(seen.mock.lastCall?.[0]).toMatchObject({ zone: "America/Chicago" });
  });

  it("shows the file's first rows under its header", () => {
    render(<Matcher />);
    expect(screen.getByRole("table", { name: "The file's first rows" }).textContent).toContain("1,010.00");
  });
});
