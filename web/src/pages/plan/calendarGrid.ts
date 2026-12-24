import type { BillOccurrence } from "../../api/recurring";

// Pure helpers for the bill calendar. Dates are YYYY-MM-DD and YYYY-MM strings: they are split and built from numbers,
// never parsed with new Date(string), so no timezone shift can move a bill to another day.

const DAYS_IN_WEEK = 7;
// Index 0 is Monday, matching the grid. getUTCDay() counts from Sunday, so Sunday maps to 6.
const MONDAY_FIRST_SHIFT = 6;
const SHORT_WEEKDAYS = ["Sun", "Mon", "Tue", "Wed", "Thu", "Fri", "Sat"] as const;
const SHORT_MONTHS = ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"] as const;
const LONG_MONTHS = [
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

export interface DateGroup {
  // YYYY-MM-DD.
  date: string;
  items: BillOccurrence[];
}

function splitMonthKey(key: string): [number, number] {
  const [year = 0, month = 1] = key.split("-").map(Number);
  return [year, month];
}

function splitIsoDate(iso: string): [number, number, number] {
  const [year = 0, month = 1, day = 1] = iso.split("-").map(Number);
  return [year, month, day];
}

function pad2(value: number): string {
  return String(value).padStart(2, "0");
}

function buildIsoDate(year: number, month: number, day: number): string {
  return `${year}-${pad2(month)}-${pad2(day)}`;
}

// Weekday of a calendar date as JavaScript counts it (0 is Sunday). Built from numbers, so UTC avoids any local shift.
function weekdayOf(year: number, month: number, day: number): number {
  return new Date(Date.UTC(year, month - 1, day)).getUTCDay();
}

function daysInMonth(year: number, month: number): number {
  return new Date(Date.UTC(year, month, 0)).getUTCDate();
}

// Weeks of a Monday-first month. Each week has seven cells; a cell is an ISO date, or null for a blank.
export function monthGrid(monthKey: string): (string | null)[][] {
  const [year, month] = splitMonthKey(monthKey);
  const leadingBlanks = (weekdayOf(year, month, 1) + MONDAY_FIRST_SHIFT) % DAYS_IN_WEEK;
  const days = Array.from({ length: daysInMonth(year, month) }, (_, index) => buildIsoDate(year, month, index + 1));
  const cells: (string | null)[] = [...Array.from({ length: leadingBlanks }, () => null), ...days];
  const trailingBlanks = (DAYS_IN_WEEK - (cells.length % DAYS_IN_WEEK)) % DAYS_IN_WEEK;
  const padded = [...cells, ...Array.from({ length: trailingBlanks }, () => null)];
  const weeks: (string | null)[][] = [];
  for (let start = 0; start < padded.length; start += DAYS_IN_WEEK) {
    weeks.push(padded.slice(start, start + DAYS_IN_WEEK));
  }
  return weeks;
}

// Occurrences grouped by due date. Dates keep the order of their first occurrence; items keep their order.
export function groupByDate(items: readonly BillOccurrence[]): DateGroup[] {
  const byDate = new Map<string, BillOccurrence[]>();
  for (const item of items) {
    byDate.set(item.due_date, [...(byDate.get(item.due_date) ?? []), item]);
  }
  return [...byDate].map(([date, group]) => ({ date, items: group }));
}

// The day of the month as a number: "2026-12-05" becomes 5.
export function dayNumber(iso: string): number {
  return splitIsoDate(iso)[2];
}

// The accessible name of a bill day's button: "5 December, 2 bills".
export function dayLabel(iso: string, count: number): string {
  const [, month, day] = splitIsoDate(iso);
  const noun = count === 1 ? "bill" : "bills";
  return `${day} ${LONG_MONTHS[month - 1]}, ${count} ${noun}`;
}

// The heading of an agenda group: "Sat, 5 Dec".
export function agendaDateLabel(iso: string): string {
  const [year, month, day] = splitIsoDate(iso);
  return `${SHORT_WEEKDAYS[weekdayOf(year, month, day)]}, ${day} ${SHORT_MONTHS[month - 1]}`;
}
