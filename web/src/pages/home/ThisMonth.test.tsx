import { render, screen, within } from "@testing-library/react";
import { describe, expect, it } from "vitest";
import { ThisMonth } from "./ThisMonth";

function row(label: string): HTMLElement {
  return screen.getByText(label).closest(".month-row") as HTMLElement;
}

describe("ThisMonth", () => {
  it("shows spent, income and net worth as whole-rupee metrics with one context line each", () => {
    render(<ThisMonth netWorthMinor={12345650} monthExpenseMinor={4200000} monthIncomeMinor={10000000} />);

    expect(within(row("Spent this month")).getByText("₹42,000")).toBeTruthy();
    expect(within(row("Spent this month")).getByText("42% of income")).toBeTruthy();
    expect(within(row("Income this month")).getByText("₹1,00,000")).toBeTruthy();
    const saved = within(row("Income this month")).getByText("Saved ₹58,000");
    expect(saved.classList.contains("month-saved")).toBe(true);
    expect(within(row("Net worth")).getByText("₹1,23,456")).toBeTruthy();
  });

  it("says Nothing yet, quietly, when spending and income are zero", () => {
    render(<ThisMonth netWorthMinor={500000} monthExpenseMinor={0} monthIncomeMinor={0} />);

    for (const label of ["Spent this month", "Income this month"]) {
      const note = within(row(label)).getByText("Nothing yet");
      expect(note.classList.contains("is-quiet")).toBe(true);
    }
    expect(within(row("Net worth")).queryByText("Nothing yet")).toBeNull();
  });

  it("does not claim savings when spending is at or above income", () => {
    render(<ThisMonth netWorthMinor={0} monthExpenseMinor={900000} monthIncomeMinor={900000} />);

    expect(within(row("Income this month")).getByText("Nothing saved yet")).toBeTruthy();
    expect(within(row("Spent this month")).getByText("100% of income")).toBeTruthy();
  });

  it("shows the overspend in the negative colour when spending is above income", () => {
    render(<ThisMonth netWorthMinor={0} monthExpenseMinor={1050000} monthIncomeMinor={1000000} />);

    const overspent = within(row("Income this month")).getByText("Overspent ₹500");
    expect(overspent.classList.contains("month-overspent")).toBe(true);
    expect(within(row("Income this month")).queryByText("Nothing saved yet")).toBeNull();
  });

  it("does not call a gap of less than a rupee overspending", () => {
    render(<ThisMonth netWorthMinor={0} monthExpenseMinor={1000050} monthIncomeMinor={1000000} />);

    expect(within(row("Income this month")).getByText("Nothing saved yet")).toBeTruthy();
  });

  it("draws no progress bars", () => {
    const { container } = render(<ThisMonth netWorthMinor={1} monthExpenseMinor={1} monthIncomeMinor={2} />);

    expect(container.querySelector("progress, [role=progressbar], .dual-track")).toBeNull();
  });
});
