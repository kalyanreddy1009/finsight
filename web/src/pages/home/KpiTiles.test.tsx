import { render, screen } from "@testing-library/react";
import { describe, expect, it } from "vitest";
import { KpiTiles, savingsContext, savingsTone, spendPercentOfIncome, spendingContext } from "./KpiTiles";

describe("KPI tile helpers", () => {
  it("rounds spending as a percent of income half up, using whole paise", () => {
    expect(spendPercentOfIncome(250050, 900000)).toBe(28);
    expect(spendPercentOfIncome(1, 2)).toBe(50);
    expect(spendPercentOfIncome(2, 3)).toBe(67);
    expect(spendPercentOfIncome(0, 900000)).toBe(0);
    expect(spendPercentOfIncome(-45000, 900000)).toBe(0);
  });

  it("has no percent when no income is recorded", () => {
    expect(spendPercentOfIncome(250050, 0)).toBeNull();
    expect(spendingContext(250050, 0)).toBe("No income recorded this month to compare");
    expect(spendingContext(0, 0)).toBe("No spending recorded this month yet");
  });

  it("says saved or overspent by the difference between income and spending", () => {
    expect(savingsContext(250050, 900000)).toBe("Saved ₹6,499.50");
    expect(savingsContext(900000, 250050)).toBe("Overspent ₹6,499.50");
    expect(savingsContext(500000, 500000)).toBe("Saved ₹0.00");
  });

  it("tones the savings line positive when saved and negative when overspent", () => {
    expect(savingsTone(250050, 900000)).toBe("is-positive");
    expect(savingsTone(500000, 500000)).toBe("is-positive");
    expect(savingsTone(900000, 250050)).toBe("is-negative");
  });
});

describe("KpiTiles position panel", () => {
  it("is one panel with net worth above a hairline and the month group below it", () => {
    const { container } = render(<KpiTiles netWorthMinor={100} monthExpenseMinor={250050} monthIncomeMinor={900000} />);

    expect(container.querySelectorAll("section.card.position-card")).toHaveLength(1);
    expect(container.querySelector(".position-net-worth .kpi-tile")?.textContent).toContain("Net Worth");
    expect(container.querySelector(".position-month")).not.toBeNull();
  });

  it("scales each dual-bar fill against the larger month amount", () => {
    const { container } = render(<KpiTiles netWorthMinor={100} monthExpenseMinor={250050} monthIncomeMinor={900000} />);

    const spending = container.querySelector(".dual-fill.dual-spending") as HTMLElement;
    const income = container.querySelector(".dual-fill.dual-income") as HTMLElement;
    expect(parseFloat(spending.style.transform.slice("scaleX(".length))).toBeCloseTo(250050 / 900000, 5);
    expect(income.style.transform).toBe("scaleX(1)");
  });

  it("leaves both fills empty when neither month amount is recorded", () => {
    const { container } = render(<KpiTiles netWorthMinor={100} monthExpenseMinor={0} monthIncomeMinor={0} />);

    expect((container.querySelector(".dual-fill.dual-spending") as HTMLElement).style.transform).toBe("scaleX(0)");
    expect((container.querySelector(".dual-fill.dual-income") as HTMLElement).style.transform).toBe("scaleX(0)");
  });
});

describe("KpiTiles", () => {
  it("renders three labelled tiles with amounts and the context lines", () => {
    const { container } = render(<KpiTiles netWorthMinor={12345650} monthExpenseMinor={250050} monthIncomeMinor={900000} />);

    expect(container.querySelectorAll(".position-card .kpi-tile")).toHaveLength(3);
    expect(screen.getByText("Net Worth")).toBeTruthy();
    expect(screen.getByText("₹1,23,456.50")).toBeTruthy();
    expect(screen.getByText("This Month's Spending")).toBeTruthy();
    expect(screen.getByText("₹2,500.50")).toBeTruthy();
    expect(screen.getByText("28% of this month's income")).toBeTruthy();
    expect(screen.getByText("This Month's Income")).toBeTruthy();
    expect(screen.getByText("₹9,000.00")).toBeTruthy();
    expect(screen.getByText("Saved ₹6,499.50")).toBeTruthy();
  });

  it("shows no context line under net worth", () => {
    const { container } = render(<KpiTiles netWorthMinor={100} monthExpenseMinor={0} monthIncomeMinor={0} />);

    const netWorthTile = container.querySelector(".kpi-tile") as HTMLElement;
    expect(netWorthTile.querySelectorAll(".kpi-context")).toHaveLength(0);
  });

  it("adds the tone class to the income context line only", () => {
    const { container } = render(<KpiTiles netWorthMinor={100} monthExpenseMinor={900000} monthIncomeMinor={250050} />);

    const contexts = container.querySelectorAll(".kpi-context");
    expect(contexts).toHaveLength(2);
    expect(contexts[0]?.classList.contains("is-positive")).toBe(false);
    expect(contexts[0]?.classList.contains("is-negative")).toBe(false);
    expect(contexts[1]?.classList.contains("is-negative")).toBe(true);
    expect(contexts[1]?.textContent).toBe("Overspent ₹6,499.50");
  });
});
