import type { NetWorthPoint } from "../../api/types";
import { formatMinor, formatWholeRupees } from "../../lib/money";

const PAISE_PER_RUPEE = 100;
const THOUSAND = 1_000;
const TEN_THOUSAND = 10_000;
const LAKH = 100_000;
const CRORE = 10_000_000;
// The K tier holds while the rounded value is under 100K; the L tier while it is under 100L.
const MAX_THOUSANDS = 100;
const MAX_LAKH_TENTHS = 1_000;
const RUPEE_SIGN = "₹";
const MINUS_SIGN = "−";
// A change under one rupee reads as no change, so the caption never says "Up ₹0".
const NO_CHANGE_PAISE = 100;
const NO_HISTORY_CAPTION = "History starts this month";
const MONTH_NAME = new Intl.DateTimeFormat("en-IN", { month: "long", timeZone: "UTC" });
const MONTH_YEAR = new Intl.DateTimeFormat("en-IN", { month: "long", year: "numeric", timeZone: "UTC" });

export type ChangeWord = "Up" | "Down" | "No change";

export interface AxisDomain {
  min: number;
  max: number;
}

export interface PlotPoint {
  x: number;
  y: number;
}

export interface PlotGeometry {
  points: PlotPoint[];
  zeroY: number;
}

// "October" or "October 2026"; falls back to the raw key when it is not "YYYY-MM".
function formatMonth(yearMonth: string, formatter: Intl.DateTimeFormat): string {
  const [year, month] = yearMonth.split("-").map(Number);
  if (year === undefined || month === undefined || Number.isNaN(year) || Number.isNaN(month)) {
    return yearMonth;
  }
  return formatter.format(new Date(Date.UTC(year, month - 1, 1)));
}

export function monthLongLabel(yearMonth: string): string {
  return formatMonth(yearMonth, MONTH_YEAR);
}

// Rounds a rupee amount to tenths of a unit, half up, in integer arithmetic.
function roundedTenths(rupees: number, unit: number): number {
  return Math.floor((rupees * 10 + unit / 2) / unit);
}

function withTenths(tenths: number): string {
  const decimal = tenths % 10;
  return decimal === 0 ? `${Math.floor(tenths / 10)}` : `${Math.floor(tenths / 10)}.${decimal}`;
}

// Whole rupees, then K, L or Cr. Below 10,000 rupees the K value keeps one decimal (₹1.5K); a trailing .0 is dropped.
// Rounding moves a value up a unit before it would read as "100K" or "100L" (99,950 rupees is ₹1L).
function shortRupees(rupees: number): string {
  if (rupees < THOUSAND) {
    return `${RUPEE_SIGN}${rupees}`;
  }
  if (rupees < TEN_THOUSAND) {
    return `${RUPEE_SIGN}${withTenths(roundedTenths(rupees, THOUSAND))}K`;
  }
  const thousands = Math.floor((rupees + THOUSAND / 2) / THOUSAND);
  if (thousands < MAX_THOUSANDS) {
    return `${RUPEE_SIGN}${thousands}K`;
  }
  const lakhTenths = roundedTenths(rupees, LAKH);
  if (lakhTenths < MAX_LAKH_TENTHS) {
    return `${RUPEE_SIGN}${withTenths(lakhTenths)}L`;
  }
  return `${RUPEE_SIGN}${withTenths(roundedTenths(rupees, CRORE))}Cr`;
}

// Short Indian units for the chart's top and bottom labels, from integer paise.
export function formatAxisLabel(minor: number): string {
  if (!Number.isSafeInteger(minor)) {
    throw new RangeError("formatAxisLabel expects a safe integer amount in paise");
  }
  const rupees = Math.floor(Math.abs(minor) / PAISE_PER_RUPEE);
  if (rupees === 0) {
    return `${RUPEE_SIGN}0`;
  }
  const body = shortRupees(rupees);
  return minor < 0 ? `${MINUS_SIGN}${body}` : body;
}

// The y-scale always includes zero. All-zero values get a unit range so the scale never divides by zero.
export function axisDomain(values: readonly number[]): AxisDomain {
  const min = Math.min(0, ...values);
  const max = Math.max(0, ...values);
  return min === max ? { min, max: min + 1 } : { min, max };
}

// Maps values into a width by height box. Each point sits at the centre of its month column, so it lines up with the
// month label and button under it. The domain must come from axisDomain, so its span is never zero.
export function plotCoordinates(
  values: readonly number[],
  domain: AxisDomain,
  width: number,
  height: number,
): PlotGeometry {
  const span = domain.max - domain.min;
  const toY = (value: number) => (height * (domain.max - value)) / span;
  const column = width / values.length;
  return {
    points: values.map((value, index) => ({ x: (index + 0.5) * column, y: toY(value) })),
    zeroY: toY(0),
  };
}

export function linePath(points: readonly PlotPoint[]): string {
  return points.map((point, index) => `${index === 0 ? "M" : "L"}${point.x},${point.y}`).join(" ");
}

// The wash runs from the line down to the zero line, so it fills above zero and below it alike.
export function areaPath(geometry: PlotGeometry): string {
  const first = geometry.points[0];
  const last = geometry.points[geometry.points.length - 1];
  if (first === undefined || last === undefined) {
    return "";
  }
  return [
    `M${first.x},${geometry.zeroY}`,
    ...geometry.points.map((point) => `L${point.x},${point.y}`),
    `L${last.x},${geometry.zeroY}`,
    "Z",
  ].join(" ");
}

export function changeWord(delta: number): ChangeWord {
  if (Math.abs(delta) < NO_CHANGE_PAISE) {
    return "No change";
  }
  return delta > 0 ? "Up" : "Down";
}

// The latest point against the one before it, or null with fewer than two points.
function latestChange(points: readonly NetWorthPoint[]) {
  const latest = points[points.length - 1];
  const previous = points[points.length - 2];
  if (latest === undefined || previous === undefined) {
    return null;
  }
  return { delta: latest.net_worth_minor - previous.net_worth_minor, previous };
}

// "Up ₹12,000 since the end of October", or "History starts this month" with one point.
export function netWorthCaption(points: readonly NetWorthPoint[]): string {
  const change = latestChange(points);
  if (change === null) {
    return NO_HISTORY_CAPTION;
  }
  const since = `since the end of ${formatMonth(change.previous.month, MONTH_NAME)}`;
  const word = changeWord(change.delta);
  if (word === "No change") {
    return `No change ${since}`;
  }
  return `${word} ${formatWholeRupees(Math.abs(change.delta))} ${since}`;
}

// One sentence for the chart group: the first and last month-ends and the overall direction.
export function describeNetWorth(points: readonly NetWorthPoint[]): string {
  const first = points[0];
  const last = points[points.length - 1];
  if (first === undefined || last === undefined) {
    return "Net worth by month-end";
  }
  const direction = changeWord(last.net_worth_minor - first.net_worth_minor).toLowerCase();
  return `Net worth by month-end, from ${formatMinor(first.net_worth_minor)} in ${monthLongLabel(first.month)} to ${formatMinor(last.net_worth_minor)} in ${monthLongLabel(last.month)}, ${direction}.`;
}
