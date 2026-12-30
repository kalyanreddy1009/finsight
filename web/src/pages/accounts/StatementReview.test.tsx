import { cleanup, render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { Link, MemoryRouter, Route, Routes } from "react-router-dom";
import { beforeAll, beforeEach, describe, expect, it, vi } from "vitest";
import { ApiError } from "../../api/client";
import {
  commitStatement,
  discardStatement,
  getStatementReview,
  patchStatementRow,
  type ReviewStatement,
  type StatementImportError,
  type StatementReview,
  type StatementRow,
} from "../../api/statements";
import { listCategories } from "../../api/categories";
import type { Category } from "../../api/types";
import { clearLoaderCache } from "../../hooks/loaderCache";
import { AccountsPage } from "./AccountsPage";

vi.mock("../../api/accounts", () => ({ listAccounts: vi.fn(), createAccount: vi.fn() }));
vi.mock("../../api/categories", () => ({ listCategories: vi.fn() }));
vi.mock("../../api/splits", () => ({ listSplits: vi.fn(), settleSplit: vi.fn() }));
vi.mock("../../api/statements", () => ({
  listStatements: vi.fn(),
  uploadStatement: vi.fn(),
  getStatementReview: vi.fn(),
  patchStatementRow: vi.fn(),
  commitStatement: vi.fn(),
  discardStatement: vi.fn(),
}));

function statementFixture(overrides: Partial<ReviewStatement> = {}): ReviewStatement {
  return {
    id: "st-1",
    account_id: "a1",
    account_name: "HDFC Savings",
    statement_kind: "CSV",
    original_filename: "may.csv",
    statement_start_date: "2026-05-01",
    statement_end_date: "2026-05-31",
    opening_balance_minor: 100000,
    closing_balance_minor: 150000,
    reconciliation_diff_minor: 0,
    processing_status: "REVIEW_REQUIRED",
    uploaded_at: "2026-06-01T00:00:00Z",
    approved_at: null,
    read_from_scan: false,
    balance_source: "STATEMENT",
    balance_note: null,
    ...overrides,
  };
}

function rowFixture(overrides: Partial<StatementRow> & Pick<StatementRow, "id">): StatementRow {
  return {
    statement_id: "st-1",
    row_index: 1,
    page_number: 1,
    tx_date: "2026-05-03",
    raw_description: "UPI/SWIGGY",
    clean_description: "Swiggy",
    direction: "DEBIT",
    amount_minor: 50000,
    stated_balance_minor: null,
    suggested_category_id: null,
    row_status: "PENDING_REVIEW",
    duplicate_of_transaction_id: null,
    ...overrides,
  };
}

const foodCategory: Category = {
  id: "cat-food",
  name: "Food & Dining",
  parent_category_id: null,
  category_type: "EXPENSE",
  default_tax_section: "NONE",
  is_discretionary: true,
  is_sensitive_private: false,
  is_system_category: true,
  created_at: "2026-01-01T00:00:00Z",
};

function importErrorFixture(): StatementImportError {
  return {
    id: "e1",
    page_number: 1,
    row_index: 4,
    raw_row_text: null,
    error_code: "BALANCE_MISMATCH",
    error_message: "Balance mismatch",
    expected_running_balance_minor: 100000,
    actual_running_balance_minor: 101500,
  };
}

function reviewFixture(statement: ReviewStatement, rows: StatementRow[], importErrors: StatementImportError[] = []): StatementReview {
  return { statement, rows, import_errors: importErrors };
}

it("starts focus at the title when opened from a link, but not on a reload", async () => {
  vi.mocked(getStatementReview).mockResolvedValue(reviewFixture(statementFixture(), [rowFixture({ id: "r1" })]));
  const user = userEvent.setup();
  render(
    <MemoryRouter initialEntries={["/transactions"]}>
      <Routes>
        <Route path="/transactions" element={<Link to="/accounts?statement=st-1">From may.pdf</Link>} />
        <Route path="/accounts" element={<AccountsPage />} />
      </Routes>
    </MemoryRouter>,
  );
  await user.click(screen.getByRole("link", { name: "From may.pdf" }));
  expect(document.activeElement).toBe(screen.getByRole("heading", { level: 1, name: "Statement review" }));
  cleanup();

  render(
    <MemoryRouter initialEntries={["/accounts?statement=st-1"]}>
      <AccountsPage />
    </MemoryRouter>,
  );
  expect(document.activeElement).toBe(document.body);
});

function renderReview() {
  return render(
    <MemoryRouter initialEntries={["/accounts?statement=st-1"]}>
      <AccountsPage />
    </MemoryRouter>,
  );
}

beforeEach(() => {
  clearLoaderCache();
  vi.resetAllMocks();
  vi.mocked(listCategories).mockResolvedValue([foodCategory]);
  vi.mocked(patchStatementRow).mockImplementation(async (rowId, patch) => ({ ...rowFixture({ id: rowId }), ...patch }));
});

describe("statement review account", () => {
  it("names the account the statement belongs to first in the summary", async () => {
    vi.mocked(getStatementReview).mockResolvedValue(reviewFixture(statementFixture(), [rowFixture({ id: "r1" })]));
    renderReview();

    const summary = (await screen.findByRole("heading", { name: "Summary" })).closest("section") as HTMLElement;
    const first = summary.querySelector(".summary-item") as HTMLElement;
    expect(within(first).getByText("Account")).toBeTruthy();
    expect(within(first).getByText("HDFC Savings")).toBeTruthy();
  });
});

describe("statement review", () => {
  it("shows the reconciliation warning with the difference and import errors", async () => {
    vi.mocked(getStatementReview).mockResolvedValue(
      reviewFixture(statementFixture({ reconciliation_diff_minor: 150 }), [rowFixture({ id: "r1", row_status: "USER_APPROVED" })], [
        importErrorFixture(),
      ]),
    );
    renderReview();

    const alert = await screen.findByRole("alert");
    expect(within(alert).getByText(/The difference is ₹1.50/)).toBeTruthy();
    // Beside the alert, not in it: a press on a row's picture button must not read the warning out again.
    expect(screen.getByText(/Page 1, statement row 5: Balance mismatch/).closest('[role="alert"]')).toBeNull();
  });

  it("names the page and shows the raw row text as plain text under each error", async () => {
    const raw = "01/05 UPI/SWIGGY <b>450.00</b> Dr";
    vi.mocked(getStatementReview).mockResolvedValue(
      reviewFixture(statementFixture({ reconciliation_diff_minor: 150 }), [rowFixture({ id: "r1", row_status: "USER_APPROVED" })], [
        { ...importErrorFixture(), page_number: 2, row_index: 5, raw_row_text: raw },
        { ...importErrorFixture(), id: "e2", page_number: null, row_index: null, error_message: "Unreadable", raw_row_text: "" },
      ]),
    );
    const { container } = renderReview();

    await screen.findByRole("alert");
    expect(screen.getByText(/Page 2, statement row 6: Balance mismatch/)).toBeTruthy();
    expect(screen.getByText(/Unknown row: Unreadable/)).toBeTruthy();
    const quoted = container.querySelectorAll("q.stmt-raw-row");
    expect(quoted).toHaveLength(1);
    expect(quoted[0]?.textContent).toBe(raw);
    expect(container.querySelector("b")).toBeNull();
  });

  it("sends approve, reject and not-a-duplicate as PATCH bodies", async () => {
    vi.mocked(getStatementReview).mockResolvedValue(
      reviewFixture(statementFixture(), [
        rowFixture({ id: "r1", row_status: "PENDING_REVIEW" }),
        rowFixture({ id: "r2", row_index: 2, row_status: "DUPLICATE" }),
      ]),
    );
    const user = userEvent.setup();
    renderReview();

    await user.click(await screen.findByRole("button", { name: "Approve" }));
    expect(patchStatementRow).toHaveBeenLastCalledWith("r1", { row_status: "USER_APPROVED" });

    await user.click(screen.getByRole("button", { name: "Not a duplicate" }));
    expect(patchStatementRow).toHaveBeenLastCalledWith("r2", { row_status: "USER_APPROVED" });
  });

  it("sends reject as a PATCH body", async () => {
    vi.mocked(getStatementReview).mockResolvedValue(
      reviewFixture(statementFixture(), [rowFixture({ id: "r1", row_status: "PENDING_REVIEW" })]),
    );
    const user = userEvent.setup();
    renderReview();

    await user.click(await screen.findByRole("button", { name: "Reject" }));
    expect(patchStatementRow).toHaveBeenCalledWith("r1", { row_status: "REJECTED" });
  });

  it("shows the row state from the PATCH response, not the sent patch", async () => {
    vi.mocked(getStatementReview).mockResolvedValue(
      reviewFixture(statementFixture(), [rowFixture({ id: "r1", row_status: "PENDING_REVIEW" })]),
    );
    vi.mocked(patchStatementRow).mockResolvedValueOnce(
      rowFixture({ id: "r1", row_status: "REJECTED" }),
    );
    const user = userEvent.setup();
    renderReview();

    await user.click(await screen.findByRole("button", { name: "Approve" }));

    expect(await screen.findByText("Rejected", { selector: ".status-text" })).toBeTruthy();
    expect(screen.queryByText("Approved", { selector: ".status-text" })).toBeNull();
  });

  it("approves every pending row sequentially with Approve all pending", async () => {
    vi.mocked(getStatementReview).mockResolvedValue(
      reviewFixture(statementFixture(), [
        rowFixture({ id: "r1", row_status: "PENDING_REVIEW" }),
        rowFixture({ id: "r2", row_index: 2, row_status: "PENDING_REVIEW" }),
      ]),
    );
    const user = userEvent.setup();
    renderReview();

    await user.click(await screen.findByRole("button", { name: "Approve all pending" }));

    await waitFor(() => expect(patchStatementRow).toHaveBeenCalledTimes(2));
    expect(patchStatementRow).toHaveBeenNthCalledWith(1, "r1", { row_status: "USER_APPROVED" });
    expect(patchStatementRow).toHaveBeenNthCalledWith(2, "r2", { row_status: "USER_APPROVED" });
  });

  it("disables commit while rows are pending and enables it after approval", async () => {
    vi.mocked(getStatementReview).mockResolvedValue(
      reviewFixture(statementFixture(), [rowFixture({ id: "r1", row_status: "PENDING_REVIEW" })]),
    );
    const user = userEvent.setup();
    renderReview();

    const commit = (await screen.findByRole("button", { name: "Commit statement" })) as HTMLButtonElement;
    expect(commit.disabled).toBe(true);
    expect(screen.getByText(/1 row still needs a decision/)).toBeTruthy();

    await user.click(screen.getByRole("button", { name: "Approve" }));
    await waitFor(() => {
      const enabled = screen.getByRole("button", { name: "Commit statement" }) as HTMLButtonElement;
      expect(enabled.disabled).toBe(false);
    });
  });

  it("shows the commit success message and the snapshot warning", async () => {
    vi.mocked(getStatementReview).mockResolvedValue(
      reviewFixture(statementFixture(), [rowFixture({ id: "r1", row_status: "USER_APPROVED" })]),
    );
    vi.mocked(commitStatement).mockResolvedValue({
      statement_id: "st-1",
      committed_count: 3,
      skipped_count: 0,
      already_committed: false,
      snapshot_written: false,
    });
    const user = userEvent.setup();
    renderReview();

    await user.click(await screen.findByRole("button", { name: "Commit statement" }));

    expect(await screen.findByText("Committed 3 transactions")).toBeTruthy();
    expect(screen.getByText("The ledger balance does not match this statement's closing balance.")).toBeTruthy();
  });

  it("shows the server message when the statement does not reconcile", async () => {
    vi.mocked(getStatementReview).mockResolvedValue(
      reviewFixture(statementFixture({ reconciliation_diff_minor: 0 }), [rowFixture({ id: "r1", row_status: "USER_APPROVED" })]),
    );
    vi.mocked(commitStatement).mockRejectedValue(
      new ApiError(409, "STATEMENT_NOT_RECONCILED", "The statement does not reconcile yet."),
    );
    const user = userEvent.setup();
    renderReview();

    await user.click(await screen.findByRole("button", { name: "Commit statement" }));

    expect(await screen.findByText("The statement does not reconcile yet.")).toBeTruthy();
  });

  it("opens an approved statement read-only", async () => {
    vi.mocked(getStatementReview).mockResolvedValue(
      reviewFixture(statementFixture({ processing_status: "APPROVED" }), [rowFixture({ id: "r1", row_status: "COMMITTED" })]),
    );
    renderReview();

    expect(await screen.findByText("This statement is already committed.")).toBeTruthy();
    expect(screen.queryByRole("button", { name: "Commit statement" })).toBeNull();
    expect(screen.queryByRole("button", { name: "Approve all pending" })).toBeNull();
  });
});

const salaryCategory: Category = {
  ...foodCategory,
  id: "cat-salary",
  name: "Salary",
  category_type: "INCOME",
  is_discretionary: false,
  is_system_category: false,
};

describe("statement review categories and committed rows", () => {
  it("offers only spending categories for a money-out row", async () => {
    vi.mocked(listCategories).mockResolvedValue([foodCategory, salaryCategory]);
    vi.mocked(getStatementReview).mockResolvedValue(reviewFixture(statementFixture(), [rowFixture({ id: "r1" })]));
    renderReview();

    const select = await screen.findByRole("combobox", { name: "Category" });
    const names = within(select).getAllByRole("option").map((option) => option.textContent);
    expect(names).toContain("Food & Dining");
    expect(names).not.toContain("Salary");
  });

  it("offers only income categories for a money-in row", async () => {
    vi.mocked(listCategories).mockResolvedValue([foodCategory, salaryCategory]);
    vi.mocked(getStatementReview).mockResolvedValue(
      reviewFixture(statementFixture(), [rowFixture({ id: "r2", direction: "CREDIT", clean_description: "Salary credit" })]),
    );
    renderReview();

    const select = await screen.findByRole("combobox", { name: "Category" });
    const names = within(select).getAllByRole("option").map((option) => option.textContent);
    expect(names).toContain("Salary");
    expect(names).not.toContain("Food & Dining");
  });

  it("keeps a suggested category of the other type selected", async () => {
    vi.mocked(listCategories).mockResolvedValue([foodCategory, salaryCategory]);
    vi.mocked(getStatementReview).mockResolvedValue(
      reviewFixture(statementFixture(), [rowFixture({ id: "r5", suggested_category_id: "cat-salary" })]),
    );
    renderReview();

    const select = (await screen.findByRole("combobox", { name: "Category" })) as HTMLSelectElement;
    expect(select.value).toBe("cat-salary");
    const salaryOption = within(select).getByRole("option", { name: "Salary" }) as HTMLOptionElement;
    expect(salaryOption.selected).toBe(true);
  });

  it("shows committed rows as Committed with no action buttons", async () => {
    vi.mocked(getStatementReview).mockResolvedValue(
      reviewFixture(statementFixture(), [rowFixture({ id: "r3", row_status: "COMMITTED", clean_description: "Done row" })]),
    );
    renderReview();

    const rowText = await screen.findByText("Committed");
    const row = rowText.closest("li");
    expect(row).not.toBeNull();
    expect(within(row as HTMLElement).queryByRole("button", { name: "Approve" })).toBeNull();
    expect(within(row as HTMLElement).queryByRole("button", { name: "Reject" })).toBeNull();
  });

  it("refetches the review after commit so the rows show Committed", async () => {
    const user = userEvent.setup();
    vi.mocked(getStatementReview)
      .mockResolvedValueOnce(reviewFixture(statementFixture(), [rowFixture({ id: "r4", row_status: "USER_APPROVED" })]))
      .mockResolvedValueOnce(reviewFixture(statementFixture({ processing_status: "APPROVED" }), [rowFixture({ id: "r4", row_status: "COMMITTED" })]));
    vi.mocked(commitStatement).mockResolvedValue({
      statement_id: "st-1",
      committed_count: 1,
      skipped_count: 0,
      already_committed: false,
      snapshot_written: true,
    });
    renderReview();

    await user.click(await screen.findByRole("button", { name: "Commit statement" }));

    await waitFor(() => expect(getStatementReview).toHaveBeenCalledTimes(2));
    expect(await screen.findByText("Committed", { selector: ".status-text" })).toBeTruthy();
    expect(screen.queryByRole("button", { name: "Reject" })).toBeNull();
  });

  it("shows the Choose a category placeholder when the suggested category is not loaded", async () => {
    vi.mocked(getStatementReview).mockResolvedValue(
      reviewFixture(statementFixture(), [rowFixture({ id: "r5", suggested_category_id: "cat-missing" })]),
    );
    renderReview();

    const select = (await screen.findByLabelText("Category")) as HTMLSelectElement;

    expect(select.value).toBe("");
    expect(select.selectedOptions[0]?.textContent).toBe("Choose a category");
    expect(select.selectedOptions[0]?.disabled).toBe(false);
    expect(screen.getByRole("button", { name: "Approve" })).toBeTruthy();
  });
});

describe("statement review read from a scan", () => {
  const SCAN_NOTICE =
    "This statement was read from a scan. Text recognition can misread dates and descriptions or miss a faint row, so compare it with the original before you approve anything.";

  it("warns to compare every row when a scan awaits review", async () => {
    vi.mocked(getStatementReview).mockResolvedValue(
      reviewFixture(statementFixture({ read_from_scan: true }), [rowFixture({ id: "r1" })]),
    );
    renderReview();

    expect(await screen.findByText(SCAN_NOTICE)).toBeTruthy();
  });

  it("does not show the scan warning for a statement read from a CSV", async () => {
    vi.mocked(getStatementReview).mockResolvedValue(reviewFixture(statementFixture(), [rowFixture({ id: "r1" })]));
    renderReview();

    expect(await screen.findByText("Swiggy")).toBeTruthy();
    expect(screen.queryByText(SCAN_NOTICE)).toBeNull();
  });

  it("does not show the scan warning once the scan is approved", async () => {
    vi.mocked(getStatementReview).mockResolvedValue(
      reviewFixture(statementFixture({ read_from_scan: true, processing_status: "APPROVED" }), [
        rowFixture({ id: "r1", row_status: "COMMITTED" }),
      ]),
    );
    renderReview();

    expect(await screen.findByText("Committed", { selector: ".status-text" })).toBeTruthy();
    expect(screen.queryByText(SCAN_NOTICE)).toBeNull();
  });

  it("shows the raw description and the page, date and balance for a scanned row", async () => {
    vi.mocked(getStatementReview).mockResolvedValue(
      reviewFixture(statementFixture({ read_from_scan: true }), [
        rowFixture({
          id: "r1",
          page_number: 2,
          tx_date: "2026-05-03",
          raw_description: "UPI/SWIGGY/0012",
          clean_description: "Swiggy",
          stated_balance_minor: 123400,
        }),
      ]),
    );
    renderReview();

    expect(await screen.findByText("UPI/SWIGGY/0012")).toBeTruthy();
    expect(screen.queryByText("Swiggy")).toBeNull();
    expect(screen.getByText("3 May 2026 · Page 2 · Balance ₹1,234.00")).toBeTruthy();
  });

  it("leaves out the balance for a scanned row whose balance is not stated", async () => {
    vi.mocked(getStatementReview).mockResolvedValue(
      reviewFixture(statementFixture({ read_from_scan: true }), [
        rowFixture({ id: "r1", page_number: 3, tx_date: "2026-05-03", stated_balance_minor: null }),
      ]),
    );
    renderReview();

    expect(await screen.findByText("3 May 2026 · Page 3")).toBeTruthy();
  });

  it("keeps the clean description and the date alone for a row from a CSV", async () => {
    vi.mocked(getStatementReview).mockResolvedValue(
      reviewFixture(statementFixture(), [
        rowFixture({ id: "r1", page_number: 2, stated_balance_minor: 123400, raw_description: "UPI/SWIGGY/0012" }),
      ]),
    );
    renderReview();

    expect(await screen.findByText("Swiggy")).toBeTruthy();
    expect(screen.queryByText("UPI/SWIGGY/0012")).toBeNull();
    expect(screen.queryByText(/Page 2/)).toBeNull();
  });
});

describe("statement review scan confirmation", () => {
  const CHECK_LABEL =
    "Every row (1 in total) and the closing balance of ₹1,500.00 match the original, and so does the opening balance of ₹1,000.00 if it is printed.";
  const CONFIRM_HINT = "Confirm the scan check above first.";

  function renderScan(rows: StatementRow[], overrides: Partial<ReviewStatement> = {}) {
    vi.mocked(getStatementReview).mockResolvedValue(reviewFixture(statementFixture({ read_from_scan: true, ...overrides }), rows));
    renderReview();
  }

  it("blocks Approve all pending and commit until the scan check is ticked", async () => {
    renderScan([rowFixture({ id: "r1", row_status: "PENDING_REVIEW" })]);

    const approveAll = await screen.findByRole("button", { name: "Approve all pending" });
    expect((approveAll as HTMLButtonElement).disabled).toBe(true);
    expect(screen.getByText(CONFIRM_HINT).id).toBe(approveAll.getAttribute("aria-describedby"));
    expect((screen.getByRole("button", { name: "Commit statement" }) as HTMLButtonElement).disabled).toBe(true);
  });

  it("allows bulk approve once the scan check is ticked, and removes the hint", async () => {
    const user = userEvent.setup();
    renderScan([rowFixture({ id: "r1", row_status: "PENDING_REVIEW" })]);

    await user.click(await screen.findByRole("switch", { name: CHECK_LABEL }));

    const approveAll = screen.getByRole("button", { name: "Approve all pending" }) as HTMLButtonElement;
    expect(approveAll.disabled).toBe(false);
    expect(screen.queryByText(CONFIRM_HINT)).toBeNull();
    await user.click(approveAll);
    expect(patchStatementRow).toHaveBeenCalledWith("r1", { row_status: "USER_APPROVED" });
  });

  it("allows commit once the scan check is ticked", async () => {
    const user = userEvent.setup();
    renderScan([rowFixture({ id: "r1", row_status: "USER_APPROVED" })]);

    await user.click(await screen.findByRole("switch", { name: CHECK_LABEL }));

    expect((screen.getByRole("button", { name: "Commit statement" }) as HTMLButtonElement).disabled).toBe(false);
    expect(screen.queryByText("Confirm above that the scan matches the original.")).toBeNull();
  });

  it("blocks again when the scan check is unticked", async () => {
    const user = userEvent.setup();
    renderScan([rowFixture({ id: "r1", row_status: "USER_APPROVED" })]);
    const checkbox = (await screen.findByRole("switch", { name: CHECK_LABEL })) as HTMLInputElement;

    await user.click(checkbox);
    await user.click(checkbox);

    expect(checkbox.checked).toBe(false);
    expect((screen.getByRole("button", { name: "Commit statement" }) as HTMLButtonElement).disabled).toBe(true);
  });

  it("keeps single-row approve available while the scan check is unticked", async () => {
    const user = userEvent.setup();
    renderScan([rowFixture({ id: "r1", row_status: "PENDING_REVIEW" })]);

    await user.click(await screen.findByRole("button", { name: "Approve" }));

    expect(patchStatementRow).toHaveBeenCalledWith("r1", { row_status: "USER_APPROVED" });
  });

  it("shows nothing about the scan check for a statement read from a CSV", async () => {
    vi.mocked(getStatementReview).mockResolvedValue(reviewFixture(statementFixture(), [rowFixture({ id: "r1", row_status: "USER_APPROVED" })]));
    renderReview();

    expect(await screen.findByRole("button", { name: "Commit statement" })).toBeTruthy();
    expect(screen.queryByRole("switch", { name: CHECK_LABEL })).toBeNull();
    expect(screen.queryByText("Confirm above that the scan matches the original.")).toBeNull();
  });

  it("shows nothing about the scan check for an approved scan", async () => {
    renderScan([rowFixture({ id: "r1", row_status: "COMMITTED" })], { processing_status: "APPROVED" });

    expect(await screen.findByText("Committed", { selector: ".status-text" })).toBeTruthy();
    expect(screen.queryByRole("switch", { name: CHECK_LABEL })).toBeNull();
  });
});


describe("statement review after a discard is refused as committed", () => {
  const COMMITTED_TEXT = "This statement was already committed, so it cannot be discarded.";

  beforeAll(() => {
    if (typeof HTMLDialogElement.prototype.showModal !== "function") {
      HTMLDialogElement.prototype.showModal = function showModal(this: HTMLDialogElement) {
        this.setAttribute("open", "");
      };
    }
    if (typeof HTMLDialogElement.prototype.close !== "function") {
      HTMLDialogElement.prototype.close = function close(this: HTMLDialogElement) {
        this.removeAttribute("open");
      };
    }
  });

  it("keeps the notice visible and focused, and closes the dialog, when the review reloads as approved", async () => {
    vi.mocked(getStatementReview)
      .mockResolvedValueOnce(reviewFixture(statementFixture(), [rowFixture({ id: "r1" })]))
      .mockResolvedValue(reviewFixture(statementFixture({ processing_status: "APPROVED" }), [rowFixture({ id: "r1" })]));
    vi.mocked(discardStatement).mockRejectedValue(new ApiError(409, "STATEMENT_COMMITTED", "committed"));
    const user = userEvent.setup();
    renderReview();

    await user.click(await screen.findByRole("button", { name: "Discard statement" }));
    const dialog = screen.getByRole("dialog");
    await user.click(within(dialog).getByRole("button", { name: "Discard statement" }));

    const notice = (await screen.findByText(COMMITTED_TEXT)).closest('[role="alert"]') as HTMLElement;
    await waitFor(() => expect(document.activeElement).toBe(notice));
    expect(dialog.hasAttribute("open")).toBe(false);
    await waitFor(() => expect(screen.queryByRole("button", { name: "Discard statement" })).toBeNull());
    expect(screen.getByText(COMMITTED_TEXT)).toBeTruthy();
  });
});
