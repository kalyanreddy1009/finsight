import { describe, expect, it } from "vitest";
import type { Account } from "../../api/types";
import { activeAccounts, assetAccounts, closedAccounts, editableSubtypeOptions, groupAccounts, isBankSubtype } from "./accountOptions";

function account(overrides: Partial<Account>): Account {
  return {
    id: "a1",
    name: "HDFC Savings",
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
    is_active: true,
    version: 1,
    created_at: "2026-01-01T00:00:00.000Z",
    updated_at: "2026-01-01T00:00:00.000Z",
    ...overrides,
  } as Account;
}

describe("account picker filters", () => {
  const open = account({ id: "open" });
  const closedBank = account({ id: "closed-bank", is_active: false });
  const closedCard = account({
    id: "closed-card",
    account_class: "LIABILITY",
    account_subtype: "CREDIT_CARD",
    is_active: false,
  });

  it("activeAccounts drops closed accounts of every class", () => {
    expect(activeAccounts([open, closedBank, closedCard])).toEqual([open]);
  });

  it("assetAccounts used for the bank pickers never offers a closed bank account", () => {
    expect(assetAccounts(activeAccounts([open, closedBank, closedCard]))).toEqual([open]);
  });
});

describe("account groups", () => {
  const open = account({ id: "open", name: "HDFC Savings" });
  const zeta = account({ id: "z", name: "Zeta Wallet", account_subtype: "WALLET", is_active: false });
  const bravo = account({ id: "b", name: "Bravo Cash", account_subtype: "CASH", is_active: false });

  it("groupAccounts leaves closed accounts out of every group", () => {
    expect(groupAccounts([open, zeta, bravo]).flatMap((group) => group.accounts)).toEqual([open]);
  });

  it("closedAccounts lists closed accounts by name and leaves the input order alone", () => {
    const input = [zeta, open, bravo];

    expect(closedAccounts(input)).toEqual([bravo, zeta]);
    expect(input.map((item) => item.id)).toEqual(["z", "open", "b"]);
  });
});

describe("editable account types", () => {
  it("offers every asset type to an asset account", () => {
    expect(editableSubtypeOptions("BANK_SAVINGS")).toEqual([
      "BANK_SAVINGS",
      "BANK_CURRENT",
      "CASH",
      "WALLET",
      "INVESTMENT_DEMAT",
      "INVESTMENT_MF",
      "FIXED_DEPOSIT",
      "PF_EPF_PPF",
      "PHYSICAL_ASSET",
    ]);
  });

  it("offers only the three loan types to a loan account", () => {
    expect(editableSubtypeOptions("LOAN_HOME")).toEqual(["LOAN_HOME", "LOAN_VEHICLE", "LOAN_PERSONAL"]);
    expect(editableSubtypeOptions("LOAN_PERSONAL")).toEqual(["LOAN_HOME", "LOAN_VEHICLE", "LOAN_PERSONAL"]);
  });

  it("offers no type to a credit card, whose type cannot change", () => {
    expect(editableSubtypeOptions("CREDIT_CARD")).toEqual([]);
  });

  it("treats only the current and savings accounts as bank accounts for the last four digits", () => {
    expect(isBankSubtype("BANK_SAVINGS")).toBe(true);
    expect(isBankSubtype("BANK_CURRENT")).toBe(true);
    expect(isBankSubtype("CASH")).toBe(false);
    expect(isBankSubtype("CREDIT_CARD")).toBe(false);
  });
});
