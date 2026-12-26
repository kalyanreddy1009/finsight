import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, describe, expect, it, vi } from "vitest";
import type { Account } from "../../api/types";
import { AccountRow, type AccountRowActions } from "./AccountRow";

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

function actions(): AccountRowActions {
  return { onEdit: vi.fn(), onClose: vi.fn(), onReopen: vi.fn() };
}

function renderRow(isActive: boolean, rowActions: AccountRowActions = actions(), busy = false) {
  const row = account(isActive);
  render(
    <ul>
      <AccountRow account={row} busy={busy} actions={rowActions} />
    </ul>,
  );
  return { row, rowActions };
}

describe("AccountRow card payment due", () => {
  afterEach(() => {
    vi.useRealTimers();
  });

  function renderCard(overrides: Partial<Account>) {
    const card: Account = {
      ...account(true),
      account_class: "LIABILITY",
      account_subtype: "CREDIT_CARD",
      current_balance_minor: -50000,
      credit_limit_minor: 100000,
      billing_day: 12,
      due_day: 2,
      ...overrides,
    };
    render(
      <ul>
        <AccountRow account={card} busy={false} actions={actions()} />
      </ul>,
    );
  }

  it("shows the next payment due under the utilisation caption", () => {
    vi.useFakeTimers({ toFake: ["Date"] });
    vi.setSystemTime(new Date(2026, 11, 26, 10));
    renderCard({});

    const due = screen.getByText("Payment due 2 Jan · in 7 days");
    expect(due.classList.contains("caption")).toBe(true);
    expect(due.classList.contains("account-due-soon")).toBe(false);
  });

  it("marks a payment due within three days as due soon", () => {
    vi.useFakeTimers({ toFake: ["Date"] });
    vi.setSystemTime(new Date(2026, 11, 26, 10));
    renderCard({ billing_day: null, due_day: 28 });

    expect(screen.getByText("Payment due 28 Dec · in 2 days").classList.contains("account-due-soon")).toBe(true);
  });
});

describe("AccountRow", () => {
  it("shows the text Closed on an inactive account", () => {
    renderRow(false);
    expect(screen.getByText("Closed")).toBeTruthy();
  });

  it("shows no Closed label on an active account", () => {
    renderRow(true);
    expect(screen.queryByText("Closed")).toBeNull();
  });

  it("gives the row an id from the account id", () => {
    renderRow(true);
    expect(document.getElementById("account-a1")?.tagName).toBe("LI");
  });

  it("offers Edit and Close account for an active account, and passes the account to the action", async () => {
    const user = userEvent.setup();
    const { row, rowActions } = renderRow(true);

    await user.click(screen.getByRole("button", { name: "More actions for Old Savings" }));
    expect(screen.getByRole("menuitem", { name: "Edit" })).toBeTruthy();
    expect(screen.getByRole("menuitem", { name: "Close account" })).toBeTruthy();
    expect(screen.queryByRole("menuitem", { name: "Reopen account" })).toBeNull();

    await user.click(screen.getByRole("menuitem", { name: "Close account" }));
    expect(rowActions.onClose).toHaveBeenCalledWith(row);
    expect(rowActions.onEdit).not.toHaveBeenCalled();
  });

  it("offers Edit and Reopen account for a closed account", async () => {
    const user = userEvent.setup();
    const { row, rowActions } = renderRow(false);

    await user.click(screen.getByRole("button", { name: "More actions for Old Savings" }));
    expect(screen.queryByRole("menuitem", { name: "Close account" })).toBeNull();

    await user.click(screen.getByRole("menuitem", { name: "Reopen account" }));
    expect(rowActions.onReopen).toHaveBeenCalledWith(row);
  });

  it("disables the menu while the row is busy", () => {
    renderRow(true, actions(), true);

    expect(screen.getByRole("button", { name: "More actions for Old Savings" }).hasAttribute("disabled")).toBe(true);
  });
});
