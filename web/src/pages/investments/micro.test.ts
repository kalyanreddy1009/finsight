import { describe, expect, it } from "vitest";
import { formatPrice, formatUnits, microToInput, parseMicro } from "./micro";

describe("micro-units", () => {
  it("converts decimal text exactly, without floats", () => {
    expect(parseMicro("1.000001")).toEqual({ micro: 1_000_001 });
    expect(parseMicro("0.1")).toEqual({ micro: 100_000 });
    expect(parseMicro("₹1,23,456.789")).toEqual({ micro: 123_456_789_000 });
    expect(parseMicro("9007199254.740991")).toEqual({ micro: Number.MAX_SAFE_INTEGER });
  });

  it("rejects more than 6 decimals, bad text and values too large to hold exactly", () => {
    expect(parseMicro("1.1234567")).toEqual({ error: "Use 6 decimal places or fewer." });
    expect(parseMicro("-1")).toEqual({ error: "Enter a number, such as 12.5." });
    expect(parseMicro("")).toEqual({ error: "Enter a number, such as 12.5." });
    expect(parseMicro("9007199254.740992")).toEqual({ error: "That number is too large to save exactly." });
  });

  it("refuses a comma used for decimals but keeps Indian and Western grouping", () => {
    expect(parseMicro("12,50")).toEqual({ error: "Enter a number, such as 12.5." });
    expect(parseMicro("1,00,000")).toEqual({ micro: 100_000_000_000 });
    expect(parseMicro("12,345.50")).toEqual({ micro: 12_345_500_000 });
    expect(parseMicro("1,234")).toEqual({ micro: 1_234_000_000 });
  });

  it("formats units and prices", () => {
    expect(formatUnits(123_456_500_000)).toBe("1,23,456.5");
    expect(formatUnits(2_000_000)).toBe("2");
    expect(formatPrice(45_000_000)).toBe("₹45.00");
    expect(formatPrice(45_123_400)).toBe("₹45.1234");
    expect(microToInput(123_456_500_000)).toBe("123456.5");
  });
});
