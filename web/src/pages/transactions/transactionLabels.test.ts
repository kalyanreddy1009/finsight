import { describe, expect, it } from "vitest";
import { makeTransaction } from "./testFixtures";
import { otherAccountName, transactionTypeLabel } from "./transactionLabels";

describe("transactionTypeLabel", () => {
  it("names known ledger types in words", () => {
    expect(transactionTypeLabel("EXPENSE")).toBe("Expense");
    expect(transactionTypeLabel("CARD_SETTLEMENT")).toBe("Card payment");
  });

  it("falls back to sentence case for unknown types", () => {
    expect(transactionTypeLabel("SPLIT_SETTLEMENT")).toBe("Split settlement");
    expect(transactionTypeLabel("")).toBe("Other");
  });
});

describe("otherAccountName", () => {
  it("is hidden for expenses and income, whose counterparty is the category", () => {
    expect(otherAccountName(makeTransaction({ transaction_type: "EXPENSE" }))).toBeNull();
    expect(otherAccountName(makeTransaction({ transaction_type: "INCOME" }))).toBeNull();
  });

  it("names the other account for transfers", () => {
    const transfer = makeTransaction({ transaction_type: "TRANSFER", counterparty_account_name: "ICICI Savings" });
    expect(otherAccountName(transfer)).toBe("ICICI Savings");
  });
});
