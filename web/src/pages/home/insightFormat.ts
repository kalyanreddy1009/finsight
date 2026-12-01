import type { CategoryInsight, InsightsSummary, TrendPoint } from "../../api/types";
import { formatMinor } from "../../lib/money";

export const TOP_CATEGORY_COUNT = 6;
const BP_PER_PERCENT = 100;
const PERCENT_SCALE = 100;
const MONTH_FORMAT = new Intl.DateTimeFormat("en-IN", { month: "short", timeZone: "UTC" });

export const NO_HIGHLIGHTS_MESSAGE = "Nothing stands out yet. Highlights appear once there is a month of spending to look at.";

export interface CategoryRow {
  key: string;
  name: string;
  spentMinor: number;
  shareBp: number;
}

const OTHER_LABEL = "Other";

export const NO_SPENDING_MESSAGE = "No spending yet this month.";

// The top rows by spend (the server order is not relied on); anything beyond the limit is folded into one "Other"
// row so the shares still add up.
export function categoryRows(categories: readonly CategoryInsight[], limit: number = TOP_CATEGORY_COUNT): CategoryRow[] {
  const ranked = [...categories].filter((c) => c.spent_minor > 0).sort((a, b) => b.spent_minor - a.spent_minor);
  const rows = ranked
    .slice(0, limit)
    .map((c) => ({ key: c.category_id ?? c.name, name: c.name, spentMinor: c.spent_minor, shareBp: c.share_bp }));
  const rest = ranked.slice(limit);
  if (rest.length === 0) return rows;
  return [
    ...rows,
    {
      key: "other-rest",
      name: OTHER_LABEL,
      spentMinor: rest.reduce((sum, c) => sum + c.spent_minor, 0),
      shareBp: rest.reduce((sum, c) => sum + c.share_bp, 0),
    },
  ];
}

// 3600 bp -> "36%", 1250 bp -> "12.5%".
export function percentText(shareBp: number): string {
  return `${Number((shareBp / BP_PER_PERCENT).toFixed(1))}%`;
}

export function trendTakeaway(summary: Pick<InsightsSummary, "expense_minor" | "previous_expense_minor">): string {
  const { expense_minor: current, previous_expense_minor: previous } = summary;
  if (previous <= 0) {
    return "There is no spending from last month to compare with yet.";
  }
  const amounts = `${formatMinor(current)} against ${formatMinor(previous)}`;
  if (current === previous) {
    return `Spending so far this month matches last month (${amounts}).`;
  }
  // Integer maths on paise, rounding half up, so the percent never depends on float error.
  const percent = Math.floor((Math.abs(current - previous) * PERCENT_SCALE + Math.floor(previous / 2)) / previous);
  const direction = current < previous ? "lower" : "higher";
  return `Spending so far this month is ${percent}% ${direction} than last month (${amounts}).`;
}

// "2026-06" -> "Jun".
export function shortMonth(yearMonth: string): string {
  const [year, month] = yearMonth.split("-").map(Number);
  if (year === undefined || month === undefined || Number.isNaN(year) || Number.isNaN(month)) {
    return yearMonth;
  }
  return MONTH_FORMAT.format(new Date(Date.UTC(year, month - 1, 1)));
}

export function describeTrend(trend: readonly TrendPoint[]): string {
  const parts = trend.map(
    (point) => `${shortMonth(point.year_month)} income ${formatMinor(point.income_minor)}, spending ${formatMinor(point.expense_minor)}`,
  );
  return `Income and spending for the last ${trend.length} months. ${parts.join("; ")}.`;
}
