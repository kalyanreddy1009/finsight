import { render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { beforeAll, beforeEach, describe, expect, it, vi } from "vitest";
import { updateAccount } from "../../api/accounts";
import { ApiError } from "../../api/client";
import type { Account } from "../../api/types";
import { EditAccountDialog } from "./EditAccountDialog";

vi.mock("../../api/accounts", () => ({ updateAccount: vi.fn() }));

// jsdom may not implement the native dialog methods; these stand-ins toggle the open attribute.
beforeAll(() => {
  if (typeof HTMLDialogElement.prototype.showModal !== "function") {
    HTMLDialogElement.prototype.showModal = function showModal(this: HTMLDialogElement) {
      this.setAttribute("open", "");
    };
  }
});

const CHANGED_ELSEWHERE = "This account was changed somewhere else. Close this window and open it again to see the latest details.";

function savedAccount(overrides: Partial<Account> = {}): Account {
  return {
    id: "a1",
    name: "HDFC Savings",
    account_class: "ASSET",
    account_subtype: "BANK_SAVINGS",
    institution: "HDFC",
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

function renderDialog(account: Account | null = savedAccount()) {
  const onSaved = vi.fn();
  const onRefresh = vi.fn();
  const onClose = vi.fn();
  const view = render(<EditAccountDialog account={account} onClose={onClose} onSaved={onSaved} onRefresh={onRefresh} />);
  const rerenderWith = (next: Account | null) =>
    view.rerender(<EditAccountDialog account={next} onClose={onClose} onSaved={onSaved} onRefresh={onRefresh} />);
  return { onSaved, onRefresh, rerenderWith };
}

// Types a new name and returns the Save Changes button.
async function rename(user: ReturnType<typeof userEvent.setup>, name: string) {
  const dialog = screen.getByRole("dialog");
  await user.clear(within(dialog).getByLabelText("Account name"));
  await user.type(within(dialog).getByLabelText("Account name"), name);
  return within(dialog).getByRole("button", { name: "Save Changes" });
}

describe("EditAccountDialog", () => {
  beforeEach(() => {
    vi.mocked(updateAccount).mockReset();
  });

  it("saves only the changed field with the version the dialog opened with", async () => {
    const updated = savedAccount({ name: "Main Savings", version: 4 });
    vi.mocked(updateAccount).mockResolvedValue(updated);
    const user = userEvent.setup();
    const { onSaved } = renderDialog();

    await user.click(await rename(user, "Main Savings"));

    await waitFor(() => expect(onSaved).toHaveBeenCalledWith(updated));
    expect(updateAccount).toHaveBeenCalledWith("a1", 3, { name: "Main Savings" });
  });

  it("sends no request and reports the account back when nothing changed", async () => {
    const account = savedAccount();
    const user = userEvent.setup();
    const { onSaved } = renderDialog(account);

    await user.click(screen.getByRole("button", { name: "Save Changes" }));

    expect(updateAccount).not.toHaveBeenCalled();
    expect(onSaved).toHaveBeenCalledWith(account);
  });

  it("shows the conflict message, reloads the accounts and stays open", async () => {
    vi.mocked(updateAccount).mockRejectedValue(
      new ApiError(409, "VERSION_CONFLICT", "The account was changed by someone else."),
    );
    const user = userEvent.setup();
    const { onSaved, onRefresh } = renderDialog();

    await user.click(await rename(user, "Main Savings"));

    expect((await screen.findByRole("alert")).textContent).toBe(CHANGED_ELSEWHERE);
    expect(onRefresh).toHaveBeenCalledTimes(1);
    expect(onSaved).not.toHaveBeenCalled();
    expect(screen.getByRole("dialog")).toBeTruthy();
  });

  it("retries after a network error with the same request", async () => {
    const updated = savedAccount({ name: "Main Savings", version: 4 });
    vi.mocked(updateAccount)
      .mockRejectedValueOnce(new TypeError("Failed to fetch"))
      .mockResolvedValueOnce(updated);
    const user = userEvent.setup();
    const { onSaved } = renderDialog();
    const save = await rename(user, "Main Savings");

    await user.click(save);
    expect((await screen.findByRole("alert")).textContent).toBe("Something went wrong. Try again.");
    await user.click(save);

    await waitFor(() => expect(onSaved).toHaveBeenCalledWith(updated));
    expect(updateAccount).toHaveBeenCalledTimes(2);
    expect(vi.mocked(updateAccount).mock.calls[1]).toEqual(vi.mocked(updateAccount).mock.calls[0]);
  });

  it("keeps the account it opened with when a newer copy arrives", async () => {
    vi.mocked(updateAccount).mockResolvedValue(savedAccount({ name: "Main Savings", version: 4 }));
    const user = userEvent.setup();
    const { rerenderWith } = renderDialog();

    const save = await rename(user, "Main Savings");
    rerenderWith(savedAccount({ version: 4, name: "Changed elsewhere", institution: "Other" }));
    await user.click(save);

    expect(updateAccount).toHaveBeenCalledWith("a1", 3, { name: "Main Savings" });
  });
});
