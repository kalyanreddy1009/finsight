import { act, render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it, vi, beforeEach } from "vitest";
import { ApiError } from "../../api/client";
import { createTransaction, getRefundSummary } from "../../api/transactions";
import { RefundSection } from "./RefundSection";
import { toIsoDate } from "./transactionForm";
import { makeAccount, makeTransaction } from "./testFixtures";

vi.mock("../../api/transactions", () => ({
  createTransaction: vi.fn(),
  getRefundSummary: vi.fn(),
}));

const getSummary = vi.mocked(getRefundSummary);
const createRefund = vi.mocked(createTransaction);

const bank = makeAccount({ id: "acc-1", name: "HDFC Savings", account_subtype: "BANK_SAVINGS" });
const wallet = makeAccount({ id: "acc-cash", name: "Wallet", account_subtype: "CASH" });
const closedBank = makeAccount({ id: "acc-old", name: "Old account", is_active: false });
const accounts = [bank, wallet, closedBank];

const expense = makeTransaction({ id: "tx-1", account_id: "acc-1", transaction_date: "2026-11-12", amount_minor: 45000 });

function renderSection(transaction = expense, onRefunded = vi.fn()) {
  render(<RefundSection transaction={transaction} accounts={accounts} onRefunded={onRefunded} />);
  return { onRefunded };
}

async function openForm(user: ReturnType<typeof userEvent.setup>) {
  await user.click(await screen.findByRole("button", { name: "Record refund" }));
  return screen.getByRole("form", { name: "Record refund" });
}

