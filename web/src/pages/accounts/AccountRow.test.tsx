import { render, screen } from "@testing-library/react";
import { describe, expect, it } from "vitest";
import type { Account } from "../../api/types";
import { AccountRow } from "./AccountRow";

function account(isActive: boolean): Account {
  return {
    id: "a1",
    name: "Old Savings",
    account_class: "ASSET",
    account_subtype: "BANK_SAVINGS",
    institution: "HDFC",
    currency: "INR",
    opening_balance_minor: 0,
    current_balance_minor: 0,
    credit_limit_minor: null,
    billing_day: null,
    due_day: null,
    is_liquid: true,
    is_active: isActive,
    version: 1,
    created_at: "2026-01-01T00:00:00.000Z",
    updated_at: "2026-01-01T00:00:00.000Z",
  } as Account;
}

function renderRow(isActive: boolean) {
  render(
    <ul>
      <AccountRow account={account(isActive)} />
    </ul>,
  );
}

describe("AccountRow", () => {
  it("shows the text Closed on an inactive account", () => {
    renderRow(false);
    expect(screen.getByText("Closed")).toBeTruthy();
  });

  it("shows no Closed label on an active account", () => {
    renderRow(true);
    expect(screen.queryByText("Closed")).toBeNull();
  });
});
