import { describe, expect, it } from "vitest";
import type { Account } from "../../api/types";
import { cardDue } from "./cardDue";

function card(overrides: Partial<Account> = {}): Account {
  return {
    id: "c1",
    name: "Everyday card",
    account_class: "LIABILITY",
    account_subtype: "CREDIT_CARD",
    institution: null,
    account_last4: null,
    currency: "INR",
    opening_balance_minor: null,
    current_balance_minor: -50000,
    credit_limit_minor: 100000,
    billing_day: 12,
    due_day: 2,
    is_liquid: false,
    is_active: true,
    version: 1,
    created_at: "2026-01-01T00:00:00Z",
    updated_at: "2026-01-01T00:00:00Z",
    ...overrides,
  };
}

// Local calendar dates: 26 Dec 2026 and 28 Feb 2026 at a late hour, to show the time of day does not shift a date.
const TODAY = new Date(2026, 11, 26, 23, 30);

describe("cardDue with a billing day", () => {
  it("shows the payment due date after the last bill, with the days to it", () => {
    expect(cardDue(card({ billing_day: 12, due_day: 2 }), TODAY)).toEqual({
      text: "Payment due 2 Jan · in 7 days",
      soon: false,
    });
  });

  it("shows the next bill when the last bill's due date has passed", () => {
    expect(cardDue(card({ billing_day: 5, due_day: 25 }), TODAY)).toEqual({
      text: "Next bill closes 5 Jan · in 10 days",
      soon: false,
    });
  });

  it("clamps a due day past the month's end and counts the days across the month", () => {
    const today = new Date(2026, 1, 28);
    expect(cardDue(card({ billing_day: 30, due_day: 31 }), today)).toEqual({
      text: "Payment due 31 Mar · in 31 days",
      soon: false,
    });
  });
});

describe("cardDue without a billing day", () => {
  it("shows today's due date as due today and soon", () => {
    expect(cardDue(card({ billing_day: null, due_day: 26 }), TODAY)).toEqual({
      text: "Payment due 26 Dec · today",
      soon: true,
    });
  });

  it("shows tomorrow's due date as tomorrow and soon", () => {
    expect(cardDue(card({ billing_day: null, due_day: 27 }), TODAY)).toEqual({
      text: "Payment due 27 Dec · tomorrow",
      soon: true,
    });
  });

  it("is soon up to three days ahead and not beyond", () => {
    expect(cardDue(card({ billing_day: null, due_day: 29 }), TODAY)?.soon).toBe(true);
    expect(cardDue(card({ billing_day: null, due_day: 30 }), TODAY)?.soon).toBe(false);
  });

  it("counts whole days across a month end", () => {
    expect(cardDue(card({ billing_day: null, due_day: 1 }), new Date(2026, 0, 30))).toEqual({
      text: "Payment due 1 Feb · in 2 days",
      soon: true,
    });
  });

  it("takes a day past the month's end as its last day", () => {
    expect(cardDue(card({ billing_day: null, due_day: 31 }), new Date(2026, 1, 1))).toEqual({
      text: "Payment due 28 Feb · in 27 days",
      soon: false,
    });
  });
});

describe("cardDue when nothing is due", () => {
  it("is null with a zero balance", () => {
    expect(cardDue(card({ current_balance_minor: 0 }), TODAY)).toBeNull();
  });

  it("is null without a due day", () => {
    expect(cardDue(card({ due_day: null }), TODAY)).toBeNull();
  });

  it("is null for a closed card or a non-card account", () => {
    expect(cardDue(card({ is_active: false }), TODAY)).toBeNull();
    expect(cardDue(card({ account_subtype: "LOAN_PERSONAL" }), TODAY)).toBeNull();
  });
});
