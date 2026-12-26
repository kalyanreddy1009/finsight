import { describe, expect, it } from "vitest";
import { categoryFamily, categoryHueVar } from "./categoryStyle";

describe("categoryFamily", () => {
  it.each([
    ["Food", "food"],
    ["Groceries", "groceries"],
    ["Fuel", "transport"],
    ["Transport", "transport"],
    ["Travel", "travel"],
    ["Shopping", "shopping"],
    ["Utilities", "utilities"],
    ["Rent", "home"],
    ["Homeopathy medicine", "health"],
    ["Mortgage", "home"],
    ["Household help", "home"],
    ["Current bills", "utilities"],
    ["Parental care", "other"],
    ["Insurance", "utilities"],
    ["Health", "health"],
    ["Entertainment", "entertainment"],
    ["Subscriptions", "entertainment"],
    ["Salary", "income"],
    ["Freelance income", "income"],
    ["Other income", "income"],
    ["Investments", "other"],
    ["Uncategorized (Spending)", "other"],
  ])("maps %s to %s", (name, family) => {
    expect(categoryFamily(name)).toBe(family);
  });

  it("treats a missing category as other", () => {
    expect(categoryFamily(null)).toBe("other");
    expect(categoryFamily(undefined)).toBe("other");
  });

  it("names the hue token", () => {
    expect(categoryHueVar("food")).toBe("var(--cat-food)");
  });
});
