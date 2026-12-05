// @vitest-environment jsdom
// B5b (#567): which exchange's file it is: a ready-made mapping, one of the
// owner's own, or another exchange's, whose columns the owner matches.
import "../../test/setup";
import { fireEvent, render, screen } from "@testing-library/react";
import { describe, expect, it, vi } from "vitest";
import { MATCH_COLUMNS } from "../../utils/exchangeMapping";
import ExchangeFilePicker from "./ExchangeFilePicker";

const MAPPINGS: ExchangeMapping[] = [
  { id: "river", name: "River", ready_made: true, help: "river.com → profile icon → Documents → Statements → Custom → Bitcoin activity." },
  { id: "kraken", name: "Kraken", ready_made: true, help: "kraken.com → Documents → Export → Ledgers." },
  { id: "own-1", name: "Example Exchange", ready_made: false, help: "" },
];

describe("ExchangeFilePicker", () => {
  it("lists the exchanges, then the owner's mappings, then another exchange's file", () => {
    render(<ExchangeFilePicker mappings={MAPPINGS} value="river" disabled={false} onChange={() => {}} />);
    const options = Array.from((screen.getByLabelText("Exchange file") as HTMLSelectElement).options).map((o) => o.text);
    expect(options).toEqual(["River", "Kraken", "Example Exchange", "Other exchange CSV (match its columns)"]);
  });

  it("says where to download the chosen exchange's file", () => {
    const view = render(<ExchangeFilePicker mappings={MAPPINGS} value="kraken" disabled={false} onChange={() => {}} />);
    expect(screen.getByText("kraken.com → Documents → Export → Ledgers.")).toBeTruthy();
    view.rerender(<ExchangeFilePicker mappings={MAPPINGS} value={MATCH_COLUMNS} disabled={false} onChange={() => {}} />);
    expect(screen.getByText("Choose the file, then say which column holds what. The file needs one row per "
      + "transaction. Nothing is saved until you've checked the preview, and you can save the matching for next time.")).toBeTruthy();
  });

  it("warns of no mapping: the list holds only ones a real export was checked against (#1131)", () => {
    render(<ExchangeFilePicker mappings={MAPPINGS} value="kraken" disabled={false} onChange={() => {}} />);
    expect(screen.queryByText(/not yet checked against a real one/)).toBeNull();
    expect(screen.getByLabelText("Exchange file").getAttribute("aria-describedby")).toBe("exchange-file-hint");
  });

  it("keeps a ready-made mapping and one of the owner's with its name apart, each chosen by its own id", () => {
    const chosen = vi.fn();
    const both: ExchangeMapping[] = [...MAPPINGS, { id: "own-2", name: "Kraken", ready_made: false, help: "" }];
    render(<ExchangeFilePicker mappings={both} value="river" disabled={false} onChange={chosen} />);
    const select = screen.getByLabelText("Exchange file") as HTMLSelectElement;
    const named = Array.from(select.options).filter((o) => o.text === "Kraken");
    expect(named.map((o) => [o.value, o.parentElement?.getAttribute("label") ?? null])).toEqual([
      ["kraken", null], ["own-2", "Your mappings"]]);
    fireEvent.change(select, { target: { value: "own-2" } });
    expect(chosen).toHaveBeenCalledWith("own-2");
  });

  it("tells which one was chosen", () => {
    const chosen = vi.fn();
    render(<ExchangeFilePicker mappings={MAPPINGS} value="river" disabled={false} onChange={chosen} />);
    fireEvent.change(screen.getByLabelText("Exchange file"), { target: { value: "own-1" } });
    expect(chosen).toHaveBeenCalledWith("own-1");
  });

  it("offers River until the list is read", () => {
    render(<ExchangeFilePicker mappings={undefined} value="river" disabled={false} onChange={() => {}} />);
    const options = Array.from((screen.getByLabelText("Exchange file") as HTMLSelectElement).options).map((o) => o.text);
    expect(options).toEqual(["River"]);
  });
});
