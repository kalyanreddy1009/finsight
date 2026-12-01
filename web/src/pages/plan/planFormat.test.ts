import { describe, expect, it } from "vitest";
import { fyForDate, fyLabel, fyOptions } from "./taxForm";
import {
  budgetLineFor,
  daysUntil,
  formatMonthYear,
  formatShortDate,
  formatPlanDate,
  frequencyLabel,
  limitStatusFor,
  monthKeyOf,
  monthLabel,
  shiftMonth,
  statusWordsFor,
  usedPercent,
} from "./planFormat";

describe("financial year from a date", () => {
  it("keeps 31 March in the year that started the previous April", () => {
    expect(fyForDate(new Date(2026, 2, 31))).toBe(2025);
  });

  it("starts a new financial year on 1 April", () => {
    expect(fyForDate(new Date(2026, 3, 1))).toBe(2026);
  });

  it("labels a financial year with a two digit end year", () => {
    expect(fyLabel(2026)).toBe("FY 2026–27");
    expect(fyLabel(2099)).toBe("FY 2099–00");
  });

  it("offers the current year and the two before it", () => {
    expect(fyOptions(2026).map((option) => option.value)).toEqual(["2026", "2025", "2024"]);
  });
});

describe("month keys", () => {
  it("uses the local calendar month as YYYY-MM", () => {
    expect(monthKeyOf(new Date(2026, 10, 13))).toBe("2026-11");
  });

  it("moves across year boundaries in both directions", () => {
    expect(shiftMonth("2026-12", 1)).toBe("2027-01");
    expect(shiftMonth("2027-01", -1)).toBe("2026-12");
  });

  it("names the month in en-IN style", () => {
    expect(monthLabel("2026-12")).toBe("December 2026");
  });
});

describe("dates and labels", () => {
  it("formats a due date without a timezone shift", () => {
    expect(formatPlanDate("2026-12-05")).toBe("5 Dec 2026");
  });

  it("returns a malformed date unchanged", () => {
    expect(formatPlanDate("5/12/2026")).toBe("5/12/2026");
  });

  it("names the frequency in words", () => {
    expect(frequencyLabel("MONTHLY")).toBe("Monthly");
    expect(frequencyLabel("QUARTERLY")).toBe("Quarterly");
  });
});

describe("limit status", () => {
  it("reports near limit at or above the alert threshold", () => {
    expect(limitStatusFor(80, 100, 80)).toBe("near");
    expect(limitStatusFor(79, 100, 80)).toBe("ok");
  });

  it("reports over limit above the limit, even without a threshold", () => {
    expect(limitStatusFor(101, 100, null)).toBe("over");
    expect(limitStatusFor(100, 100, null)).toBe("ok");
  });

  it("gives words for near and over, and none when ok", () => {
    expect(statusWordsFor("near")).toBe("Near limit");
    expect(statusWordsFor("over")).toBe("Over limit");
    expect(statusWordsFor("ok")).toBeNull();
  });
});

describe("progress percent", () => {
  it("rounds the share used and caps the bar at 100", () => {
    expect(usedPercent(4200000, 5000000)).toBe(84);
    expect(usedPercent(7000000, 5000000)).toBe(100);
  });

  it("handles a zero limit without dividing", () => {
    expect(usedPercent(0, 0)).toBe(0);
    expect(usedPercent(100, 0)).toBe(100);
  });
});

describe("budget summary line", () => {
  it("shows the share used and what is left", () => {
    expect(budgetLineFor(4200000, 5000000)).toBe("84% used · ₹8,000.00 left");
  });

  it("shows the share past 100 and how far over the limit", () => {
    expect(budgetLineFor(5350000, 5000000)).toBe("107% used · ₹3,500.00 over");
  });

  it("treats spending exactly at the limit as nothing left", () => {
    expect(budgetLineFor(5000000, 5000000)).toBe("100% used · ₹0.00 left");
  });

  it("handles a zero limit without dividing", () => {
    expect(budgetLineFor(0, 0)).toBe("0% used · ₹0.00 left");
    expect(budgetLineFor(100, 0)).toBe("100% used · ₹1.00 over");
  });
});

describe("short dates", () => {
  it("formats the chip date and the goal month without a year or day", () => {
    expect(formatShortDate("2026-12-05")).toBe("5 Dec");
    expect(formatMonthYear("2027-03-31")).toBe("Mar 2027");
    expect(formatShortDate("garbage")).toBe("garbage");
  });

  it("counts calendar days from today, negative once past", () => {
    const today = new Date(2026, 11, 1, 23, 30);
    expect(daysUntil("2026-12-01", today)).toBe(0);
    expect(daysUntil("2026-12-04", today)).toBe(3);
    expect(daysUntil("2026-11-29", today)).toBe(-2);
  });
});
