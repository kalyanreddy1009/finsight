import type { Transaction } from "../../api/types";
import { netMinor } from "./ledgerTotals";

export interface DateGroup {
  date: string;
  label: string;
  // Money in minus money out for the day, in paise.
  netMinor: number;
  items: Transaction[];
}

const HEADING_FORMAT = new Intl.DateTimeFormat("en-GB", {
  day: "numeric",
  month: "long",
  year: "numeric",
  timeZone: "UTC",
});

const DAY_PARTS_FORMAT = new Intl.DateTimeFormat("en-GB", {
  weekday: "short",
  day: "numeric",
  month: "short",
  timeZone: "UTC",
});

function parseIsoDate(isoDate: string): { year: number; date: Date } {
  const [year = 1970, month = 1, day = 1] = isoDate.split("-").map(Number);
  return { year, date: new Date(Date.UTC(year, month - 1, day)) };
}

// "2026-11-12" to "12 November 2026". Parsed as UTC so the day never shifts.
export function formatDateHeading(isoDate: string): string {
  return HEADING_FORMAT.format(parseIsoDate(isoDate).date);
}

// "2026-11-29" to "Sat, 29 Nov". The year is added only when it is not the current year.
export function formatDayHeading(isoDate: string, currentYear: number = new Date().getFullYear()): string {
  const { year, date } = parseIsoDate(isoDate);
  const parts = Object.fromEntries(DAY_PARTS_FORMAT.formatToParts(date).map((part) => [part.type, part.value]));
  const label = `${parts.weekday}, ${parts.day} ${parts.month}`;
  return year === currentYear ? label : `${label} ${year}`;
}

// Keeps the order the API returns; rows for one date stay together under one heading.
export function groupByDate(items: Transaction[]): DateGroup[] {
  const byDate = new Map<string, Transaction[]>();
  for (const item of items) {
    byDate.set(item.transaction_date, [...(byDate.get(item.transaction_date) ?? []), item]);
  }
  return Array.from(byDate, ([date, rows]) => ({
    date,
    label: formatDayHeading(date),
    netMinor: netMinor(rows),
    items: rows,
  }));
}
