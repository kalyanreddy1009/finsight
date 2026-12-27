import { render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { MemoryRouter } from "react-router-dom";
import { beforeAll, beforeEach, describe, expect, it, vi } from "vitest";
import { ApiError } from "../../api/client";
import * as transactionsApi from "../../api/transactions";
import * as splitsApi from "../../api/splits";
import type { Split } from "../../api/splits";
import { TransactionDetailDialog } from "./TransactionDetailDialog";
import { installDialogStub } from "./testDialog";
import { makeAccount, makeCategory, makeTransaction } from "./testFixtures";

vi.mock("../../api/transactions", () => ({
  getTransaction: vi.fn(),
  patchTransaction: vi.fn(),
  reverseTransaction: vi.fn(),
  getTransactionStatement: vi.fn(),
  getRefundSummary: vi.fn(),
  createTransaction: vi.fn(),
}));

vi.mock("../../api/splits", () => ({
  listTransactionSplits: vi.fn(),
}));

const patchTransaction = vi.mocked(transactionsApi.patchTransaction);
const getTransaction = vi.mocked(transactionsApi.getTransaction);
const reverseTransaction = vi.mocked(transactionsApi.reverseTransaction);
const listTransactionSplits = vi.mocked(splitsApi.listTransactionSplits);
const getTransactionStatement = vi.mocked(transactionsApi.getTransactionStatement);
const getRefundSummary = vi.mocked(transactionsApi.getRefundSummary);
const categories = [makeCategory({ id: "cat-food", name: "Food" }), makeCategory({ id: "cat-fuel", name: "Fuel" })];
const accounts = [makeAccount({ id: "acc-1", name: "HDFC Savings" })];
const CONFLICT_TEXT = "This transaction changed elsewhere. Reload to see the latest.";
const PEOPLE_ERROR_TEXT = "Could not load who you split with. Check your connection and try again.";
const REPAID_NOTE = "People who have paid you back can't be removed.";

// A split expense of ₹1,000 with Asha (₹300) and Ravi (₹200).
const SPLIT_TOTAL = 100000;
const splitExpense = makeTransaction({
  entry_type: "SPLIT_EXPENSE",
  amount_minor: SPLIT_TOTAL,
  user_share_minor: 50000,
});

function makeSplit(overrides: Partial<Split>): Split {
  return {
    id: "s-1",
    transaction_id: "tx-1",
    counterparty_name: "Asha",
    counterparty_vpa: null,
    owed_amount_minor: 30000,
    settled_amount_minor: 0,
    outstanding_minor: 30000,
    status: "OPEN",
    settlement_transaction_id: null,
    created_at: "2026-11-12T10:00:00Z",
    transaction_date: "2026-11-12",
    description: null,
    ...overrides,
  };
}

const asha = makeSplit({ id: "s-1", counterparty_name: "Asha", owed_amount_minor: 30000, outstanding_minor: 30000 });
const ravi = makeSplit({ id: "s-2", counterparty_name: "Ravi", owed_amount_minor: 20000, outstanding_minor: 20000 });

function renderDetail(transaction = makeTransaction()) {
  const handlers = { onClose: vi.fn(), onSaved: vi.fn(), onReversed: vi.fn(), onRefunded: vi.fn() };
  render(<TransactionDetailDialog transaction={transaction} categories={categories} accounts={accounts} {...handlers} />, {
    wrapper: MemoryRouter,
  });
  return handlers;
}

describe("TransactionDetailDialog", () => {
  beforeAll(() => {
    installDialogStub();
  });

  beforeEach(() => {
    patchTransaction.mockReset();
    getTransaction.mockReset();
    reverseTransaction.mockReset();
    listTransactionSplits.mockReset();
    getTransactionStatement.mockReset();
    getTransactionStatement.mockResolvedValue(null);
    getRefundSummary.mockReset();
    getRefundSummary.mockResolvedValue({ refunded_minor: 0, refundable_minor: 45000 });
  });

  it("offers a refund section for an expense", async () => {
    renderDetail();

    expect(await screen.findByRole("button", { name: "Record refund" })).toBeTruthy();
    expect(getRefundSummary).toHaveBeenCalledWith("tx-1");
  });

  it("shows no refund section for income", () => {
    renderDetail(makeTransaction({ transaction_type: "INCOME", direction: "CREDIT" }));

    expect(screen.queryByRole("button", { name: "Record refund" })).toBeNull();
    expect(getRefundSummary).not.toHaveBeenCalled();
  });

  it("shows no refund section for a reversed expense", () => {
    renderDetail(makeTransaction({ review_status: "SUPERSEDED" }));

    expect(screen.queryByRole("button", { name: "Record refund" })).toBeNull();
    expect(getRefundSummary).not.toHaveBeenCalled();
  });

  it("adds a Statement fact that closes the dialog when the transaction came from one", async () => {
    const user = userEvent.setup();
    getTransactionStatement.mockResolvedValue({
      id: "st-1",
      original_filename: "may.pdf",
      statement_start_date: "2026-05-01",
      statement_end_date: "2026-05-31",
    });
    const { onClose } = renderDetail();

    const link = await screen.findByRole("link", { name: "From may.pdf" });
    expect(link.getAttribute("href")).toBe("/accounts?statement=st-1");
    await user.click(link);

    expect(onClose).toHaveBeenCalled();
  });

  it("saves changed notes with the row's version and reports the updated row", async () => {
    const user = userEvent.setup();
    const updated = makeTransaction({ version: 4, notes: "Team lunch" });
    patchTransaction.mockResolvedValue(updated);
    const { onSaved } = renderDetail();

    await user.type(screen.getByLabelText("Notes"), "Team lunch");
    await user.click(screen.getByRole("button", { name: "Save changes" }));

    await waitFor(() => expect(onSaved).toHaveBeenCalledWith(updated));
    expect(patchTransaction).toHaveBeenCalledWith("tx-1", 3, { notes: "Team lunch" });
  });

  it("keeps Save changes disabled until something changes", () => {
    renderDetail();

    expect((screen.getByRole("button", { name: "Save changes" }) as HTMLButtonElement).disabled).toBe(true);
  });

  it("shows the conflict message on 409 and Reload refetches the row", async () => {
    const user = userEvent.setup();
    patchTransaction.mockRejectedValue(new ApiError(409, "VERSION_CONFLICT", "The transaction was changed by someone else."));
    const fresh = makeTransaction({ version: 5 });
    getTransaction.mockResolvedValue(fresh);
    const { onSaved } = renderDetail();

    await user.selectOptions(screen.getByLabelText("Category"), "cat-fuel");
    await user.click(screen.getByRole("button", { name: "Save changes" }));

    expect(await screen.findByText(CONFLICT_TEXT)).toBeTruthy();
    await user.click(screen.getByRole("button", { name: "Reload" }));

    await waitFor(() => expect(onSaved).toHaveBeenCalledWith(fresh));
    expect(getTransaction).toHaveBeenCalledWith("tx-1");
  });

  it("asks for confirmation before reversing", async () => {
    const user = userEvent.setup();
    reverseTransaction.mockResolvedValue(makeTransaction({ id: "rev-1" }));
    const { onReversed } = renderDetail();

    await user.click(screen.getByRole("button", { name: "Reverse transaction" }));

    expect(screen.getByText("Reverse this transaction? This posts an opposite entry and cannot be undone.")).toBeTruthy();
    expect(reverseTransaction).not.toHaveBeenCalled();

    await user.click(screen.getByRole("button", { name: "Post reversal" }));

    await waitFor(() => expect(onReversed).toHaveBeenCalledTimes(1));
    expect(reverseTransaction).toHaveBeenCalledWith("tx-1", expect.any(String));
  });

  it("does not reverse when the user keeps the transaction", async () => {
    const user = userEvent.setup();
    renderDetail();

    await user.click(screen.getByRole("button", { name: "Reverse transaction" }));
    await user.click(screen.getByRole("button", { name: "Keep transaction" }));

    expect(reverseTransaction).not.toHaveBeenCalled();
    expect(screen.getByRole("button", { name: "Reverse transaction" })).toBeTruthy();
  });

  it("hides edit and reverse for a reversed row", () => {
    renderDetail(makeTransaction({ review_status: "SUPERSEDED" }));

    expect(screen.queryByRole("button", { name: "Save changes" })).toBeNull();
    expect(screen.queryByRole("button", { name: "Reverse transaction" })).toBeNull();
    expect(screen.getByText("This transaction was reversed, so it can no longer be changed.")).toBeTruthy();
  });

  describe("people in a split", () => {
    it("loads and shows the people of a split expense", async () => {
      listTransactionSplits.mockResolvedValue([asha, ravi]);
      renderDetail(splitExpense);

      expect(await screen.findByDisplayValue("Asha")).toBeTruthy();
      expect(screen.getByDisplayValue("300.00")).toBeTruthy();
      expect(screen.getByDisplayValue("Ravi")).toBeTruthy();
      expect(listTransactionSplits).toHaveBeenCalledWith("tx-1");
    });

    it("shows a loading status while the people load", () => {
      listTransactionSplits.mockReturnValue(new Promise(() => {}));
      renderDetail(splitExpense);

      expect(screen.getByRole("status").textContent).toBe("Loading who you split with…");
    });

    it("changes one amount and sends the full list with ids and the row version", async () => {
      const user = userEvent.setup();
      listTransactionSplits.mockResolvedValue([asha, ravi]);
      patchTransaction.mockResolvedValue(splitExpense);
      renderDetail(splitExpense);

      const owed = await screen.findByLabelText("Person 1 owes (₹)");
      await user.clear(owed);
      await user.type(owed, "250");
      await user.click(screen.getByRole("button", { name: "Save changes" }));

      await waitFor(() => expect(patchTransaction).toHaveBeenCalledTimes(1));
      expect(patchTransaction).toHaveBeenCalledWith("tx-1", 3, {
        splits: [
          { id: "s-1", counterparty_name: "Asha", owed_amount_minor: 25000 },
          { id: "s-2", counterparty_name: "Ravi", owed_amount_minor: 20000 },
        ],
      });
    });

    it("adds a person to an unsplit expense without loading the people", async () => {
      const user = userEvent.setup();
      patchTransaction.mockResolvedValue(makeTransaction());
      renderDetail();

      await user.click(screen.getByRole("button", { name: "Add person" }));
      await user.type(screen.getByLabelText("Person 1 name"), "Ravi");
      await user.type(screen.getByLabelText("Person 1 owes (₹)"), "50");
      await user.click(screen.getByRole("button", { name: "Save changes" }));

      await waitFor(() => expect(patchTransaction).toHaveBeenCalledTimes(1));
      expect(listTransactionSplits).not.toHaveBeenCalled();
      expect(patchTransaction).toHaveBeenCalledWith("tx-1", 3, {
        splits: [{ counterparty_name: "Ravi", owed_amount_minor: 5000 }],
      });
    });

    it("removes a person and sends the rest of the list", async () => {
      const user = userEvent.setup();
      listTransactionSplits.mockResolvedValue([asha, ravi]);
      patchTransaction.mockResolvedValue(splitExpense);
      renderDetail(splitExpense);

      await user.click(await screen.findByRole("button", { name: "Remove person 1" }));
      await user.click(screen.getByRole("button", { name: "Save changes" }));

      await waitFor(() => expect(patchTransaction).toHaveBeenCalledTimes(1));
      expect(patchTransaction).toHaveBeenCalledWith("tx-1", 3, {
        splits: [{ id: "s-2", counterparty_name: "Ravi", owed_amount_minor: 20000 }],
      });
    });

    it("moves focus to Add person after a person is removed", async () => {
      const user = userEvent.setup();
      listTransactionSplits.mockResolvedValue([asha, ravi]);
      renderDetail(splitExpense);

      await user.click(await screen.findByRole("button", { name: "Remove person 2" }));

      expect(document.activeElement).toBe(screen.getByRole("button", { name: "Add person" }));
    });

    it("hides Remove for a person who has repaid, shows the paid-back amount and the reason", async () => {
      listTransactionSplits.mockResolvedValue([
        makeSplit({ id: "s-1", counterparty_name: "Asha", owed_amount_minor: 30000, settled_amount_minor: 15000 }),
        ravi,
      ]);
      renderDetail(splitExpense);

      expect(await screen.findByText("Paid back ₹150.00")).toBeTruthy();
      expect(screen.queryByRole("button", { name: "Remove person 1" })).toBeNull();
      expect(screen.getByRole("button", { name: "Remove person 2" })).toBeTruthy();
      expect(screen.getByText(REPAID_NOTE)).toBeTruthy();
    });

    it("shows the error and sends nothing when an amount drops below what was repaid", async () => {
      const user = userEvent.setup();
      listTransactionSplits.mockResolvedValue([
        makeSplit({ id: "s-1", counterparty_name: "Asha", owed_amount_minor: 30000, settled_amount_minor: 15000 }),
      ]);
      renderDetail(splitExpense);

      const owed = await screen.findByLabelText("Person 1 owes (₹)");
      await user.clear(owed);
      await user.type(owed, "100");
      await user.click(screen.getByRole("button", { name: "Save changes" }));

      expect(await screen.findByText("Asha has already paid back ₹150.00. Enter that amount or more.")).toBeTruthy();
      expect(patchTransaction).not.toHaveBeenCalled();
    });

    it("shows the error and sends nothing when the people owe more than the total", async () => {
      const user = userEvent.setup();
      listTransactionSplits.mockResolvedValue([asha, ravi]);
      renderDetail(splitExpense);

      const owed = await screen.findByLabelText("Person 1 owes (₹)");
      await user.clear(owed);
      await user.type(owed, "1200");
      await user.click(screen.getByRole("button", { name: "Save changes" }));

      expect(
        await screen.findByText("Friends' shares add up to more than the total. Reduce them by ₹400.00."),
      ).toBeTruthy();
      expect(patchTransaction).not.toHaveBeenCalled();
    });

    it("saves notes without sending splits when the people failed to load", async () => {
      const user = userEvent.setup();
      listTransactionSplits.mockRejectedValue(new Error("offline"));
      patchTransaction.mockResolvedValue(splitExpense);
      renderDetail(splitExpense);

      expect(await screen.findByText(PEOPLE_ERROR_TEXT)).toBeTruthy();
      await user.type(screen.getByLabelText("Notes"), "Dinner");
      await user.click(screen.getByRole("button", { name: "Save changes" }));

      await waitFor(() => expect(patchTransaction).toHaveBeenCalledTimes(1));
      expect(patchTransaction).toHaveBeenCalledWith("tx-1", 3, { notes: "Dinner" });
    });

    it("retries loading the people after a failure", async () => {
      const user = userEvent.setup();
      listTransactionSplits.mockRejectedValueOnce(new Error("offline")).mockResolvedValueOnce([asha]);
      renderDetail(splitExpense);

      await user.click(await screen.findByRole("button", { name: "Try again" }));

      expect(await screen.findByDisplayValue("Asha")).toBeTruthy();
      expect(listTransactionSplits).toHaveBeenCalledTimes(2);
    });

    it("shows the UPI ID of a saved person as a hint on the name", async () => {
      listTransactionSplits.mockResolvedValue([makeSplit({ id: "s-1", counterparty_name: "Asha", counterparty_vpa: "asha@upi" })]);
      renderDetail(splitExpense);

      const name = await screen.findByLabelText("Person 1 name");
      expect(name.getAttribute("aria-describedby")).toContain("tx-split-name-s-1-hint");
      expect(screen.getByText("UPI ID: asha@upi")).toBeTruthy();
    });

    it("disables Add person at 20 people", async () => {
      const twenty = Array.from({ length: 20 }, (_, index) => makeSplit({ id: `s-${index}`, counterparty_name: `P${index}`, owed_amount_minor: 100 }));
      listTransactionSplits.mockResolvedValue(twenty);
      renderDetail(splitExpense);

      await screen.findByDisplayValue("P0");
      expect((screen.getByRole("button", { name: "Add person" }) as HTMLButtonElement).disabled).toBe(true);
    });

    it("reloads the people when the server rejects a split save, and shows the refreshed people", async () => {
      const user = userEvent.setup();
      const repaidAsha = makeSplit({ id: "s-1", counterparty_name: "Asha", owed_amount_minor: 30000, settled_amount_minor: 15000 });
      listTransactionSplits.mockResolvedValueOnce([asha, ravi]).mockResolvedValueOnce([repaidAsha]);
      patchTransaction.mockRejectedValue(
        new ApiError(422, "VALIDATION_ERROR", "Someone who has already paid you back cannot be removed."),
      );
      renderDetail(splitExpense);

      await user.click(await screen.findByRole("button", { name: "Remove person 1" }));
      await user.type(screen.getByLabelText("Notes"), "Dinner");
      await user.click(screen.getByRole("button", { name: "Save changes" }));

      expect(await screen.findByText("Paid back ₹150.00")).toBeTruthy();
      expect(screen.getByText("Someone who has already paid you back cannot be removed.")).toBeTruthy();
      expect(screen.queryByRole("button", { name: "Remove person 1" })).toBeNull();
      expect(screen.queryByDisplayValue("Ravi")).toBeNull();
      expect((screen.getByLabelText("Notes") as HTMLTextAreaElement).value).toBe("Dinner");
      expect(listTransactionSplits).toHaveBeenCalledTimes(2);
    });

    it("keeps the typed people when the server refuses to split an expense that was not split", async () => {
      const user = userEvent.setup();
      patchTransaction.mockRejectedValue(
        new ApiError(422, "VALIDATION_ERROR", "Reverse the refunds of this transaction first."),
      );
      renderDetail();

      await user.click(screen.getByRole("button", { name: "Add person" }));
      await user.type(screen.getByLabelText("Person 1 name"), "Ravi");
      await user.type(screen.getByLabelText("Person 1 owes (₹)"), "50");
      await user.click(screen.getByRole("button", { name: "Save changes" }));

      expect(await screen.findByText("Reverse the refunds of this transaction first.")).toBeTruthy();
      expect(screen.getByDisplayValue("Ravi")).toBeTruthy();
      expect(listTransactionSplits).not.toHaveBeenCalled();
    });

    it("shows any other server rejection of a split save and keeps the other edits", async () => {
      const user = userEvent.setup();
      listTransactionSplits.mockResolvedValue([asha, ravi]);
      patchTransaction.mockRejectedValue(new ApiError(400, "BAD_REQUEST", "This split cannot be saved as entered."));
      renderDetail(splitExpense);

      const owed = await screen.findByLabelText("Person 1 owes (₹)");
      await user.clear(owed);
      await user.type(owed, "250");
      await user.type(screen.getByLabelText("Notes"), "Dinner");
      await user.click(screen.getByRole("button", { name: "Save changes" }));

      expect(await screen.findByText("This split cannot be saved as entered.")).toBeTruthy();
      expect((screen.getByLabelText("Person 1 owes (₹)") as HTMLInputElement).value).toBe("250");
      expect((screen.getByLabelText("Notes") as HTMLTextAreaElement).value).toBe("Dinner");
      expect(listTransactionSplits).toHaveBeenCalledTimes(1);
    });

    it("moves focus to Add person after a removal from a list of 20", async () => {
      const user = userEvent.setup();
      const twenty = Array.from({ length: 20 }, (_, index) =>
        makeSplit({ id: `s-${index}`, counterparty_name: `P${index}`, owed_amount_minor: 100 }),
      );
      listTransactionSplits.mockResolvedValue(twenty);
      renderDetail(splitExpense);

      await user.click(await screen.findByRole("button", { name: "Remove person 1" }));

      expect(document.activeElement).toBe(screen.getByRole("button", { name: "Add person" }));
    });

    it("focuses the offending name, marks it invalid and shows the message once, again on each Save", async () => {
      const user = userEvent.setup();
      listTransactionSplits.mockResolvedValue([asha]);
      renderDetail(splitExpense);

      const name = await screen.findByLabelText("Person 1 name");
      await user.clear(name);
      await user.click(screen.getByRole("button", { name: "Save changes" }));

      expect(document.activeElement).toBe(name);
      expect(name.getAttribute("aria-invalid")).toBe("true");
      expect(screen.getAllByText("Enter a name for each person you split with.")).toHaveLength(1);

      await user.click(screen.getByLabelText("Notes"));
      await user.click(screen.getByRole("button", { name: "Save changes" }));

      expect(document.activeElement).toBe(name);
      expect(patchTransaction).not.toHaveBeenCalled();
    });

    it("scrolls a total problem into view and shows it once", async () => {
      const user = userEvent.setup();
      const scroll = vi.fn();
      Object.defineProperty(HTMLElement.prototype, "scrollIntoView", { configurable: true, value: scroll });
      try {
        listTransactionSplits.mockResolvedValue([asha, ravi]);
        renderDetail(splitExpense);

        const owed = await screen.findByLabelText("Person 1 owes (₹)");
        await user.clear(owed);
        await user.type(owed, "1200");
        await user.click(screen.getByRole("button", { name: "Save changes" }));

        const message = "Friends' shares add up to more than the total. Reduce them by ₹400.00.";
        expect(await screen.findAllByText(message)).toHaveLength(1);
        expect(scroll).toHaveBeenCalledWith({ block: "nearest" });
        expect(patchTransaction).not.toHaveBeenCalled();
      } finally {
        Reflect.deleteProperty(HTMLElement.prototype, "scrollIntoView");
      }
    });

    it("hides the UPI ID once the name changes and shows it again when the old name is typed back", async () => {
      const user = userEvent.setup();
      listTransactionSplits.mockResolvedValue([makeSplit({ id: "s-1", counterparty_name: "Asha", counterparty_vpa: "asha@upi" })]);
      renderDetail(splitExpense);

      const name = await screen.findByLabelText("Person 1 name");
      expect(screen.getByText("UPI ID: asha@upi")).toBeTruthy();

      await user.type(name, " K");
      expect(screen.queryByText("UPI ID: asha@upi")).toBeNull();

      await user.type(name, "{backspace}{backspace}");
      expect(screen.getByText("UPI ID: asha@upi")).toBeTruthy();
    });

    it("has no split section for income or transfers", () => {
      renderDetail(makeTransaction({ transaction_type: "INCOME", direction: "CREDIT" }));

      expect(screen.queryByText("Split with friends")).toBeNull();
      expect(listTransactionSplits).not.toHaveBeenCalled();
    });
  });
});
