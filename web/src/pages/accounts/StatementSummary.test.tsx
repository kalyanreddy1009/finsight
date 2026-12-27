import { render, screen } from "@testing-library/react";
import { describe, expect, it } from "vitest";
import type { ReviewStatement } from "../../api/statements";
import { StatementSummary } from "./StatementSummary";

const WARNING = "FinSight cannot tell if rows are missing. Compare the rows with your bank before you commit.";

function statementFixture(overrides: Partial<ReviewStatement> = {}): ReviewStatement {
  return {
    id: "st-1",
    account_id: "acc-1",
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
    account_name: "Savings",
    read_from_scan: false,
    balance_source: "STATEMENT",
    balance_note: null,
    ...overrides,
  };
}

function renderSummary(statement: ReviewStatement) {
  render(<StatementSummary statement={statement} rows={[]} importErrors={[]} />);
}

describe("StatementSummary for an unverified statement", () => {
  const unverified = statementFixture({ balance_source: "UNVERIFIED", reconciliation_diff_minor: 0 });

  it("says the balance is not checked and never that it matches", () => {
    renderSummary(unverified);

    expect(screen.getByText("Not checked: the file states no closing balance")).not.toBeNull();
    expect(screen.queryByText("Matches the closing balance")).toBeNull();
  });

  it("replaces the opening and closing balances with a note that the file has none", () => {
    renderSummary(unverified);

    expect(screen.getAllByText("Not in the file")).toHaveLength(2);
  });

  it("warns that missing rows cannot be detected while the statement needs review", () => {
    renderSummary(unverified);

    expect(screen.getByText(WARNING).className).toContain("accounts-warning");
  });

  it("hides the warning once the statement is no longer under review", () => {
    renderSummary({ ...unverified, processing_status: "APPROVED" });

    expect(screen.queryByText(WARNING)).toBeNull();
  });
});

describe("StatementSummary for statements with a stated balance", () => {
  it("says the statement matches its closing balance when the difference is zero", () => {
    renderSummary(statementFixture({ balance_source: "STATEMENT" }));

    expect(screen.getByText("Matches the closing balance")).not.toBeNull();
    expect(screen.queryByText(WARNING)).toBeNull();
  });

  it("says the statement matches for a user-supplied outstanding amount", () => {
    renderSummary(statementFixture({ balance_source: "USER_SUPPLIED" }));

    expect(screen.getByText("Matches the closing balance")).not.toBeNull();
    expect(screen.queryByText("Not in the file")).toBeNull();
  });
});
