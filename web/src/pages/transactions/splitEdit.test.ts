import { describe, expect, it } from "vitest";
import type { Split } from "../../api/splits";
import { canEditSplits, editBodies, rowsFromSplits, splitsChanged } from "./splitEdit";
import { makeTransaction } from "./testFixtures";
import type { SplitRowDraft } from "./transactionForm";

function makeSplit(overrides: Partial<Split> = {}): Split {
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

describe("canEditSplits", () => {
  it("allows standard and split expenses", () => {
    expect(canEditSplits(makeTransaction({ transaction_type: "EXPENSE", entry_type: "STANDARD" }))).toBe(true);
    expect(canEditSplits(makeTransaction({ transaction_type: "EXPENSE", entry_type: "SPLIT_EXPENSE" }))).toBe(true);
  });

  it("refuses income, transfers and other entry types", () => {
    expect(canEditSplits(makeTransaction({ transaction_type: "INCOME", entry_type: "STANDARD" }))).toBe(false);
    expect(canEditSplits(makeTransaction({ transaction_type: "TRANSFER", entry_type: "STANDARD" }))).toBe(false);
    expect(canEditSplits(makeTransaction({ transaction_type: "EXPENSE", entry_type: "REVERSAL" }))).toBe(false);
  });
});

describe("rowsFromSplits", () => {
  it("keeps the split id, the owed text, the repaid amount and a UPI ID when there is one", () => {
    const rows = rowsFromSplits([
      makeSplit({ id: "s-1", counterparty_name: "Asha", counterparty_vpa: "asha@upi", owed_amount_minor: 30000 }),
      makeSplit({ id: "s-2", counterparty_name: "Ravi", owed_amount_minor: 1250, settled_amount_minor: 500 }),
    ]);

    expect(rows).toEqual([
      { id: "s-1", splitId: "s-1", name: "Asha", owed: "300.00", vpa: "asha@upi", savedName: "Asha", settledMinor: 0 },
      { id: "s-2", splitId: "s-2", name: "Ravi", owed: "12.50", savedName: "Ravi", settledMinor: 500 },
    ]);
    expect(rows[1]).not.toHaveProperty("vpa");
  });
});

describe("editBodies", () => {
  it("sends the id for saved people and no id for new people, keeping the UPI ID", () => {
    const rows: SplitRowDraft[] = [
      { id: "s-1", splitId: "s-1", name: " Asha ", owed: "300", vpa: "asha@upi", savedName: "Asha", settledMinor: 0 },
      { id: "new", name: "Ravi", owed: "50" },
    ];

    expect(editBodies(rows)).toEqual([
      { id: "s-1", counterparty_name: "Asha", counterparty_vpa: "asha@upi", owed_amount_minor: 30000 },
      { counterparty_name: "Ravi", owed_amount_minor: 5000 },
    ]);
  });

  it("does not carry the UPI ID to a renamed person", () => {
    const renamed: SplitRowDraft[] = [
      { id: "s-1", splitId: "s-1", name: "Ravi", owed: "300", vpa: "asha@upi", savedName: "Asha", settledMinor: 0 },
    ];

    expect(editBodies(renamed)).toEqual([{ id: "s-1", counterparty_name: "Ravi", owed_amount_minor: 30000 }]);
  });

  it("sends the UPI ID again when the old name is typed back", () => {
    const restored: SplitRowDraft[] = [
      { id: "s-1", splitId: "s-1", name: " Asha", owed: "300", vpa: "asha@upi", savedName: "Asha", settledMinor: 0 },
    ];

    expect(editBodies(restored)).toEqual([
      { id: "s-1", counterparty_name: "Asha", counterparty_vpa: "asha@upi", owed_amount_minor: 30000 },
    ]);
  });

  it("drops blank rows that were never saved", () => {
    expect(editBodies([{ id: "new", name: "", owed: "" }])).toEqual([]);
  });
});

describe("splitsChanged", () => {
  const saved = [makeSplit({ id: "s-1", counterparty_name: "Asha", owed_amount_minor: 30000 })];

  it("is false when the rows match the saved people, even when the amount is reformatted", () => {
    expect(splitsChanged([{ id: "s-1", splitId: "s-1", name: "Asha", owed: "300.00" }], saved)).toBe(false);
    expect(splitsChanged([{ id: "s-1", splitId: "s-1", name: "  Asha ", owed: "300" }], saved)).toBe(false);
  });

  it("is true when an amount changes", () => {
    expect(splitsChanged([{ id: "s-1", splitId: "s-1", name: "Asha", owed: "250" }], saved)).toBe(true);
  });

  it("is true when a name changes", () => {
    expect(splitsChanged([{ id: "s-1", splitId: "s-1", name: "Asha K", owed: "300" }], saved)).toBe(true);
  });

  it("is true when the amount text is invalid", () => {
    expect(splitsChanged([{ id: "s-1", splitId: "s-1", name: "Asha", owed: "3x0" }], saved)).toBe(true);
  });

  it("is true when a person is added", () => {
    const rows = [
      { id: "s-1", splitId: "s-1", name: "Asha", owed: "300" },
      { id: "new", name: "Ravi", owed: "50" },
    ];

    expect(splitsChanged(rows, saved)).toBe(true);
  });

  it("is true when a person is removed", () => {
    expect(splitsChanged([], saved)).toBe(true);
  });

  it("is true when a saved person is blanked", () => {
    expect(splitsChanged([{ id: "s-1", splitId: "s-1", name: "", owed: "" }], saved)).toBe(true);
  });

  it("is false for an unsplit expense with no rows", () => {
    expect(splitsChanged([], [])).toBe(false);
  });
});
