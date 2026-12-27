import { describe, expect, it } from "vitest";
import { AMOUNT_ERROR } from "./transactionForm";
import { minorToInput, validateRefund, type RefundDraft } from "./refundForm";
import { makeTransaction } from "./testFixtures";

const purchase = makeTransaction({ id: "tx-1", transaction_date: "2026-11-12", amount_minor: 45000 });

function draftWith(overrides: Partial<RefundDraft> = {}): RefundDraft {
  return { amount: "450", date: "2026-11-13", accountId: "acc-1", provisional: true, ...overrides };
}

describe("minorToInput", () => {
  it("drops the paise when the amount is whole rupees", () => {
    expect(minorToInput(45000)).toBe("450");
  });

  it("keeps two paise digits when there are paise", () => {
    expect(minorToInput(45050)).toBe("450.50");
    expect(minorToInput(45005)).toBe("450.05");
  });

  it("shows zero as 0 and a sub-rupee amount with its paise", () => {
    expect(minorToInput(0)).toBe("0");
    expect(minorToInput(7)).toBe("0.07");
  });
});

describe("validateRefund", () => {
  it("builds a refund body for a full refund with the original transaction id", () => {
    const result = validateRefund(draftWith(), purchase, 45000);

    expect(result.errors).toEqual({});
    expect(result.body).toEqual({
      kind: "refund",
      amount_minor: 45000,
      transaction_date: "2026-11-13",
      account_id: "acc-1",
      original_transaction_id: "tx-1",
      is_provisional: true,
    });
  });

  it("accepts a partial refund", () => {
    const result = validateRefund(draftWith({ amount: "120.50" }), purchase, 45000);

    expect(result.body?.amount_minor).toBe(12050);
  });

  it("rejects an amount above what can still be refunded", () => {
    const result = validateRefund(draftWith({ amount: "450.01" }), purchase, 45000);

    expect(result.errors.amount).toBe("Enter ₹450.00 or less.");
    expect(result.body).toBeNull();
  });

  it("rejects an amount that is not positive", () => {
    expect(validateRefund(draftWith({ amount: "0" }), purchase, 45000).errors.amount).toBe(AMOUNT_ERROR);
    expect(validateRefund(draftWith({ amount: "" }), purchase, 45000).errors.amount).toBe(AMOUNT_ERROR);
  });

  it("rejects a date before the purchase", () => {
    const result = validateRefund(draftWith({ date: "2026-11-11" }), purchase, 45000);

    expect(result.errors.date).toBe("Choose the purchase date or later.");
    expect(result.body).toBeNull();
  });

  it("accepts a refund dated on the purchase day", () => {
    const result = validateRefund(draftWith({ date: "2026-11-12" }), purchase, 45000);

    expect(result.errors.date).toBeUndefined();
  });

  it("rejects a malformed date", () => {
    expect(validateRefund(draftWith({ date: "13/11/2026" }), purchase, 45000).errors.date).toBe("Choose a date.");
  });

  it("rejects a refund with no account", () => {
    const result = validateRefund(draftWith({ accountId: "" }), purchase, 45000);

    expect(result.errors.accountId).toBe("Choose an account.");
    expect(result.body).toBeNull();
  });

  it("never includes a description in the body", () => {
    const result = validateRefund(draftWith(), purchase, 45000);

    expect(result.body).not.toHaveProperty("description");
  });
});
