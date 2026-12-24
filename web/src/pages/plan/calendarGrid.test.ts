import { describe, expect, it } from "vitest";
import type { BillOccurrence } from "../../api/recurring";
import { agendaDateLabel, dayLabel, groupByDate, monthGrid } from "./calendarGrid";

function occurrence(overrides: Partial<BillOccurrence> & Pick<BillOccurrence, "rule_id" | "due_date">): BillOccurrence {
  return {
    merchant_name: overrides.rule_id,
    amount_minor: 49900,
    frequency: "MONTHLY",
    is_overdue: false,
    is_mandatory: true,
    is_price_creep: false,
    price_change_bps: null,
    ...overrides,
  };
}

describe("monthGrid", () => {
  it("starts a Monday-first grid on the 1st when the month begins on Monday", () => {
    // June 2026 begins on a Monday and has 30 days: five weeks, the last one ending in blanks.
    const weeks = monthGrid("2026-06");
    expect(weeks).toHaveLength(5);
    expect(weeks[0]).toEqual(["2026-06-01", "2026-06-02", "2026-06-03", "2026-06-04", "2026-06-05", "2026-06-06", "2026-06-07"]);
    expect(weeks[4]).toEqual(["2026-06-29", "2026-06-30", null, null, null, null, null]);
  });

  it("leads with six blanks when the month begins on Sunday", () => {
    // November 2026 begins on a Sunday, so Monday to Saturday before it are blanks. It runs to six weeks.
    const weeks = monthGrid("2026-11");
    expect(weeks).toHaveLength(6);
    expect(weeks[0]).toEqual([null, null, null, null, null, null, "2026-11-01"]);
    expect(weeks[5]).toEqual(["2026-11-30", null, null, null, null, null, null]);
  });

  it("gives a leap February its 29th day", () => {
    // February 2028 begins on a Tuesday and has 29 days.
    const weeks = monthGrid("2028-02");
    expect(weeks[0]).toEqual([null, "2028-02-01", "2028-02-02", "2028-02-03", "2028-02-04", "2028-02-05", "2028-02-06"]);
    expect(weeks[4]).toEqual(["2028-02-28", "2028-02-29", null, null, null, null, null]);
  });

  it("fills exactly four weeks for a 28-day February that begins on Monday", () => {
    // February 2027 begins on a Monday and has 28 days: no blanks at all.
    const weeks = monthGrid("2027-02");
    expect(weeks).toHaveLength(4);
    expect(weeks[3]).toEqual(["2027-02-22", "2027-02-23", "2027-02-24", "2027-02-25", "2027-02-26", "2027-02-27", "2027-02-28"]);
  });

  it("lists every day of the month exactly once, in weeks of seven", () => {
    const days = monthGrid("2026-12").flat().filter((cell): cell is string => cell !== null);
    expect(days).toHaveLength(31);
    expect(days[0]).toBe("2026-12-01");
    expect(days[30]).toBe("2026-12-31");
    expect(monthGrid("2026-12").every((week) => week.length === 7)).toBe(true);
  });
});

describe("groupByDate", () => {
  it("groups occurrences by due date in the order the backend sent them", () => {
    const groups = groupByDate([
      occurrence({ rule_id: "a", due_date: "2026-12-05" }),
      occurrence({ rule_id: "b", due_date: "2026-12-05" }),
      occurrence({ rule_id: "c", due_date: "2026-12-09" }),
    ]);
    expect(groups.map((group) => group.date)).toEqual(["2026-12-05", "2026-12-09"]);
    expect(groups[0]?.items.map((item) => item.rule_id)).toEqual(["a", "b"]);
    expect(groups[1]?.items.map((item) => item.rule_id)).toEqual(["c"]);
  });

  it("keeps a weekly bill's repeated dates as separate groups", () => {
    const groups = groupByDate([
      occurrence({ rule_id: "gym", due_date: "2026-12-05" }),
      occurrence({ rule_id: "gym", due_date: "2026-12-12" }),
    ]);
    expect(groups.map((group) => group.date)).toEqual(["2026-12-05", "2026-12-12"]);
  });

  it("returns no groups for no items", () => {
    expect(groupByDate([])).toEqual([]);
  });
});

describe("dayLabel", () => {
  it("names the day and says a single bill in the singular", () => {
    expect(dayLabel("2026-12-05", 1)).toBe("5 December, 1 bill");
  });

  it("names the day and says several bills in the plural", () => {
    expect(dayLabel("2026-12-05", 2)).toBe("5 December, 2 bills");
  });
});

describe("agendaDateLabel", () => {
  it("names the weekday, day and short month without a timezone shift", () => {
    // 5 December 2026 is a Saturday.
    expect(agendaDateLabel("2026-12-05")).toBe("Sat, 5 Dec");
  });
});
