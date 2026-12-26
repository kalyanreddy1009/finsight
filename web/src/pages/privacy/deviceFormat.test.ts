import { describe, expect, it } from "vitest";
import { formatDay, formatMoment } from "./deviceFormat";

const NOW = new Date(2026, 11, 26, 12, 0);
const local = (year: number, month: number, day: number, hour = 0, minute = 0) =>
  new Date(year, month, day, hour, minute).toISOString();

describe("device dates", () => {
  it("shows a moment in local time without the year when it is this year", () => {
    expect(formatMoment(local(2026, 11, 24, 18, 40), NOW)).toBe("24 Dec, 6:40 pm");
  });

  it("shows a day without the year when it is this year", () => {
    expect(formatDay(local(2026, 11, 1, 9), NOW)).toBe("1 Dec");
  });

  it("adds the year for an earlier year", () => {
    expect(formatMoment(local(2025, 11, 24, 18, 40), NOW)).toBe("24 Dec 2025, 6:40 pm");
    expect(formatDay(local(2025, 11, 1, 9), NOW)).toBe("1 Dec 2025");
  });

  it("says the date is unknown when the value is not a date", () => {
    expect(formatMoment("not a date", NOW)).toBe("at an unknown time");
    expect(formatDay("", NOW)).toBe("at an unknown time");
  });
});
