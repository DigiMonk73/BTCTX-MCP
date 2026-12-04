// @vitest-environment jsdom
// /transactions/new is no page (#1133): it showed the transaction form bare,
// with no Save button, to anyone who typed the address. It goes to the
// dashboard like any other unknown address; the form is on Transactions.
import "./test/setup";
import { render, screen } from "@testing-library/react";
import { MemoryRouter } from "react-router-dom";
import { describe, expect, it, vi } from "vitest";
import App from "./App";

vi.mock("./components/PrivateRoute", () => ({ default: ({ children }: { children: React.JSX.Element }) => children }));
vi.mock("./components/AppLayout", () => ({ default: ({ children }: { children: React.ReactNode }) => children }));
vi.mock("./components/PrereleaseBanner", () => ({ default: () => null }));
vi.mock("./components/TransactionForm", () => ({ default: () => <p>The transaction form</p> }));
vi.mock("./pages/Dashboard", () => ({ default: () => <p>The dashboard</p> }));
vi.mock("./pages/Transactions", () => ({ default: () => <p>The transactions page</p> }));

const open = (address: string) => render(<MemoryRouter initialEntries={[address]}><App /></MemoryRouter>);

describe("the address /transactions/new", () => {
  it("opens the dashboard, never a bare form", () => {
    open("/transactions/new");
    expect(screen.getByText("The dashboard")).toBeTruthy();
    expect(screen.queryByText("The transaction form")).toBeNull();
  });

  it("leaves Transactions where it is", () => {
    open("/transactions");
    expect(screen.getByText("The transactions page")).toBeTruthy();
  });
});
