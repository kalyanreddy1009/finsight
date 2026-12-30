import { render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { beforeAll, beforeEach, describe, expect, it, vi } from "vitest";
import { updateAccount } from "../../api/accounts";
import { ApiError } from "../../api/client";
import type { Account } from "../../api/types";
import { CloseAccountDialog } from "./CloseAccountDialog";

vi.mock("../../api/accounts", () => ({ updateAccount: vi.fn() }));

// jsdom may not implement the native dialog methods; these stand-ins toggle the open attribute.
beforeAll(() => {
  if (typeof HTMLDialogElement.prototype.showModal !== "function") {
    HTMLDialogElement.prototype.showModal = function showModal(this: HTMLDialogElement) {
      this.setAttribute("open", "");
    };
  }
});

function account(overrides: Partial<Account>): Account {
  return {
    id: "a1",
    name: "HDFC Savings",
    account_class: "ASSET",
    account_subtype: "BANK_SAVINGS",
    institution: "HDFC",
    account_last4: null,
    currency: "INR",
    opening_balance_minor: null,
    current_balance_minor: 0,
    credit_limit_minor: null,
    billing_day: null,
    due_day: null,
    is_liquid: true,
    is_active: true,
    version: 3,
    created_at: "2026-01-01T00:00:00Z",
    updated_at: "2026-01-01T00:00:00Z",
    ...overrides,
  };
}

function renderDialog(subject: Account) {
  const onClose = vi.fn();
  const onClosed = vi.fn();
  const onRefresh = vi.fn();
  const dialogFor = (current: Account) => (
    <CloseAccountDialog account={current} onClose={onClose} onClosed={onClosed} onRefresh={onRefresh} />
  );
  const view = render(dialogFor(subject));
  return { onClose, onClosed, onRefresh, rerenderWith: (next: Account) => view.rerender(dialogFor(next)) };
}

describe("CloseAccountDialog", () => {
  beforeEach(() => {
    vi.mocked(updateAccount).mockReset();
  });

  it("asks for the balance to be cleared first, with only a Done button", async () => {
    const user = userEvent.setup();
    const { onClose } = renderDialog(account({ current_balance_minor: 2500005 }));

    expect(screen.getByText("HDFC Savings still has a balance of ₹25,000.05. Bring it to ₹0.00 before closing the account.")).toBeTruthy();
    expect(screen.queryByRole("button", { name: "Close account" })).toBeNull();

    await user.click(screen.getByRole("button", { name: "Done" }));
    expect(onClose).toHaveBeenCalledTimes(1);
    expect(updateAccount).not.toHaveBeenCalled();
  });

  it("states the amount owed for a liability with a negative balance", () => {
    renderDialog(
      account({ name: "Amex Gold", account_class: "LIABILITY", account_subtype: "CREDIT_CARD", current_balance_minor: -1600000 }),
    );

    expect(screen.getByText("Amex Gold still has ₹16,000.00 owed. Bring it to ₹0.00 before closing the account.")).toBeTruthy();
  });

  it("uses the balance sentence for an overpaid liability", () => {
    renderDialog(
      account({ name: "Amex Gold", account_class: "LIABILITY", account_subtype: "CREDIT_CARD", current_balance_minor: 500000 }),
    );

    expect(screen.getByText("Amex Gold still has a balance of ₹5,000.00. Bring it to ₹0.00 before closing the account.")).toBeTruthy();
  });

  it("closes an account with a zero balance and sends is_active false", async () => {
    const closed = account({ is_active: false, version: 4 });
    vi.mocked(updateAccount).mockResolvedValue(closed);
    const user = userEvent.setup();
    const { onClosed } = renderDialog(account({ name: "HDFC Savings" }));

    expect(
      screen.getByText(
        "HDFC Savings will move to Closed, and you will not be able to add transactions or statements to it. Its history stays, and you can reopen it at any time.",
      ),
    ).toBeTruthy();
    await user.click(screen.getByRole("button", { name: "Close account" }));

    await waitFor(() => expect(onClosed).toHaveBeenCalledWith(closed));
    expect(updateAccount).toHaveBeenCalledWith("a1", 3, { is_active: false });
  });

  it("shows the conflict message, reloads the accounts and stays open", async () => {
    vi.mocked(updateAccount).mockRejectedValue(
      new ApiError(409, "VERSION_CONFLICT", "The account was changed by someone else."),
    );
    const user = userEvent.setup();
    const { onClosed, onRefresh } = renderDialog(account({}));

    await user.click(screen.getByRole("button", { name: "Close account" }));

    expect((await screen.findByRole("alert")).textContent).toBe(
      "This account was changed somewhere else. Close this window and open it again to see the latest details.",
    );
    expect(onRefresh).toHaveBeenCalledTimes(1);
    expect(onClosed).not.toHaveBeenCalled();
    expect(screen.getByRole("dialog")).toBeTruthy();
  });

  it("keeps the version it opened with when a newer copy arrives", async () => {
    vi.mocked(updateAccount).mockResolvedValue(account({ is_active: false, version: 5 }));
    const user = userEvent.setup();
    const { rerenderWith } = renderDialog(account({}));

    rerenderWith(account({ version: 4 }));
    await user.click(screen.getByRole("button", { name: "Close account" }));

    expect(updateAccount).toHaveBeenCalledWith("a1", 3, { is_active: false });
  });

  it("shows the server message and reloads when the account is not empty", async () => {
    vi.mocked(updateAccount).mockRejectedValue(
      new ApiError(409, "ACCOUNT_NOT_EMPTY", "Move its transactions to another account first."),
    );
    const user = userEvent.setup();
    const { onClosed, onRefresh } = renderDialog(account({}));

    await user.click(screen.getByRole("button", { name: "Close account" }));

    expect((await screen.findByRole("alert")).textContent).toBe("Move its transactions to another account first.");
    expect(onRefresh).toHaveBeenCalledTimes(1);
    expect(onClosed).not.toHaveBeenCalled();
  });
});
