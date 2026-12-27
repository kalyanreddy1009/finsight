import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it, vi } from "vitest";
import { ApiError } from "../../api/client";
import { commitStatement, type ReviewStatement } from "../../api/statements";
import { CommitPanel, commitBlocker } from "./CommitPanel";

vi.mock("../../api/statements", () => ({ commitStatement: vi.fn() }));

const STATEMENT: ReviewStatement = {
  id: "stmt-1",
  account_id: "acc-1",
  statement_kind: "CSV",
  original_filename: "may.csv",
  statement_start_date: "2026-05-01",
  statement_end_date: "2026-05-31",
  opening_balance_minor: 0,
  closing_balance_minor: 0,
  reconciliation_diff_minor: 0,
  processing_status: "REVIEW_REQUIRED",
  uploaded_at: "2026-06-01T00:00:00Z",
  approved_at: null,
  account_name: "Savings",
  read_from_scan: false,
  balance_source: "STATEMENT",
  balance_note: null,
};

function renderPanel() {
  render(<CommitPanel statement={STATEMENT} rows={[]} scanUnconfirmed={false} onCommitted={vi.fn()} />);
}

describe("CommitPanel button while the commit is in flight", () => {
  it("keeps focus on the button and leaves it enabled (aria-disabled, not disabled)", async () => {
    vi.mocked(commitStatement).mockReset();
    vi.mocked(commitStatement).mockReturnValue(new Promise(() => {}));
    const user = userEvent.setup();
    renderPanel();

    await user.click(screen.getByRole("button", { name: "Commit statement" }));

    const busy = screen.getByRole("button", { name: "Committing…" });
    expect(busy.hasAttribute("disabled")).toBe(false);
    expect(busy.getAttribute("aria-disabled")).toBe("true");
    expect(document.activeElement).toBe(busy);
  });

  it("does not send a second commit when clicked again while in flight", async () => {
    vi.mocked(commitStatement).mockReset();
    vi.mocked(commitStatement).mockReturnValue(new Promise(() => {}));
    const user = userEvent.setup();
    renderPanel();

    await user.click(screen.getByRole("button", { name: "Commit statement" }));
    await user.click(screen.getByRole("button", { name: "Committing…" }));

    expect(commitStatement).toHaveBeenCalledTimes(1);
  });

  it("does not send a second commit after a successful commit, even though the panel stays mounted", async () => {
    vi.mocked(commitStatement).mockReset();
    vi.mocked(commitStatement).mockResolvedValue({
      statement_id: "stmt-1",
      committed_count: 2,
      skipped_count: 0,
      already_committed: false,
      snapshot_written: true,
    });
    const onCommitted = vi.fn();
    const user = userEvent.setup();
    render(<CommitPanel statement={STATEMENT} rows={[]} scanUnconfirmed={false} onCommitted={onCommitted} />);

    await user.click(screen.getByRole("button", { name: "Commit statement" }));
    await vi.waitFor(() => expect(onCommitted).toHaveBeenCalledTimes(1));
    // After success the button is either gone or still busy; a click on whichever is present must not commit again.
    const after = screen.queryByRole("button", { name: /Commit statement|Committing…/ });
    if (after !== null) {
      await user.click(after);
    }

    expect(commitStatement).toHaveBeenCalledTimes(1);
  });

  it("stays disabled, with the reason, when the statement is not reconciled", () => {
    vi.mocked(commitStatement).mockReset();
    render(
      <CommitPanel statement={{ ...STATEMENT, reconciliation_diff_minor: null }} rows={[]} scanUnconfirmed={false} onCommitted={vi.fn()} />,
    );

    const button = screen.getByRole("button", { name: "Commit statement" });
    expect(button.hasAttribute("disabled")).toBe(true);
  });
});

describe("commitBlocker", () => {
  it("names pending rows before a missing scan check", () => {
    expect(commitBlocker(2, 0, true)).toBe("2 rows still need a decision. Approve or reject every pending row to commit.");
  });

  it("names a reconciliation problem before a missing scan check", () => {
    expect(commitBlocker(0, null, true)).toBe("This statement has not been reconciled yet, so it cannot be committed.");
  });

  it("asks for the scan check when everything else is in order", () => {
    expect(commitBlocker(0, 0, true)).toBe("Confirm above that the scan matches the original.");
  });

  it("allows the commit when the scan is confirmed", () => {
    expect(commitBlocker(0, 0, false)).toBeNull();
  });
});

describe("CommitPanel scan confirmation", () => {
  it("disables the commit button and shows the reason while the scan is unconfirmed", () => {
    vi.mocked(commitStatement).mockReset();
    render(<CommitPanel statement={STATEMENT} rows={[]} scanUnconfirmed onCommitted={vi.fn()} />);

    expect(screen.getByText("Confirm above that the scan matches the original.")).toBeTruthy();
    expect((screen.getByRole("button", { name: "Commit statement" }) as HTMLButtonElement).disabled).toBe(true);
  });
});


describe("CommitPanel account number mismatch", () => {
  it("tells the person to discard the statement and upload it to the right account", async () => {
    vi.mocked(commitStatement).mockReset();
    vi.mocked(commitStatement).mockRejectedValue(new ApiError(409, "ACCOUNT_NUMBER_MISMATCH", "mismatch"));
    const user = userEvent.setup();
    renderPanel();

    await user.click(screen.getByRole("button", { name: "Commit statement" }));

    expect(
      await screen.findByText(
        "This statement belongs to a different account number. Discard it, then upload it to the right account.",
      ),
    ).toBeTruthy();
  });
});

describe("CommitPanel balance source", () => {
  const UNVERIFIED: ReviewStatement = {
    ...STATEMENT,
    balance_source: "UNVERIFIED",
    balance_note: "This file does not state its closing balance, so FinSight could not check that every row is present.",
  };

  async function commitWithoutSnapshot(statement: ReviewStatement) {
    vi.mocked(commitStatement).mockReset();
    vi.mocked(commitStatement).mockResolvedValue({
      statement_id: "stmt-1",
      committed_count: 2,
      skipped_count: 0,
      already_committed: false,
      snapshot_written: false,
    });
    const user = userEvent.setup();
    render(<CommitPanel statement={statement} rows={[]} scanUnconfirmed={false} onCommitted={vi.fn()} />);
    await user.click(screen.getByRole("button", { name: "Commit statement" }));
    await screen.findByRole("status");
  }

  it("says the closing balance was not checked for an unverified statement", async () => {
    await commitWithoutSnapshot(UNVERIFIED);

    expect(
      screen.getByText("The closing balance was not checked, because the file does not state one."),
    ).not.toBeNull();
    expect(screen.queryByText(/does not match this statement's closing balance/)).toBeNull();
  });

  it("keeps the mismatch warning for a statement with a stated balance", async () => {
    await commitWithoutSnapshot(STATEMENT);

    expect(screen.getByText("The ledger balance does not match this statement's closing balance.")).not.toBeNull();
  });

  it("allows an unverified statement to be committed", () => {
    render(<CommitPanel statement={UNVERIFIED} rows={[]} scanUnconfirmed={false} onCommitted={vi.fn()} />);

    expect((screen.getByRole("button", { name: "Commit statement" }) as HTMLButtonElement).disabled).toBe(false);
  });
});
