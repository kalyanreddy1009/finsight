import { describe, expect, it } from "vitest";
import { groupByDate, formatDateHeading, formatDayHeading } from "./groupByDate";
import {
  emptyDraft,
  findSplitProblem,
  splitProblem,
  validateDraft,
  yourShareMinor,
  AMOUNT_ERROR,
  type EntryDraft,
  type SplitRowDraft,
} from "./transactionForm";
import { makeTransaction } from "./testFixtures";

function expenseDraft(overrides: Partial<EntryDraft> = {}): EntryDraft {
  return {
    ...emptyDraft("2026-11-12"),
    kind: "expense",
    amount: "450",
    accountId: "acc-1",
    categoryId: "cat-food",
    ...overrides,
  };
}

describe("validateDraft", () => {
  it("rejects an amount that is not rupees", () => {
    const result = validateDraft(expenseDraft({ amount: "abc" }));

    expect(result.body).toBeNull();
    expect(result.errors.amount).toBe(AMOUNT_ERROR);
  });

  it("builds an expense body with integer paise and no empty description", () => {
    const result = validateDraft(expenseDraft({ amount: "1,250.50", description: "   " }));

    expect(result.errors).toEqual({});
    expect(result.body).toEqual({
      kind: "expense",
      amount_minor: 125050,
      transaction_date: "2026-11-12",
      account_id: "acc-1",
      category_id: "cat-food",
      splits: [],
      is_provisional: false,
    });
  });

  it("blocks a split whose friends owe more than the total", () => {
    const result = validateDraft(
      expenseDraft({
        amount: "1000",
        splits: [
          { id: "a", name: "Asha", owed: "600" },
          { id: "b", name: "Ravi", owed: "500" },
        ],
      }),
    );

    expect(result.body).toBeNull();
    expect(result.errors.splits).toBe(
      "Friends' shares add up to more than the total. Reduce them by ₹100.00.",
    );
  });

  it("sends split amounts as integer paise", () => {
    const result = validateDraft(expenseDraft({ splits: [{ id: "a", name: "Asha", owed: "300" }] }));

    expect(result.body).toMatchObject({
      kind: "expense",
      splits: [{ counterparty_name: "Asha", owed_amount_minor: 30000 }],
    });
  });

  it("sends create splits with only the name and the amount", () => {
    const result = validateDraft(
      expenseDraft({ splits: [{ id: "a", name: " Asha ", owed: "300", vpa: "asha@upi", settledMinor: 0 }] }),
    );

    expect(result.body).toMatchObject({ kind: "expense", splits: [{ counterparty_name: "Asha", owed_amount_minor: 30000 }] });
    expect(result.body).not.toHaveProperty("splits.0.id");
    expect(result.body).not.toHaveProperty("splits.0.counterparty_vpa");
  });

  it("points at the row and field of a name, amount or repaid problem", () => {
    const blank: SplitRowDraft[] = [
      { id: "a", name: "Asha", owed: "10" },
      { id: "b", name: " ", owed: "5" },
    ];
    const badAmount: SplitRowDraft[] = [{ id: "a", name: "Asha", owed: "x" }];
    const repaid: SplitRowDraft[] = [{ id: "a", name: "Asha", owed: "1", splitId: "s1", settledMinor: 500 }];

    expect(findSplitProblem(blank, 100000)).toEqual({
      message: "Enter a name for each person you split with.",
      rowId: "b",
      field: "name",
    });
    expect(findSplitProblem(badAmount, 100000)).toEqual({
      message: "Enter what each person owes, in rupees.",
      rowId: "a",
      field: "owed",
    });
    expect(findSplitProblem(repaid, 100000)).toMatchObject({ rowId: "a", field: "owed" });
  });

  it("has no row for the total and count problems", () => {
    const rows = Array.from({ length: 21 }, (_, index) => ({ id: `r${index}`, name: `P${index}`, owed: "1" }));

    expect(findSplitProblem(rows, 100000)).toEqual({ message: "You can split with up to 20 people." });
    expect(findSplitProblem([{ id: "a", name: "A", owed: "600" }, { id: "b", name: "B", owed: "500" }], 100000)).toEqual({
      message: "Friends' shares add up to more than the total. Reduce them by ₹100.00.",
    });
  });

  it("blocks more than 20 people", () => {
    const rows = Array.from({ length: 21 }, (_, index) => ({ id: `r${index}`, name: `Person ${index}`, owed: "1" }));

    expect(splitProblem(rows, 100000)).toBe("You can split with up to 20 people.");
  });

  it("allows exactly 20 people", () => {
    const rows = Array.from({ length: 20 }, (_, index) => ({ id: `r${index}`, name: `Person ${index}`, owed: "1" }));

    expect(splitProblem(rows, 100000)).toBeNull();
  });

  it("blocks an amount below what the person has already paid back", () => {
    const rows: SplitRowDraft[] = [{ id: "a", name: "Asha", owed: "100", splitId: "s1", settledMinor: 15000 }];

    expect(splitProblem(rows, 100000)).toBe("Asha has already paid back ₹150.00. Enter that amount or more.");
  });

  it("accepts an amount equal to what the person has paid back", () => {
    const rows: SplitRowDraft[] = [{ id: "a", name: "Asha", owed: "150", splitId: "s1", settledMinor: 15000 }];

    expect(splitProblem(rows, 100000)).toBeNull();
  });

  it("does not drop a saved person who was blanked, so the missing name is reported", () => {
    const rows: SplitRowDraft[] = [{ id: "a", name: "", owed: "", splitId: "s1" }];

    expect(splitProblem(rows, 100000)).toBe("Enter a name for each person you split with.");
  });

  it("still ignores a blank row that was never saved", () => {
    const rows: SplitRowDraft[] = [{ id: "a", name: "", owed: "" }];

    expect(splitProblem(rows, 100000)).toBeNull();
  });

  it("requires two different accounts for a transfer", () => {
    const result = validateDraft({
      ...expenseDraft({ kind: "transfer", accountId: "acc-1", toAccountId: "acc-1", categoryId: "" }),
    });

    expect(result.body).toBeNull();
    expect(result.errors.toAccountId).toBe("Choose two different accounts.");
  });

  it("builds a transfer body with from and to account ids", () => {
    const result = validateDraft({
      ...expenseDraft({ kind: "transfer", accountId: "acc-1", toAccountId: "acc-2", categoryId: "", description: "Card bill" }),
    });

    expect(result.body).toEqual({
      kind: "transfer",
      amount_minor: 45000,
      transaction_date: "2026-11-12",
      from_account_id: "acc-1",
      to_account_id: "acc-2",
      description: "Card bill",
    });
  });
});

