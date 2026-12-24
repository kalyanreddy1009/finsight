import type { SpendingSplitTotals } from "../../api/types";

export type SplitKey = "essential" | "optional" | "uncategorized";

export interface SplitPart {
  key: SplitKey;
  label: string;
  minor: number;
  // Share of the positive parts in basis points; null for a negative part (refunds can exceed spending).
  shareBp: number | null;
}

// Shares are shown to one decimal, so they are rounded in tenths of a percent.
const TENTHS_TOTAL = 1000;
const BP_PER_TENTH = 10;
const LABELS: Record<SplitKey, string> = {
  essential: "Essential",
  optional: "Optional",
  uncategorized: "Uncategorized",
};

// Shares in basis points that always add up to 100%: round down, then give the leftover tenths to the parts that lost
// the most. Integer maths only.
function sharesBp(amounts: readonly number[]): number[] {
  const total = amounts.reduce((sum, minor) => sum + minor, 0);
  const tenths = amounts.map((minor) => Math.floor((minor * TENTHS_TOTAL) / total));
  const leftover = TENTHS_TOTAL - tenths.reduce((sum, share) => sum + share, 0);
  const raised = new Set(
    amounts
      .map((minor, index) => ({ index, lost: (minor * TENTHS_TOTAL) % total }))
      .sort((a, b) => b.lost - a.lost)
      .slice(0, leftover)
      .map(({ index }) => index),
  );
  return tenths.map((share, index) => (share + (raised.has(index) ? 1 : 0)) * BP_PER_TENTH);
}

// Non-zero parts in fixed order, with each positive part's share of the positive total.
export function splitParts(split: SpendingSplitTotals): SplitPart[] {
  const amounts: Array<[SplitKey, number]> = [
    ["essential", split.essential_minor],
    ["optional", split.optional_minor],
    ["uncategorized", split.uncategorized_minor],
  ];
  const visible = amounts.filter(([, minor]) => minor !== 0);
  const positive = visible.filter(([, minor]) => minor > 0);
  const shares = sharesBp(positive.map(([, minor]) => minor));
  const shareOf = new Map(positive.map(([key], index) => [key, shares[index] ?? null]));
  return visible.map(([key, minor]) => ({
    key,
    label: LABELS[key],
    minor,
    shareBp: shareOf.get(key) ?? null,
  }));
}

// The split is shown only when something is positive and essential or optional has spending.
export function shouldShowSplit(split: SpendingSplitTotals): boolean {
  const hasPositive = splitParts(split).some((part) => part.minor > 0);
  return hasPositive && (split.essential_minor !== 0 || split.optional_minor !== 0);
}
