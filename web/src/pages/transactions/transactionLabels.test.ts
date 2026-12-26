import { describe, expect, it } from "vitest";
import { makeTransaction } from "./testFixtures";
import { otherAccountName, transactionTypeLabel, transferRoute, uncategorisedLabel } from "./transactionLabels";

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

describe("transferRoute", () => {
  it("names the money-out account first on a debit", () => {
    const debit = makeTransaction({
      transaction_type: "TRANSFER",
      category_name: null,
      direction: "DEBIT",
      account_name: "Salary account",
      counterparty_account_name: "Everyday card",
    });
    expect(transferRoute(debit)).toBe("Salary account to Everyday card");
  });

  it("names the counterparty first on a credit", () => {
    const credit = makeTransaction({
      transaction_type: "CARD_SETTLEMENT",
      category_name: null,
      direction: "CREDIT",
      account_name: "Everyday card",
      counterparty_account_name: "Salary account",
    });
    expect(transferRoute(credit)).toBe("Salary account to Everyday card");
  });

  it("is null when the entry has a category or is not a transfer", () => {
    expect(transferRoute(makeTransaction({ transaction_type: "TRANSFER", category_name: "Savings" }))).toBeNull();
    expect(transferRoute(makeTransaction({ transaction_type: "EXPENSE", category_name: null }))).toBeNull();
  });
});

describe("entries the ledger stores as transfers against an internal account", () => {
  it.each([
    ["OPENING_BALANCE", "Opening Equity", "Opening balance"],
    ["REIMBURSEMENT_SETTLEMENT", "Pending Reimbursements", "Repayment"],
  ])("labels %s without naming the internal account", (entryType, internal, label) => {
    const entry = makeTransaction({
      transaction_type: "TRANSFER",
      entry_type: entryType,
      category_name: null,
      counterparty_account_name: internal,
    });
    expect(transferRoute(entry)).toBeNull();
    expect(uncategorisedLabel(entry)).toBe(label);
  });

  it("calls any other entry without a category No category", () => {
    expect(uncategorisedLabel(makeTransaction({ entry_type: "EXPENSE", category_name: null }))).toBe("No category");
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
