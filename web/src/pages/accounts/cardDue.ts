import type { Account } from "../../api/types";
import { isCardSubtype } from "./accountOptions";

export interface CardDue {
  text: string;
  // Due within three days, counting today: the row draws it in the warning colour.
  soon: boolean;
}

const SOON_DAYS = 3;
const MS_PER_DAY = 86_400_000;
const DAY_MONTH = new Intl.DateTimeFormat("en-IN", { day: "numeric", month: "short" });

// A day of a month, where a day past the month's end (31 in February) means its last day.
function monthDate(year: number, month: number, day: number): Date {
  const first = new Date(year, month, 1);
  const lastDay = new Date(first.getFullYear(), first.getMonth() + 1, 0).getDate();
  return new Date(first.getFullYear(), first.getMonth(), Math.min(day, lastDay));
}

// Calendar days between two local dates. Counted in UTC so a daylight-saving shift never miscounts a day.
function daysBetween(from: Date, to: Date): number {
  const utc = (date: Date) => Date.UTC(date.getFullYear(), date.getMonth(), date.getDate());
  return Math.round((utc(to) - utc(from)) / MS_PER_DAY);
}

// The first occurrence of a day of the month on or after `date`.
function nextOnOrAfter(day: number, date: Date): Date {
  const candidate = monthDate(date.getFullYear(), date.getMonth(), day);
  return candidate < date ? monthDate(date.getFullYear(), date.getMonth() + 1, day) : candidate;
}

// The first occurrence of a day of the month strictly after `date`.
function nextAfter(day: number, date: Date): Date {
  const candidate = monthDate(date.getFullYear(), date.getMonth(), day);
  return candidate <= date ? monthDate(date.getFullYear(), date.getMonth() + 1, day) : candidate;
}

// The latest occurrence of a day of the month on or before `date`.
function lastOnOrBefore(day: number, date: Date): Date {
  const candidate = monthDate(date.getFullYear(), date.getMonth(), day);
  return candidate > date ? monthDate(date.getFullYear(), date.getMonth() - 1, day) : candidate;
}

function whenText(days: number): string {
  if (days === 0) {
    return "today";
  }
  if (days === 1) {
    return "tomorrow";
  }
  return `in ${days} days`;
}

function paymentDue(due: Date, today: Date): CardDue {
  const days = daysBetween(today, due);
  return { text: `Payment due ${DAY_MONTH.format(due)} · ${whenText(days)}`, soon: days <= SOON_DAYS };
}

// The next card payment, or null when there is nothing owed or no due day. Uses local calendar dates only.
// With a billing day, the due date of the last bill decides; once that bill's due date has passed, the row
// shows the next bill instead, because the statement for it has not closed yet.
export function cardDue(account: Account, today: Date): CardDue | null {
  const dueDay = account.due_day;
  if (dueDay === null || !isCardSubtype(account.account_subtype) || !account.is_active || account.current_balance_minor >= 0) {
    return null;
  }
  const now = new Date(today.getFullYear(), today.getMonth(), today.getDate());
  if (account.billing_day === null) {
    return paymentDue(nextOnOrAfter(dueDay, now), now);
  }
  const due = nextAfter(dueDay, lastOnOrBefore(account.billing_day, now));
  if (due >= now) {
    return paymentDue(due, now);
  }
  const nextBill = nextAfter(account.billing_day, now);
  return { text: `Next bill closes ${DAY_MONTH.format(nextBill)} · ${whenText(daysBetween(now, nextBill))}`, soon: false };
}
