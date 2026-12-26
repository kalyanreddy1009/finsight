// Server times are UTC instants. They are shown in the user's local time.
const UNKNOWN_TIME = "at an unknown time";

const DAY: Intl.DateTimeFormatOptions = { day: "numeric", month: "short" };
const TIME: Intl.DateTimeFormatOptions = { hour: "numeric", minute: "2-digit", hour12: true };

// The year is shown only when it is not the current one.
function format(iso: string, options: Intl.DateTimeFormatOptions, now: Date): string {
  const date = new Date(iso);
  if (Number.isNaN(date.getTime())) {
    return UNKNOWN_TIME;
  }
  const year = date.getFullYear() === now.getFullYear() ? undefined : "numeric";
  return new Intl.DateTimeFormat("en-IN", { ...options, year }).format(date);
}

export function formatDay(iso: string, now: Date = new Date()): string {
  return format(iso, DAY, now);
}

export function formatMoment(iso: string, now: Date = new Date()): string {
  return format(iso, { ...DAY, ...TIME }, now);
}
