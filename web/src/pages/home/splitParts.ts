import type { SpendingSplitTotals } from "../../api/types";

export type SplitKey = "essential" | "optional" | "uncategorized";

export interface SplitPart {
  key: SplitKey;
  label: string;
  minor: number;
  // Share of the positive parts in basis points; null for a negative part (refunds can exceed spending).
  shareBp: number | null;
}

const BASIS_POINTS = 10000;
const LABELS: Record<SplitKey, string> = {
  essential: "Essential",
  optional: "Optional",
  uncategorized: "Uncategorized",
};

// Non-zero parts in fixed order, with each positive part's share of the positive total.
export function splitParts(split: SpendingSplitTotals): SplitPart[] {
  const amounts: Array<[SplitKey, number]> = [
    ["essential", split.essential_minor],
    ["optional", split.optional_minor],
    ["uncategorized", split.uncategorized_minor],
  ];
  const visible = amounts.filter(([, minor]) => minor !== 0);
  const positiveTotal = visible.reduce((sum, [, minor]) => (minor > 0 ? sum + minor : sum), 0);
  return visible.map(([key, minor]) => ({
    key,
    label: LABELS[key],
    minor,
    shareBp: minor > 0 ? Math.floor((minor * BASIS_POINTS) / positiveTotal) : null,
  }));
}

// The split is shown only when something is positive and essential or optional has spending.
export function shouldShowSplit(split: SpendingSplitTotals): boolean {
  const hasPositive = splitParts(split).some((part) => part.minor > 0);
  return hasPositive && (split.essential_minor !== 0 || split.optional_minor !== 0);
}
