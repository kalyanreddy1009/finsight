import { describe, expect, it } from "vitest";
import { EXAMPLE_PER_DAY, EXAMPLE_SAFE, EXAMPLE_SENTENCE, EXAMPLE_SLABS } from "./example";

describe("home page example", () => {
  it("adds up: the slabs that are set aside and the result make the whole of the cash", () => {
    const [cash, ...rest] = EXAMPLE_SLABS;
    expect(cash!.height).toBe(1);
    expect(rest.reduce((sum, slab) => sum + slab.height, 0)).toBeCloseTo(1);
  });

  it("divides to a whole number of rupees, so the figure shown is exact", () => {
    expect(EXAMPLE_SAFE).toBe(21_600);
    expect(Number.isInteger(EXAMPLE_PER_DAY)).toBe(true);
  });

  it("says in words what the picture shows, for people who cannot see it", () => {
    expect(EXAMPLE_SENTENCE).toBe(
      "An example with made-up figures: ₹62,400 in cash, less ₹14,200 for card dues, ₹18,600 for bills, ₹8,000 for goals, leaves ₹21,600. Over 18 days that is ₹1,200 a day.",
    );
  });
});
