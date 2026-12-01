import type { Transaction } from "../../api/types";
import { formatWholeRupees } from "../../lib/money";
import { isMoneyIn } from "./transactionLabels";

// Only real spending and income move the totals. Transfers and card payments shuffle money between your own
// accounts, and a reversed entry no longer counts.
const COUNTED_TYPES: ReadonlySet<string> = new Set(["EXPENSE", "INCOME", "REFUND"]);

export interface LedgerTotals {
  spentMinor: number;
  receivedMinor: number;
}

function countsTowardTotals(transaction: Transaction): boolean {
  return transaction.review_status !== "SUPERSEDED" && COUNTED_TYPES.has(transaction.transaction_type);
}

export function totalsFor(items: readonly Transaction[]): LedgerTotals {
  let spentMinor = 0;
  let receivedMinor = 0;
  for (const item of items) {
    if (!countsTowardTotals(item)) {
      continue;
    }
    if (isMoneyIn(item)) {
      receivedMinor += item.amount_minor;
    } else {
      spentMinor += item.amount_minor;
    }
  }
  return { spentMinor, receivedMinor };
}

// Money in minus money out for a set of rows. Negative on a day you spent more than you received.
export function netMinor(items: readonly Transaction[]): number {
  const { spentMinor, receivedMinor } = totalsFor(items);
  return receivedMinor - spentMinor;
}

// "214 transactions · spent ₹1,39,946 · received ₹2,10,000". While more pages exist the count is only what is
// loaded, so the line says so instead of claiming a total.
export function summaryText(items: readonly Transaction[], hasMore: boolean): string {
  const { spentMinor, receivedMinor } = totalsFor(items);
  const count = items.length;
  const noun = count === 1 ? "transaction" : "transactions";
  const parts = [hasMore ? `Showing ${count} so far` : `${count} ${noun}`];
  if (spentMinor > 0) {
    parts.push(`spent ${formatWholeRupees(spentMinor)}`);
  }
  if (receivedMinor > 0) {
    parts.push(`received ${formatWholeRupees(receivedMinor)}`);
  }
  return parts.join(" · ");
}
