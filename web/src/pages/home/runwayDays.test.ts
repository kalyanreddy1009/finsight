import { describe, expect, it } from "vitest";
import type { UpcomingBill } from "../../api/types";
import { buildRunway, lastDayLabel, lastDayLongLabel, longDayLabel } from "./runwayDays";

function bill(name: string, date: string, amount: number): UpcomingBill {
  return {
    id: `${name}-${date}`,
    merchant_id: "m",
    merchant_name: name,
    category_id: null,
    expected_amount_minor: amount,
    frequency: "MONTHLY",
    next_expected_date: date,
    is_mandatory: true,
  };
}

describe("buildRunway", () => {
  it("starts on the as-of day and runs for daysRemaining days", () => {
    const days = buildRunway("2026-12-01", 31, []);

    expect(days).toHaveLength(31);
    expect(days[0]?.date).toBe("2026-12-01");
    expect(days[30]?.date).toBe("2026-12-31");
  });

  it("is a single day on the last day of the month", () => {
    const days = buildRunway("2026-12-31", 1, []);

    expect(days.map((day) => day.date)).toEqual(["2026-12-31"]);
    expect(days[0]?.isToday).toBe(true);
  });

  it("crosses no month boundary: a window never extends past daysRemaining", () => {
    const days = buildRunway("2026-02-27", 2, []);

    expect(days.map((day) => day.date)).toEqual(["2026-02-27", "2026-02-28"]);
  });

  it("returns nothing for a zero or negative window", () => {
    expect(buildRunway("2026-12-01", 0, [])).toEqual([]);
    expect(buildRunway("2026-12-01", -3, [])).toEqual([]);
  });

  it("flags only the first day as today and marks Mondays", () => {
    const days = buildRunway("2026-12-01", 8, []);

    expect(days.filter((day) => day.isToday).map((day) => day.date)).toEqual(["2026-12-01"]);
    // 1 Dec 2026 is a Tuesday, so the next Monday is 7 Dec.
    expect(days[0]?.weekday).toBe("Tue");
    expect(days.filter((day) => day.isMonday).map((day) => day.date)).toEqual(["2026-12-07"]);
    expect(days[5]?.weekday).toBe("Sun");
    expect(days[6]?.weekday).toBe("Mon");
    expect(days[6]?.dayOfMonth).toBe(7);
  });

  it("buckets bills onto their due day and sums them", () => {
    const days = buildRunway("2026-12-01", 10, [
      bill("Rent", "2026-12-06", 2000000),
      bill("Internet", "2026-12-06", 59900),
      bill("Gym", "2026-12-03", 150000),
    ]);

    const sixth = days.find((day) => day.date === "2026-12-06");
    expect(sixth?.bills).toEqual([
      { name: "Rent", amountMinor: 2000000 },
      { name: "Internet", amountMinor: 59900 },
    ]);
    expect(sixth?.billsMinor).toBe(2059900);
    expect(days.find((day) => day.date === "2026-12-03")?.billsMinor).toBe(150000);
    expect(days.find((day) => day.date === "2026-12-02")?.bills).toEqual([]);
  });

  it("ignores bills before today and after the window", () => {
    const days = buildRunway("2026-12-10", 5, [
      bill("Overdue", "2026-12-09", 100),
      bill("Later", "2026-12-15", 200),
      bill("Next month", "2027-01-02", 300),
      bill("Last in window", "2026-12-14", 400),
    ]);

    expect(days.reduce((sum, day) => sum + day.billsMinor, 0)).toBe(400);
    expect(days[4]?.bills[0]?.name).toBe("Last in window");
  });
});

describe("runway labels", () => {
  it("names the last day of the as-of month", () => {
    expect(lastDayLabel("2026-12-01")).toBe("31 Dec");
    expect(lastDayLabel("2026-02-10")).toBe("28 Feb");
    expect(lastDayLabel("2028-02-10")).toBe("29 Feb");
    expect(lastDayLongLabel("2026-12-01")).toBe("31 December");
  });

  it("writes a long day label", () => {
    expect(longDayLabel("2026-12-06")).toBe("Sunday 6 December");
    expect(longDayLabel("2026-12-05")).toBe("Saturday 5 December");
  });
});