describe("RefundSection", () => {
  beforeEach(() => {
    getSummary.mockReset();
    createRefund.mockReset();
    getSummary.mockResolvedValue({ refunded_minor: 0, refundable_minor: 45000 });
  });

  it("opens with the refundable amount, today's date, the expense account and the switch on", async () => {
    const user = userEvent.setup();
    renderSection();

    await openForm(user);

    expect((screen.getByLabelText("Refund amount (₹)") as HTMLInputElement).value).toBe("450");
    expect(screen.getByText("Up to ₹450.00.")).toBeTruthy();
    expect((screen.getByLabelText("Date received") as HTMLInputElement).value).toBe(toIsoDate(new Date()));
    expect((screen.getByLabelText("Refunded to") as HTMLSelectElement).value).toBe("acc-1");
    expect((screen.getByRole("switch") as HTMLInputElement).checked).toBe(true);
    expect(document.activeElement).toBe(screen.getByLabelText("Refund amount (₹)"));
  });

  it("starts on the purchase date when it is later than today", async () => {
    const user = userEvent.setup();
    renderSection(makeTransaction({ id: "tx-1", account_id: "acc-1", transaction_date: "2099-01-05" }));

    await openForm(user);

    expect((screen.getByLabelText("Date received") as HTMLInputElement).value).toBe("2099-01-05");
  });

  it("leaves the account empty when the expense account is no longer active", async () => {
    const user = userEvent.setup();
    renderSection(makeTransaction({ id: "tx-1", account_id: "acc-old" }));

    await openForm(user);

    expect((screen.getByLabelText("Refunded to") as HTMLSelectElement).value).toBe("");
  });

  it("sends the refund body with an idempotency key and no description", async () => {
    const user = userEvent.setup();
    createRefund.mockResolvedValue(makeTransaction({ id: "ref-1" }));
    const { onRefunded } = renderSection();

    await openForm(user);
    await user.click(screen.getByRole("button", { name: "Save refund" }));

    await waitFor(() => expect(onRefunded).toHaveBeenCalledTimes(1));
    expect(createRefund).toHaveBeenCalledWith(
      {
        kind: "refund",
        amount_minor: 45000,
        transaction_date: toIsoDate(new Date()),
        account_id: "acc-1",
        original_transaction_id: "tx-1",
        is_provisional: true,
      },
      expect.any(String),
    );
  });

  it("sends is_provisional false and hides the switch for a cash account", async () => {
    const user = userEvent.setup();
    createRefund.mockResolvedValue(makeTransaction({ id: "ref-1" }));
    renderSection();

    await openForm(user);
    await user.selectOptions(screen.getByLabelText("Refunded to"), "acc-cash");

    expect(screen.queryByRole("switch")).toBeNull();

    await user.click(screen.getByRole("button", { name: "Save refund" }));

    await waitFor(() => expect(createRefund).toHaveBeenCalledTimes(1));
    expect(createRefund.mock.calls[0]?.[0]).toMatchObject({ account_id: "acc-cash", is_provisional: false });
  });

  it("posts once when Save refund is clicked twice while the request is in flight", async () => {
    const user = userEvent.setup();
    createRefund.mockReturnValue(new Promise(() => {}));
    renderSection();

    await openForm(user);
    await user.click(screen.getByRole("button", { name: "Save refund" }));
    const busy = screen.getByRole("button", { name: "Saving…" });
    await user.click(busy);

    expect(busy.hasAttribute("disabled")).toBe(false);
    expect(busy.getAttribute("aria-disabled")).toBe("true");
    expect(createRefund).toHaveBeenCalledTimes(1);
  });

  it("keeps the message and shows the new limit when another refund was recorded meanwhile", async () => {
    getSummary
      .mockResolvedValueOnce({ refunded_minor: 0, refundable_minor: 45000 })
      .mockResolvedValue({ refunded_minor: 30000, refundable_minor: 15000 });
    createRefund.mockRejectedValue(new ApiError(422, "VALIDATION_ERROR", "Refund exceeds the refundable amount."));
    const user = userEvent.setup();
    renderSection();
    await openForm(user);

    await user.click(screen.getByRole("button", { name: "Save refund" }));

    expect(await screen.findByText("Up to ₹150.00.")).toBeTruthy();
    expect(screen.getByText("Refund exceeds the refundable amount.")).toBeTruthy();
    expect(screen.getByText(/Refunded so far/)).toBeTruthy();
  });

  it("keeps the message when another refund meanwhile left nothing to refund", async () => {
    getSummary
      .mockResolvedValueOnce({ refunded_minor: 0, refundable_minor: 45000 })
      .mockResolvedValue({ refunded_minor: 45000, refundable_minor: 0 });
    createRefund.mockRejectedValue(new ApiError(422, "VALIDATION_ERROR", "Refund exceeds the refundable amount."));
    const user = userEvent.setup();
    renderSection();
    await openForm(user);

    await user.click(screen.getByRole("button", { name: "Save refund" }));

    expect(await screen.findByText(/Refunded so far/)).toBeTruthy();
    expect(screen.getByText("Refund exceeds the refundable amount.")).toBeTruthy();
    expect(screen.queryByRole("button", { name: "Save refund" })).toBeNull();
  });

  it("shows the failure and a retry reuses the same idempotency key", async () => {
    const user = userEvent.setup();
    createRefund
      .mockRejectedValueOnce(new ApiError(503, "NETWORK_ERROR", "The refund could not be saved. Try again."))
      .mockResolvedValueOnce(makeTransaction({ id: "ref-1" }));
    const { onRefunded } = renderSection();

    await openForm(user);
    await user.click(screen.getByRole("button", { name: "Save refund" }));

    expect(await screen.findByRole("alert")).toBeTruthy();
    expect(screen.getByText("The refund could not be saved. Try again.")).toBeTruthy();
    expect(onRefunded).not.toHaveBeenCalled();

    await user.click(screen.getByRole("button", { name: "Save refund" }));

    await waitFor(() => expect(onRefunded).toHaveBeenCalledTimes(1));
    expect(createRefund).toHaveBeenCalledTimes(2);
    expect(createRefund.mock.calls[1]?.[1]).toBe(createRefund.mock.calls[0]?.[1]);
  });

  it("shows the refunded line and no Record refund button when nothing more can be refunded", async () => {
    getSummary.mockResolvedValue({ refunded_minor: 45000, refundable_minor: 0 });
    renderSection();

    expect(await screen.findByText(/Refunded so far/)).toBeTruthy();
    expect(screen.getByText(/Refunded so far/).textContent).toBe("Refunded so far: ₹450.00");
    expect(screen.queryByRole("button", { name: "Record refund" })).toBeNull();
  });

  it("shows nothing when there is no refund and nothing refundable", async () => {
    getSummary.mockResolvedValue({ refunded_minor: 0, refundable_minor: 0 });
    const { container } = render(<RefundSection transaction={expense} accounts={accounts} onRefunded={vi.fn()} />);

    await act(async () => {});

    expect(getSummary).toHaveBeenCalledTimes(1);
    expect(container.textContent).toBe("");
    expect(screen.queryByRole("button", { name: "Record refund" })).toBeNull();
  });

  it("shows the refunded so far line above the form when part is refunded", async () => {
    const user = userEvent.setup();
    getSummary.mockResolvedValue({ refunded_minor: 10000, refundable_minor: 35000 });
    renderSection();

    await openForm(user);

    expect(screen.getByText(/Refunded so far/).textContent).toBe("Refunded so far: ₹100.00");
    expect((screen.getByLabelText("Refund amount (₹)") as HTMLInputElement).value).toBe("350");
  });

  it("shows a load error and Try again loads the summary", async () => {
    const user = userEvent.setup();
    getSummary.mockRejectedValueOnce(new Error("offline")).mockResolvedValueOnce({ refunded_minor: 0, refundable_minor: 45000 });
    renderSection();

    expect(await screen.findByText("Refund details could not be loaded.")).toBeTruthy();

    await user.click(screen.getByRole("button", { name: "Try again" }));

    expect(await screen.findByRole("button", { name: "Record refund" })).toBeTruthy();
    expect(getSummary).toHaveBeenCalledTimes(2);
  });

  it("states the share hint for a split expense", async () => {
    const user = userEvent.setup();
    getSummary.mockResolvedValue({ refunded_minor: 0, refundable_minor: 50000 });
    renderSection(makeTransaction({ id: "tx-1", entry_type: "SPLIT_EXPENSE", amount_minor: 100000, user_share_minor: 50000 }));

    await openForm(user);

    expect(screen.getByText("Up to ₹500.00. That is your share.")).toBeTruthy();
  });

  it("returns focus to Record refund when the form is cancelled", async () => {
    const user = userEvent.setup();
    renderSection();

    await openForm(user);
    await user.click(screen.getByRole("button", { name: "Cancel" }));

    expect(screen.queryByRole("form", { name: "Record refund" })).toBeNull();
    expect(document.activeElement).toBe(screen.getByRole("button", { name: "Record refund" }));
  });
});
