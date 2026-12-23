import { describe, expect, it } from "vitest";
import { sourcesLine } from "./toolLabels";

describe("sourcesLine", () => {
  it("names each source once, in the order it was used", () => {
    const used = [
      { name: "search_merchants", ok: true },
      { name: "spending_by_merchant", ok: true },
      { name: "spending_by_merchant", ok: true },
    ];
    expect(sourcesLine(used)).toBe("Looked up: Merchants, Spending by merchant");
  });

  it("leaves out lookups that failed", () => {
    const used = [
      { name: "budgets", ok: false },
      { name: "bills", ok: true },
    ];
    expect(sourcesLine(used)).toBe("Looked up: Bills");
  });

  it("says so when nothing was looked up successfully", () => {
    expect(sourcesLine([])).toBe("Answered without looking up your data");
    expect(sourcesLine([{ name: "goals", ok: false }])).toBe("Answered without looking up your data");
  });

  it("does not show an internal name for a tool it does not know", () => {
    expect(sourcesLine([{ name: "new_tool", ok: true }])).toBe("Looked up: Other data");
  });
});
