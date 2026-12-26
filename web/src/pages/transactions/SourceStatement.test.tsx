import { act, render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { MemoryRouter, Route, Routes, useLocation } from "react-router-dom";
import { beforeEach, describe, expect, it, vi } from "vitest";
import { getTransactionStatement, type SourceStatementRef } from "../../api/transactions";
import { SourceStatement } from "./SourceStatement";

vi.mock("../../api/transactions", () => ({ getTransactionStatement: vi.fn() }));

const load = vi.mocked(getTransactionStatement);

function makeRef(overrides: Partial<SourceStatementRef> = {}): SourceStatementRef {
  return {
    id: "st 1",
    original_filename: "may.pdf",
    statement_start_date: "2026-05-01",
    statement_end_date: "2026-05-31",
    ...overrides,
  };
}

function Where() {
  const location = useLocation();
  return <p data-testid="where">{location.pathname + location.search}</p>;
}

function tree(transactionId: string, onSelect = vi.fn(), busy = false) {
  return (
    <MemoryRouter initialEntries={["/transactions"]}>
      <Routes>
        <Route
          path="/transactions"
          element={
            <dl>
              <SourceStatement transactionId={transactionId} onSelect={onSelect} busy={busy} />
            </dl>
          }
        />
        <Route path="/accounts" element={null} />
      </Routes>
      <Where />
    </MemoryRouter>
  );
}

describe("SourceStatement", () => {
  beforeEach(() => {
    load.mockReset();
  });

  it("links to the statement's review and reports the selection", async () => {
    const user = userEvent.setup();
    const onSelect = vi.fn();
    load.mockResolvedValue(makeRef());
    render(tree("tx-1", onSelect));

    const link = await screen.findByRole("link", { name: "From may.pdf" });
    expect(screen.getByText("Statement")).toBeTruthy();
    await user.click(link);

    expect(onSelect).toHaveBeenCalledTimes(1);
    expect(screen.getByTestId("where").textContent).toBe("/accounts?statement=st%201");
    expect(load).toHaveBeenCalledWith("tx-1");
  });

  it("stays put while a change is being saved", async () => {
    const user = userEvent.setup();
    const onSelect = vi.fn();
    load.mockResolvedValue(makeRef());
    render(tree("tx-1", onSelect, true));

    const link = await screen.findByRole("link", { name: "From may.pdf" });
    await user.click(link);

    expect(link.getAttribute("aria-disabled")).toBe("true");
    expect(onSelect).not.toHaveBeenCalled();
    expect(screen.getByTestId("where").textContent).toBe("/transactions");
  });

  it.each([
    ["while loading", () => new Promise<SourceStatementRef | null>(() => {})],
    ["without a statement", () => Promise.resolve(null)],
    ["after a failure", () => Promise.reject(new Error("offline"))],
  ])("shows nothing %s", async (_, answer) => {
    load.mockImplementation(answer);
    render(tree("tx-1"));
    await act(async () => {});

    expect(screen.queryByText("Statement")).toBeNull();
    expect(screen.queryByRole("link")).toBeNull();
  });

  it("ignores a late answer for a transaction opened earlier", async () => {
    let finishFirst: (value: SourceStatementRef) => void = () => {};
    load.mockReturnValueOnce(
      new Promise((resolve) => {
        finishFirst = resolve;
      }),
    );
    load.mockResolvedValueOnce(makeRef({ id: "st-2", original_filename: "june.pdf" }));
    const view = render(tree("tx-1"));
    view.rerender(tree("tx-2"));
    await screen.findByRole("link", { name: "From june.pdf" });

    await act(async () => finishFirst(makeRef()));

    expect(screen.getByRole("link").textContent).toBe("From june.pdf");
  });

  it("drops the previous link while the next transaction loads", async () => {
    load.mockResolvedValueOnce(makeRef());
    load.mockReturnValueOnce(new Promise(() => {}));
    const view = render(tree("tx-1"));
    await screen.findByRole("link");

    view.rerender(tree("tx-2"));

    expect(screen.queryByRole("link")).toBeNull();
  });
});
