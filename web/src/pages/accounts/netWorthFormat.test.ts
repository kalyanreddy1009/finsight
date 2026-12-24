import { describe, expect, it } from "vitest";
import type { NetWorthPoint } from "../../api/types";
import {
  axisDomain,
  describeNetWorth,
  formatAxisLabel,
  monthLongLabel,
  netWorthCaption,
  plotCoordinates,
} from "./netWorthFormat";

function point(month: string, netWorthMinor: number): NetWorthPoint {
  return {
    month,
    date: `${month}-28`,
    assets_minor: netWorthMinor + 100000,
    liabilities_minor: -100000,
    net_worth_minor: netWorthMinor,
  };
}

describe("formatAxisLabel", () => {
  it.each([
    ["zero", 0, "₹0"],
    ["a negative amount under one rupee reads as zero", -50, "₹0"],
    ["whole rupees below 1,000", 95000, "₹950"],
    ["thousands", 4500000, "₹45K"],
    ["99,499 rupees stays in thousands", 9949900, "₹99K"],
    ["99,500 rupees rounds up to a lakh", 9950000, "₹1L"],
    ["99,950 rupees rounds to ₹1L, not ₹100K", 9995000, "₹1L"],
    ["ten lakh", 100000000, "₹10L"],
    ["lakhs with one decimal", 125000000, "₹12.5L"],
    ["9,995,000 rupees rounds up to a crore", 999500000, "₹1Cr"],
    ["crores with one decimal", 1200000000, "₹1.2Cr"],
    ["negative lakhs carry a minus sign", -30000000, "−₹3L"],
  ])("labels %s", (_name, minor, expected) => {
    expect(formatAxisLabel(minor)).toBe(expected);
  });

  it("rejects amounts that are not safe integers", () => {
    expect(() => formatAxisLabel(1.5)).toThrow(RangeError);
  });
});

describe("axisDomain", () => {
  it.each([
    ["all positive", [300000, 500000], { min: 0, max: 500000 }],
    ["all negative", [-300000, -500000], { min: -500000, max: 0 }],
    ["mixed", [-200000, 800000], { min: -200000, max: 800000 }],
    ["all equal and positive", [700000, 700000], { min: 0, max: 700000 }],
    ["all zero", [0, 0], { min: 0, max: 1 }],
    ["no values", [], { min: 0, max: 1 }],
  ])("includes zero for %s", (_name, values, expected) => {
    expect(axisDomain(values)).toEqual(expected);
  });
});

describe("plotCoordinates", () => {
  const width = 600;
  const height = 140;
  it.each([
    ["all positive", [300000, 500000]],
    ["all negative", [-300000, -500000]],
    ["mixed", [-200000, 800000, 0]],
    ["all equal", [700000, 700000, 700000]],
    ["all zero", [0, 0]],
  ])("keeps every coordinate finite and zero inside the plot for %s", (_name, values) => {
    const domain = axisDomain(values);
    const { points, zeroY } = plotCoordinates(values, domain, width, height);

    expect(points).toHaveLength(values.length);
    for (const { x, y } of points) {
      expect(Number.isFinite(x)).toBe(true);
      expect(Number.isFinite(y)).toBe(true);
      expect(y).toBeGreaterThanOrEqual(0);
      expect(y).toBeLessThanOrEqual(height);
    }
    expect(Number.isFinite(zeroY)).toBe(true);
    expect(zeroY).toBeGreaterThanOrEqual(0);
    expect(zeroY).toBeLessThanOrEqual(height);
  });

  it("plots a negative value below the zero line", () => {
    const values = [-200000, 800000];
    const { points, zeroY } = plotCoordinates(values, axisDomain(values), 600, 140);

    expect(points[0]?.y).toBeGreaterThan(zeroY);
    expect(points[1]?.y).toBeLessThan(zeroY);
  });

  it("spans the full width from the first point to the last", () => {
    const values = [1, 2, 3];
    const { points } = plotCoordinates(values, axisDomain(values), 600, 140);

    expect(points[0]?.x).toBe(0);
    expect(points[2]?.x).toBe(600);
  });
});

describe("netWorthCaption", () => {
  it("names the month whose end it compares with, and says up", () => {
    const points = [point("2026-10", 800000), point("2026-11", 2000000)];

    expect(netWorthCaption(points)).toBe("Up ₹12,000 since the end of October");
  });

  it("says down with the size of the fall", () => {
    const points = [point("2026-10", 800000), point("2026-11", 765999)];

    expect(netWorthCaption(points)).toBe("Down ₹340 since the end of October");
  });

  it("says no change when the difference is under a rupee", () => {
    const points = [point("2026-10", 800000), point("2026-11", 800050)];

    expect(netWorthCaption(points)).toBe("No change since the end of October");
  });

  it("says history starts this month with one point", () => {
    expect(netWorthCaption([point("2026-11", 800000)])).toBe("History starts this month");
  });
});

describe("monthLongLabel and describeNetWorth", () => {
  it("names a month with its year", () => {
    expect(monthLongLabel("2026-10")).toBe("October 2026");
  });

  it("describes the start, the end and the direction in one sentence", () => {
    const points = [point("2026-09", 700000), point("2026-10", 800000), point("2026-11", 650000)];

    expect(describeNetWorth(points)).toBe(
      "Net worth by month-end, from ₹7,000.00 in September 2026 to ₹6,500.00 in November 2026, down.",
    );
  });
});
