import { fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { beforeAll, beforeEach, describe, expect, it, vi } from "vitest";
import { getOpeningBalance, putOpeningBalance, updateAccount, type OpeningBalance } from "../../api/accounts";
import { ApiError } from "../../api/client";
import type { Account } from "../../api/types";
import { EditAccountDialog } from "./EditAccountDialog";
import { todayIso } from "./format";

vi.mock("../../api/accounts", () => ({
  updateAccount: vi.fn(),
  getOpeningBalance: vi.fn(),
  putOpeningBalance: vi.fn(),
}));

// jsdom may not implement the native dialog methods; these stand-ins toggle the open attribute.
beforeAll(() => {
  if (typeof HTMLDialogElement.prototype.showModal !== "function") {
    HTMLDialogElement.prototype.showModal = function showModal(this: HTMLDialogElement) {
      this.setAttribute("open", "");
    };
  }
});

const CHANGED_ELSEWHERE = "This account was changed somewhere else. Close this window and open it again to see the latest details.";
const RUPEE_HINT = "In rupees, before any transactions you have added here.";
const FUTURE_DATE = "2999-01-01";

function savedAccount(overrides: Partial<Account> = {}): Account {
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

function savedLoan(): Account {
  return savedAccount({
    name: "Home loan",
    account_class: "LIABILITY",
    account_subtype: "LOAN_HOME",
    institution: "SBI",
  });
}

function savedCard(): Account {
  return savedAccount({
    name: "Amex Gold",
    account_class: "LIABILITY",
    account_subtype: "CREDIT_CARD",
    institution: "Amex",
    credit_limit_minor: 5000000,
    billing_day: 5,
    due_day: 25,
  });
}

function openingReply(overrides: Partial<OpeningBalance> = {}): OpeningBalance {
  return { opening_balance_minor: 0, opening_date: null, editable: true, locked_reason: null, ...overrides };
}

function renderDialog(account: Account | null = savedAccount()) {
  const onSaved = vi.fn();
  const onRefresh = vi.fn();
  const onClose = vi.fn();
  const view = render(<EditAccountDialog account={account} onClose={onClose} onSaved={onSaved} onRefresh={onRefresh} />);
  const rerenderWith = (next: Account | null) =>
    view.rerender(<EditAccountDialog account={next} onClose={onClose} onSaved={onSaved} onRefresh={onRefresh} />);
  return { onSaved, onRefresh, onClose, rerenderWith };
}

// Waits until the saved balance has loaded and the opening balance fields are enabled.
async function waitForOpeningLoaded() {
  await waitFor(() => expect(within(screen.getByRole("dialog")).getByLabelText(/Opening balance|Amount currently owed/)).toHaveProperty("disabled", false));
}

// Types a new name and returns the Save changes button.
async function rename(user: ReturnType<typeof userEvent.setup>, name: string) {
  const dialog = screen.getByRole("dialog");
  await user.clear(within(dialog).getByLabelText("Account name"));
  await user.type(within(dialog).getByLabelText("Account name"), name);
  return within(dialog).getByRole("button", { name: "Save changes" });
}

// Types a new opening balance and returns the Save changes button.
async function typeOpeningBalance(user: ReturnType<typeof userEvent.setup>, amount: string) {
  const dialog = screen.getByRole("dialog");
  await user.clear(within(dialog).getByLabelText(/Opening balance|Amount currently owed/));
  if (amount !== "") {
    await user.type(within(dialog).getByLabelText(/Opening balance|Amount currently owed/), amount);
  }
  return within(dialog).getByRole("button", { name: "Save changes" });
}

function setOpeningDate(date: string) {
  fireEvent.change(within(screen.getByRole("dialog")).getByLabelText("Opening date"), { target: { value: date } });
}

describe("EditAccountDialog", () => {
  beforeEach(() => {
    vi.mocked(updateAccount).mockReset();
    vi.mocked(getOpeningBalance).mockReset();
    vi.mocked(putOpeningBalance).mockReset();
    vi.mocked(getOpeningBalance).mockResolvedValue(openingReply());
  });

  it("saves only the changed field with the version the dialog opened with", async () => {
    const updated = savedAccount({ name: "Main Savings", version: 4 });
    vi.mocked(updateAccount).mockResolvedValue(updated);
    const user = userEvent.setup();
    const { onSaved } = renderDialog();

    await user.click(await rename(user, "Main Savings"));

    await waitFor(() => expect(onSaved).toHaveBeenCalledWith(updated));
    expect(updateAccount).toHaveBeenCalledWith("a1", 3, { name: "Main Savings" });
    expect(putOpeningBalance).not.toHaveBeenCalled();
  });

  it("sends no request and reports the account back when nothing changed", async () => {
    const account = savedAccount();
    const user = userEvent.setup();
    const { onSaved } = renderDialog(account);
    await waitForOpeningLoaded();

    await user.click(screen.getByRole("button", { name: "Save changes" }));

    expect(updateAccount).not.toHaveBeenCalled();
    expect(putOpeningBalance).not.toHaveBeenCalled();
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

  describe("account type", () => {
    it("offers every asset type to an asset account", async () => {
      renderDialog();
      const select = await screen.findByLabelText("Account type");

      expect(within(select).getAllByRole("option").map((option) => option.textContent)).toEqual([
        "Savings account",
        "Current account",
        "Cash",
        "Wallet",
        "Demat account",
        "Mutual funds",
        "Fixed deposit",
        "PF, EPF or PPF",
        "Physical asset",
      ]);
    });

    it("offers only the three loan types to a loan account", async () => {
      renderDialog(savedLoan());
      const select = await screen.findByLabelText("Account type");

      expect(within(select).getAllByRole("option").map((option) => option.textContent)).toEqual([
        "Home loan",
        "Vehicle loan",
        "Personal loan",
      ]);
    });

    it("shows no type select for a credit card, only the hint", async () => {
      renderDialog(savedCard());

      expect(screen.queryByLabelText("Account type")).toBeNull();
      expect(screen.getByText("A credit card's type cannot be changed.")).toBeTruthy();
    });

    it("saves a changed account type with the version the dialog opened with", async () => {
      const updated = savedAccount({ account_subtype: "BANK_CURRENT", version: 4 });
      vi.mocked(updateAccount).mockResolvedValue(updated);
      const user = userEvent.setup();
      const { onSaved } = renderDialog();

      await user.selectOptions(await screen.findByLabelText("Account type"), "BANK_CURRENT");
      await user.click(screen.getByRole("button", { name: "Save changes" }));

      await waitFor(() => expect(onSaved).toHaveBeenCalledWith(updated));
      expect(updateAccount).toHaveBeenCalledWith("a1", 3, { account_subtype: "BANK_CURRENT" });
    });

    it("shows the server's refusal when the type is in use", async () => {
      vi.mocked(updateAccount).mockRejectedValue(
        new ApiError(409, "ACCOUNT_TYPE_IN_USE", "Entries use this account as a savings account, so its type cannot change."),
      );
      const user = userEvent.setup();
      const { onSaved, onRefresh } = renderDialog();

      await user.selectOptions(await screen.findByLabelText("Account type"), "CASH");
      await user.click(screen.getByRole("button", { name: "Save changes" }));

      expect((await screen.findByRole("alert")).textContent).toBe(
        "Entries use this account as a savings account, so its type cannot change.",
      );
      expect(onSaved).not.toHaveBeenCalled();
      expect(onRefresh).not.toHaveBeenCalled();
    });
  });

  describe("last four digits", () => {
    it("shows last four digits for a bank account with its hint", async () => {
      renderDialog();

      const input = await screen.findByLabelText("Last four digits");
      expect(input.getAttribute("inputmode")).toBe("numeric");
      expect(input.getAttribute("maxlength")).toBe("4");
      expect(screen.getByText("Optional. Used to match your statements.")).toBeTruthy();
    });

    it("hides last four digits for an account that is not a bank account", async () => {
      renderDialog(savedAccount({ account_subtype: "CASH" }));
      await screen.findByLabelText("Account type");

      expect(screen.queryByLabelText("Last four digits")).toBeNull();
    });

    it("saves typed last four digits", async () => {
      const updated = savedAccount({ account_last4: "1234", version: 4 });
      vi.mocked(updateAccount).mockResolvedValue(updated);
      const user = userEvent.setup();
      const { onSaved } = renderDialog();

      await user.type(await screen.findByLabelText("Last four digits"), "1234");
      await user.click(screen.getByRole("button", { name: "Save changes" }));

      await waitFor(() => expect(onSaved).toHaveBeenCalledWith(updated));
      expect(updateAccount).toHaveBeenCalledWith("a1", 3, { account_last4: "1234" });
    });

    it("rejects last four digits that are not four digits and sends nothing", async () => {
      const user = userEvent.setup();
      renderDialog();

      await user.type(await screen.findByLabelText("Last four digits"), "12");
      await user.click(screen.getByRole("button", { name: "Save changes" }));

      expect((await screen.findByRole("alert")).textContent).toBe("Enter the last four digits, such as 1234.");
      expect(updateAccount).not.toHaveBeenCalled();
    });
  });

  describe("opening balance", () => {
    it("fills the amount and date from the saved balance", async () => {
      vi.mocked(getOpeningBalance).mockResolvedValue(openingReply({ opening_balance_minor: 1250050, opening_date: "2026-04-01" }));
      renderDialog();

      const dialog = screen.getByRole("dialog");
      expect(await within(dialog).findByDisplayValue("12500.50")).toBeTruthy();
      expect(within(dialog).getByLabelText("Opening date")).toHaveProperty("value", "2026-04-01");
      expect(getOpeningBalance).toHaveBeenCalledWith("a1");
      expect(within(dialog).getByText(RUPEE_HINT)).toBeTruthy();
    });

    it("disables both fields with a loading hint until the balance arrives", async () => {
      vi.mocked(getOpeningBalance).mockReturnValue(new Promise(() => undefined));
      renderDialog();

      const dialog = screen.getByRole("dialog");
      expect(within(dialog).getByLabelText("Opening balance")).toHaveProperty("disabled", true);
      expect(within(dialog).getByLabelText("Opening date")).toHaveProperty("disabled", true);
      expect(within(dialog).getAllByText("Loading…")).toHaveLength(2);
    });

    it("shows a retry message when the balance cannot load and still saves the other fields", async () => {
      vi.mocked(getOpeningBalance).mockRejectedValue(new ApiError(500, "INTERNAL", "The opening balance could not be loaded."));
      vi.mocked(updateAccount).mockResolvedValue(savedAccount({ name: "Main Savings", version: 4 }));
      const user = userEvent.setup();
      const { onSaved } = renderDialog();
      const dialog = screen.getByRole("dialog");

      expect((await within(dialog).findByRole("alert")).textContent).toBe("The opening balance could not be loaded.");
      expect(within(dialog).queryByLabelText("Opening balance")).toBeNull();

      await user.click(await rename(user, "Main Savings"));

      await waitFor(() => expect(onSaved).toHaveBeenCalled());
      expect(updateAccount).toHaveBeenCalledWith("a1", 3, { name: "Main Savings" });
      expect(putOpeningBalance).not.toHaveBeenCalled();
    });

    it("loads the balance again when Try again is pressed", async () => {
      vi.mocked(getOpeningBalance)
        .mockRejectedValueOnce(new ApiError(500, "INTERNAL", "The opening balance could not be loaded."))
        .mockResolvedValueOnce(openingReply({ opening_balance_minor: 50000, opening_date: "2026-04-01" }));
      const user = userEvent.setup();
      renderDialog();
      const dialog = screen.getByRole("dialog");

      await user.click(await within(dialog).findByRole("button", { name: "Try again" }));

      expect(await within(dialog).findByDisplayValue("500.00")).toBeTruthy();
      expect(getOpeningBalance).toHaveBeenCalledTimes(2);
    });

    it("hides the fields and explains an imported balance when it is not editable", async () => {
      vi.mocked(getOpeningBalance).mockResolvedValue(openingReply({ opening_balance_minor: 50000, editable: false }));
      renderDialog();
      const dialog = screen.getByRole("dialog");

      expect(await within(dialog).findByText("Imported statements set this account's opening balance.")).toBeTruthy();
      expect(within(dialog).queryByLabelText("Opening balance")).toBeNull();
      expect(within(dialog).queryByLabelText("Opening date")).toBeNull();
    });

    it("labels the amount as owed for a loan", async () => {
      renderDialog(savedLoan());

      expect(await screen.findByLabelText("Amount currently owed")).toBeTruthy();
    });

    it("drops the old cannot-be-changed hint from the edit dialog", async () => {
      renderDialog();
      await waitForOpeningLoaded();

      expect(screen.queryByText("The account type and opening balance cannot be changed after an account is added.")).toBeNull();
    });

    it("saves a changed balance with a PUT that uses the version the dialog opened with", async () => {
      const put = savedAccount({ version: 4, opening_balance_minor: 500000 });
      vi.mocked(putOpeningBalance).mockResolvedValue(put);
      const user = userEvent.setup();
      const { onSaved } = renderDialog();
      await waitForOpeningLoaded();

      const save = await typeOpeningBalance(user, "5000");
      setOpeningDate("2026-04-01");
      await user.click(save);

      await waitFor(() => expect(onSaved).toHaveBeenCalledWith(put));
      expect(putOpeningBalance).toHaveBeenCalledWith(
        "a1",
        3,
        { opening_balance_minor: 500000, opening_date: "2026-04-01" },
        expect.any(String),
      );
      expect(updateAccount).not.toHaveBeenCalled();
    });

    it("sends zero with no date when a blank amount removes the balance", async () => {
      vi.mocked(getOpeningBalance).mockResolvedValue(openingReply({ opening_balance_minor: 50000, opening_date: "2026-04-01" }));
      vi.mocked(putOpeningBalance).mockResolvedValue(savedAccount({ version: 4 }));
      const user = userEvent.setup();
      const { onSaved } = renderDialog();
      await screen.findByDisplayValue("500.00");

      const save = await typeOpeningBalance(user, "");
      setOpeningDate("");
      await user.click(save);

      await waitFor(() => expect(onSaved).toHaveBeenCalled());
      expect(putOpeningBalance).toHaveBeenCalledWith("a1", 3, { opening_balance_minor: 0, opening_date: null }, expect.any(String));
    });

    it("requires a date when an amount above zero is entered", async () => {
      const user = userEvent.setup();
      renderDialog();
      await waitForOpeningLoaded();

      await user.click(await typeOpeningBalance(user, "5000"));

      expect((await screen.findByRole("alert")).textContent).toBe("Enter the date this balance is as of.");
      expect(putOpeningBalance).not.toHaveBeenCalled();
    });

    it("rejects a date in the future", async () => {
      const user = userEvent.setup();
      renderDialog();
      await waitForOpeningLoaded();

      const save = await typeOpeningBalance(user, "5000");
      setOpeningDate(FUTURE_DATE);
      await user.click(save);

      expect((await screen.findByRole("alert")).textContent).toBe("Choose today or an earlier date.");
      expect(putOpeningBalance).not.toHaveBeenCalled();
    });

    it("accepts today as the opening date", async () => {
      vi.mocked(putOpeningBalance).mockResolvedValue(savedAccount({ version: 4 }));
      const user = userEvent.setup();
      const { onSaved } = renderDialog();
      await waitForOpeningLoaded();

      const save = await typeOpeningBalance(user, "5000");
      setOpeningDate(todayIso());
      await user.click(save);

      await waitFor(() => expect(onSaved).toHaveBeenCalled());
    });

    it("chains the version: the PUT uses the version the PATCH returned", async () => {
      const patched = savedAccount({ name: "Main Savings", version: 4 });
      const put = savedAccount({ name: "Main Savings", version: 5 });
      vi.mocked(updateAccount).mockResolvedValue(patched);
      vi.mocked(putOpeningBalance).mockResolvedValue(put);
      const user = userEvent.setup();
      const { onSaved } = renderDialog();
      await waitForOpeningLoaded();

      await rename(user, "Main Savings");
      const save = await typeOpeningBalance(user, "5000");
      setOpeningDate("2026-04-01");
      await user.click(save);

      await waitFor(() => expect(onSaved).toHaveBeenCalledWith(put));
      expect(updateAccount).toHaveBeenCalledWith("a1", 3, { name: "Main Savings" });
      expect(putOpeningBalance).toHaveBeenCalledWith(
        "a1",
        4,
        { opening_balance_minor: 500000, opening_date: "2026-04-01" },
        expect.any(String),
      );
    });

    it("keeps the new version, shows the error and refreshes when the PUT fails after the PATCH", async () => {
      vi.mocked(updateAccount).mockResolvedValue(savedAccount({ name: "Main Savings", version: 4 }));
      vi.mocked(putOpeningBalance).mockRejectedValue(new ApiError(409, "OPENING_BALANCE_LOCKED", "The opening balance is locked."));
      const user = userEvent.setup();
      const { onSaved, onRefresh } = renderDialog();
      await waitForOpeningLoaded();

      await rename(user, "Main Savings");
      const save = await typeOpeningBalance(user, "5000");
      setOpeningDate("2026-04-01");
      await user.click(save);

      expect((await screen.findByRole("alert")).textContent).toBe("The opening balance is locked.");
      expect(onRefresh).toHaveBeenCalledTimes(1);
      expect(onSaved).not.toHaveBeenCalled();
      expect(screen.getByRole("dialog")).toBeTruthy();
    });

    it("retries the PUT without resending the PATCH, with the same key for the same body", async () => {
      vi.mocked(updateAccount).mockResolvedValue(savedAccount({ name: "Main Savings", version: 4 }));
      vi.mocked(putOpeningBalance)
        .mockRejectedValueOnce(new TypeError("Failed to fetch"))
        .mockResolvedValueOnce(savedAccount({ name: "Main Savings", version: 5 }));
      const user = userEvent.setup();
      const { onSaved } = renderDialog();
      await waitForOpeningLoaded();

      const save = await rename(user, "Main Savings");
      await typeOpeningBalance(user, "5000");
      setOpeningDate("2026-04-01");
      await user.click(save);
      await screen.findByRole("alert");
      await user.click(save);

      await waitFor(() => expect(onSaved).toHaveBeenCalled());
      expect(updateAccount).toHaveBeenCalledTimes(1);
      expect(putOpeningBalance).toHaveBeenCalledTimes(2);
      const [firstCall, secondCall] = vi.mocked(putOpeningBalance).mock.calls;
      expect(secondCall?.[1]).toBe(4);
      expect(secondCall?.[3]).toBe(firstCall?.[3]);
    });

    it("uses a new idempotency key when the balance changed before the retry", async () => {
      vi.mocked(putOpeningBalance)
        .mockRejectedValueOnce(new TypeError("Failed to fetch"))
        .mockResolvedValueOnce(savedAccount({ version: 4 }));
      const user = userEvent.setup();
      const { onSaved } = renderDialog();
      await waitForOpeningLoaded();

      let save = await typeOpeningBalance(user, "5000");
      setOpeningDate("2026-04-01");
      await user.click(save);
      await screen.findByRole("alert");
      save = await typeOpeningBalance(user, "6000");
      await user.click(save);

      await waitFor(() => expect(onSaved).toHaveBeenCalled());
      const [firstCall, secondCall] = vi.mocked(putOpeningBalance).mock.calls;
      expect(secondCall?.[2]).toEqual({ opening_balance_minor: 600000, opening_date: "2026-04-01" });
      expect(secondCall?.[3]).not.toBe(firstCall?.[3]);
    });
  });

  it("says to reopen the account when the account is closed", async () => {
    vi.mocked(getOpeningBalance).mockResolvedValue(
      openingReply({ opening_balance_minor: 50000, editable: false, locked_reason: "ACCOUNT_CLOSED" }),
    );
    renderDialog();
    const dialog = screen.getByRole("dialog");

    expect(await within(dialog).findByText("Reopen this account to change its opening balance.")).toBeTruthy();
    expect(within(dialog).queryByLabelText("Opening balance")).toBeNull();
  });

  it("says imported statements set the balance when the reason is statements", async () => {
    vi.mocked(getOpeningBalance).mockResolvedValue(
      openingReply({ opening_balance_minor: 50000, editable: false, locked_reason: "STATEMENTS" }),
    );
    renderDialog();

    expect(await screen.findByText("Imported statements set this account's opening balance.")).toBeTruthy();
  });

  it("re-sends the loaded balance after a failed save, even when the typed value matches it", async () => {
    vi.mocked(getOpeningBalance).mockResolvedValue(openingReply({ opening_balance_minor: 50000, opening_date: "2026-04-01" }));
    vi.mocked(putOpeningBalance)
      .mockRejectedValueOnce(new TypeError("Failed to fetch"))
      .mockResolvedValueOnce(savedAccount({ version: 4 }));
    const user = userEvent.setup();
    const { onSaved } = renderDialog();
    await screen.findByDisplayValue("500.00");

    const save = await typeOpeningBalance(user, "600");
    await user.click(save);
    await screen.findByRole("alert");
    await typeOpeningBalance(user, "500");
    await user.click(save);

    await waitFor(() => expect(onSaved).toHaveBeenCalled());
    expect(putOpeningBalance).toHaveBeenCalledTimes(2);
    const [first, second] = vi.mocked(putOpeningBalance).mock.calls;
    expect(second?.[1]).toBe(3);
    expect(second?.[2]).toEqual({ opening_balance_minor: 50000, opening_date: "2026-04-01" });
    expect(second?.[3]).not.toBe(first?.[3]);
  });

  it("shows the changed-elsewhere message and refreshes when a retry with a new body hits a version conflict", async () => {
    vi.mocked(putOpeningBalance)
      .mockRejectedValueOnce(new TypeError("Failed to fetch"))
      .mockRejectedValueOnce(new ApiError(409, "VERSION_CONFLICT", "The account was changed by someone else."));
    const user = userEvent.setup();
    const { onSaved, onRefresh } = renderDialog();
    await waitForOpeningLoaded();

    const save = await typeOpeningBalance(user, "5000");
    setOpeningDate("2026-04-01");
    await user.click(save);
    await screen.findByRole("alert");
    await typeOpeningBalance(user, "6000");
    await user.click(save);

    expect((await screen.findByRole("alert")).textContent).toBe(CHANGED_ELSEWHERE);
    expect(onRefresh).toHaveBeenCalledTimes(1);
    expect(onSaved).not.toHaveBeenCalled();
    expect(putOpeningBalance).toHaveBeenNthCalledWith(
      2,
      "a1",
      3,
      { opening_balance_minor: 600000, opening_date: "2026-04-01" },
      expect.any(String),
    );
  });

  it("sends nothing when the loaded balance and details are untouched", async () => {
    vi.mocked(getOpeningBalance).mockResolvedValue(openingReply({ opening_balance_minor: 50000, opening_date: "2026-04-01" }));
    const account = savedAccount();
    const user = userEvent.setup();
    const { onSaved } = renderDialog(account);
    await screen.findByDisplayValue("500.00");

    await user.click(screen.getByRole("button", { name: "Save changes" }));

    expect(onSaved).toHaveBeenCalledWith(account);
    expect(updateAccount).not.toHaveBeenCalled();
    expect(putOpeningBalance).not.toHaveBeenCalled();
  });
});
