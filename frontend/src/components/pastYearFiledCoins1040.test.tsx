// @vitest-environment jsdom
// The past-year question's sentence about a Transfer dated before 2025
// (#1040): a write that adds, edits or deletes one reads, as it's confirmed, that
// the filed returns may have used other coins. The words are the
// server's, shown only when its 409 brings them.
import "../test/setup";
import { render, screen } from "@testing-library/react";
import { createRef } from "react";
import { describe, expect, it, vi } from "vitest";
import { pastYearWarning, type PastYearWarning } from "../utils/pastYears";
import PastYearDialog from "./PastYearDialog";

const LINE = "This can change which coins your filed returns used, so check those years against what you filed.";
const WARNING: PastYearWarning = {
  detail: "This changes the figures of tax year 2024, which you may already have filed. Confirm to save it: a copy " +
    "of your ledger is made first.",
  years: [2024], changes: [], pending: [], recalc_error: null, exact: true, why_not_exact: null, timezone: "UTC",
  filed_coins: LINE, confirm: "f".repeat(64),
};

const show = (warning: PastYearWarning, kind: "add" | "edit" | "delete" = "add") => render(
  <PastYearDialog kind={kind} warning={warning} busy={false} changed={null} opener={createRef<HTMLElement>()}
    onConfirm={vi.fn()} onCancel={vi.fn()} />);

describe("the past-year question and a Transfer dated before 2025", () => {
  it("shows the server's sentence right after the question", () => {
    show(WARNING);
    const said = screen.getByText(LINE);
    expect(said.previousElementSibling?.textContent).toBe(WARNING.detail);
  });

  it.each(["edit", "delete"] as const)("shows it for %s too", (kind) => {
    show(WARNING, kind);
    expect(screen.getByText(LINE)).toBeTruthy();
  });

  it("shows none otherwise", () => {
    show({ ...WARNING, filed_coins: null });
    expect(screen.queryByText(LINE)).toBeNull();
  });

  /** What a screen reader reads as the dialog opens: the texts its description points to. */
  const described = () => (screen.getByRole("dialog").getAttribute("aria-describedby") ?? "").split(" ")
    .map((id) => document.getElementById(id)?.textContent);

  it("a screen reader hears the sentence with the question as the dialog opens", () => {
    show(WARNING);
    expect(described()).toEqual([WARNING.detail, LINE]);
  });

  it("and only the question when there is none", () => {
    show({ ...WARNING, filed_coins: null });
    expect(described()).toEqual([WARNING.detail]);
  });

  it("reads the sentence from the 409", () => {
    const err = Object.assign(new Error("409"), {
      isAxiosError: true, response: { status: 409, data: { ...WARNING } } });
    expect(pastYearWarning(err)?.filed_coins).toBe(LINE);
    const without = Object.assign(new Error("409"), {
      isAxiosError: true, response: { status: 409, data: { ...WARNING, filed_coins: undefined } } });
    expect(pastYearWarning(without)?.filed_coins).toBeNull();
  });
});