describe("yourShareMinor", () => {
  it("subtracts the friends' amounts from the total", () => {
    expect(yourShareMinor(100000, [{ id: "a", name: "Asha", owed: "250.25" }])).toBe(74975);
  });
});

describe("groupByDate", () => {
  it("groups rows under one heading per date in API order", () => {
    const groups = groupByDate([
      makeTransaction({ id: "t1", transaction_date: "2026-11-12" }),
      makeTransaction({ id: "t2", transaction_date: "2026-11-12" }),
      makeTransaction({ id: "t3", transaction_date: "2026-11-10" }),
    ]);

    expect(groups.map((group) => group.date)).toEqual(["2026-11-12", "2026-11-10"]);
    expect(groups.map((group) => group.label)).toEqual([formatDayHeading("2026-11-12"), formatDayHeading("2026-11-10")]);
    expect(groups[0]?.items.map((item) => item.id)).toEqual(["t1", "t2"]);
  });

  it("formats a day heading as weekday, day and month, adding the year only outside the current year", () => {
    expect(formatDayHeading("2026-11-29", 2026)).toBe("Sun, 29 Nov");
    expect(formatDayHeading("2025-12-30", 2026)).toBe("Tue, 30 Dec 2025");
  });

  it("formats ISO dates as day, month name and year", () => {
    expect(formatDateHeading("2026-01-05")).toBe("5 January 2026");
  });
});
