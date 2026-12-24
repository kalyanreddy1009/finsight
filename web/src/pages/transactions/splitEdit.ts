import type { Split } from "../../api/splits";
import type { SplitEditBody } from "../../api/transactions";
import type { Transaction } from "../../api/types";
import { minorToRupeesText } from "../accounts/format";
import { activeSplits, parsePositive, type SplitRowDraft } from "./transactionForm";

// Entry types whose people can be edited. Other expense entries (such as reversals) keep their split as it is.
const EDITABLE_ENTRY_TYPES: readonly string[] = ["STANDARD", "SPLIT_EXPENSE"];

export function canEditSplits(transaction: Transaction): boolean {
  return transaction.transaction_type === "EXPENSE" && EDITABLE_ENTRY_TYPES.includes(transaction.entry_type);
}

// One form row per saved person. The row id is the split id, so edits keep the same person.
export function rowsFromSplits(splits: readonly Split[]): SplitRowDraft[] {
  return splits.map((split) => ({
    id: split.id,
    splitId: split.id,
    name: split.counterparty_name,
    owed: minorToRupeesText(split.owed_amount_minor),
    ...(split.counterparty_vpa === null ? {} : { vpa: split.counterparty_vpa }),
    savedName: split.counterparty_name,
    settledMinor: split.settled_amount_minor,
  }));
}

// A UPI ID belongs to the saved person. It is kept only while the name is still that person's saved name.
export function keepsUpiId(row: SplitRowDraft): row is SplitRowDraft & { vpa: string } {
  return row.vpa !== undefined && row.name.trim() === row.savedName;
}

// The full new list for PATCH. Saved people carry their id; new people do not.
export function editBodies(rows: SplitRowDraft[]): SplitEditBody[] {
  return activeSplits(rows).map((row) => ({
    ...(row.splitId === undefined ? {} : { id: row.splitId }),
    counterparty_name: row.name.trim(),
    ...(keepsUpiId(row) ? { counterparty_vpa: row.vpa } : {}),
    owed_amount_minor: parsePositive(row.owed) ?? 0,
  }));
}

// True when the rows differ from the saved people. Amount text is compared as paise, so "300" and "300.00" match.
// Invalid amount text never matches, so it counts as a change and is validated on save.
export function splitsChanged(rows: SplitRowDraft[], saved: readonly Split[]): boolean {
  const active = activeSplits(rows);
  if (active.length !== saved.length) {
    return true;
  }
  return active.some((row) => {
    const match = saved.find((split) => split.id === row.splitId);
    return (
      match === undefined ||
      row.name.trim() !== match.counterparty_name ||
      parsePositive(row.owed) !== match.owed_amount_minor
    );
  });
}
