import type { UpcomingBill } from "../../api/types";

const MS_PER_DAY = 86_400_000;
const WEEKDAYS_LONG = ["Sunday", "Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday"] as const;
const MONTHS_LONG = [
  "January",
  "February",
  "March",
  "April",
  "May",
  "June",
  "July",
  "August",
  "September",
  "October",
  "November",
  "December",
] as const;
const SHORT_LENGTH = 3;
const MONDAY = 1;

export interface RunwayBill {
  name: string;
  amountMinor: number;
}

export interface RunwayDay {
  // "YYYY-MM-DD".
  date: string;
  dayOfMonth: number;
  // "Sat".
  weekday: string;
  isToday: boolean;
  isMonday: boolean;
  bills: RunwayBill[];
  billsMinor: number;
}

function parseIso(isoDate: string): Date {
  return new Date(`${isoDate}T00:00:00Z`);
}

function toIso(date: Date): string {
  return date.toISOString().slice(0, 10);
}

function addDays(date: Date, days: number): Date {
  return new Date(date.getTime() + days * MS_PER_DAY);
}

// One entry per remaining day, today first. days_remaining_in_month counts today (backend: last_day - today + 1), so
// on the last day of the month the strip has exactly one column. Bills dated outside the window are ignored.
export function buildRunway(asOf: string, daysRemaining: number, bills: readonly UpcomingBill[]): RunwayDay[] {
  const start = parseIso(asOf);
  const count = Math.max(0, Math.floor(daysRemaining));
  return Array.from({ length: count }, (_, offset) => {
    const day = addDays(start, offset);
    const date = toIso(day);
    const dayBills = bills
      .filter((bill) => bill.next_expected_date === date)
      .map((bill) => ({ name: bill.merchant_name, amountMinor: bill.expected_amount_minor }));
    return {
      date,
      dayOfMonth: day.getUTCDate(),
      weekday: WEEKDAYS_LONG[day.getUTCDay()]?.slice(0, SHORT_LENGTH) ?? "",
      isToday: offset === 0,
      isMonday: day.getUTCDay() === MONDAY,
      bills: dayBills,
      billsMinor: dayBills.reduce((sum, bill) => sum + bill.amountMinor, 0),
    };
  });
}

function lastDayOfMonth(asOf: string): Date {
  const start = parseIso(asOf);
  return new Date(Date.UTC(start.getUTCFullYear(), start.getUTCMonth() + 1, 0));
}

// "2026-12-01" -> "31 Dec".
export function lastDayLabel(asOf: string): string {
  const last = lastDayOfMonth(asOf);
  return `${last.getUTCDate()} ${MONTHS_LONG[last.getUTCMonth()]?.slice(0, SHORT_LENGTH) ?? ""}`;
}

// "2026-12-01" -> "31 December".
export function lastDayLongLabel(asOf: string): string {
  const last = lastDayOfMonth(asOf);
  return `${last.getUTCDate()} ${MONTHS_LONG[last.getUTCMonth()] ?? ""}`;
}

// "2026-12-06" -> "Saturday 6 December".
export function longDayLabel(isoDate: string): string {
  const day = parseIso(isoDate);
  return `${WEEKDAYS_LONG[day.getUTCDay()] ?? ""} ${day.getUTCDate()} ${MONTHS_LONG[day.getUTCMonth()] ?? ""}`;
}
