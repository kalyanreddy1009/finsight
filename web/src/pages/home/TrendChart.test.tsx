import { act, render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it } from "vitest";
import type { InsightsSummary } from "../../api/types";
import { TrendChart } from "./TrendChart";

const summary: InsightsSummary = {
  as_of: "2026-11-12",
  month: "2026-11",
  income_minor: 9000000,
  expense_minor: 2500000,
  net_minor: 6500000,
  previous_expense_minor: 3125000,
  split: { essential_minor: 0, optional_minor: 0, uncategorized_minor: 0 },
  categories: [],
  highlights: [],
  trend: [
    { year_month: "2026-09", income_minor: 9000000, expense_minor: 2600000 },
    { year_month: "2026-10", income_minor: 8000000, expense_minor: 3125000 },
    { year_month: "2026-11", income_minor: 9500000, expense_minor: 2500000 },
  ],
};

const SEPT = "September 2026: Income ₹90,000.00 · Spending ₹26,000.00";
const OCT = "October 2026: Income ₹80,000.00 · Spending ₹31,250.00";
const NOV = "November 2026: Income ₹95,000.00 · Spending ₹25,000.00";

// The active month's tooltip text; empty when no month is active. Nothing else prints values.
function readout(): string {
  return screen.queryByRole("tooltip")?.textContent ?? "";
}

function target(name: string): HTMLElement {
  return screen.getByRole("button", { name });
}

describe("TrendChart interaction", () => {
  it("prints no values until a month is hovered or focused", () => {
    render(<TrendChart summary={summary} />);

    expect(readout()).toBe("");
    expect(document.querySelector(".trend-readout, .trend-values, .trend-value")).toBeNull();
  });

  it("gives every month an accessible name with the same text", () => {
    render(<TrendChart summary={summary} />);

    expect(screen.getAllByRole("button")).toHaveLength(3);
    expect(target(SEPT)).toBeTruthy();
  });

  it("shows the month on hover and clears it on pointer leave", async () => {
    const user = userEvent.setup();
    render(<TrendChart summary={summary} />);

    await user.hover(target(OCT));
    expect(readout()).toContain("October 2026");
    await user.unhover(target(OCT));

    expect(readout()).toBe("");
  });

  it("exposes the summary once: svg hidden, buttons grouped under the description", () => {
    render(<TrendChart summary={summary} />);

    expect(document.querySelector("svg.trend-chart")?.getAttribute("aria-hidden")).toBe("true");
    expect(screen.queryByRole("img")).toBeNull();
    expect(screen.getByRole("group", { name: /^Income and spending for the last 3 months/ })).toBeTruthy();
  });

  it("falls back to the focused month when the pointer leaves", async () => {
    const user = userEvent.setup();
    render(<TrendChart summary={summary} />);
    target(SEPT).focus();

    await user.hover(target(OCT));
    expect(readout()).toContain("October 2026");
    await user.unhover(target(OCT));

    expect(readout()).toContain("September 2026");
  });

  it("shows the focused month and follows the keyboard", async () => {
    const user = userEvent.setup();
    render(<TrendChart summary={summary} />);

    await user.tab();

    expect(target(NOV)).toBe(document.activeElement);
    await user.keyboard("{ArrowLeft}");
    expect(readout()).toContain("October 2026");
  });

  it("dims the other months while one is active", async () => {
    const user = userEvent.setup();
    render(<TrendChart summary={summary} />);

    await user.hover(target(SEPT));

    expect(document.querySelectorAll(".trend-month.is-dim")).toHaveLength(2);
    expect(document.querySelectorAll(".trend-month.is-active")).toHaveLength(1);
  });

  it("moves with arrow keys, Home and End, and Escape returns to the default", async () => {
    const user = userEvent.setup();
    render(<TrendChart summary={summary} />);
    target(NOV).focus();

    await user.keyboard("{Home}");
    expect(readout()).toContain("September 2026");
    expect(target(SEPT)).toBe(document.activeElement);
    await user.keyboard("{ArrowRight}");
    expect(readout()).toContain("October 2026");
    await user.keyboard("{ArrowRight}{ArrowRight}");
    expect(readout()).toContain("November 2026");
    await user.keyboard("{End}");
    expect(readout()).toContain("November 2026");
    await user.keyboard("{Home}{Escape}");
    expect(readout()).toBe("");
  });

  it("is a single tab stop", async () => {
    const user = userEvent.setup();
    render(
      <>
        <button type="button">before</button>
        <TrendChart summary={summary} />
        <button type="button">after</button>
      </>,
    );
    const stops = screen.getAllByRole("button").filter((el) => el.tabIndex === 0);

    expect(stops).toHaveLength(3);
    await user.tab();
    await user.tab();
    expect(document.activeElement).toBe(target(NOV));
    await user.tab();
    expect(document.activeElement).toBe(screen.getByRole("button", { name: "after" }));
  });

  it("renders no readout or targets without data", () => {
    render(<TrendChart summary={{ ...summary, trend: [] }} />);

    expect(screen.queryAllByRole("button")).toHaveLength(0);
  });

  it("shows a glass tooltip with the month name when a month is focused", () => {
    render(<TrendChart summary={summary} />);

    act(() => target(OCT).focus());

    const tooltip = screen.getByRole("tooltip");
    expect(tooltip.textContent).toContain("October 2026");
    expect(target(OCT).getAttribute("aria-describedby")).toBe(tooltip.id);
  });

  it("shows the tooltip on hover and hides it when the pointer leaves", async () => {
    const user = userEvent.setup();
    render(<TrendChart summary={summary} />);

    await user.hover(target(SEPT));
    expect(screen.getByRole("tooltip").textContent).toContain("September 2026");
    await user.unhover(target(SEPT));

    expect(screen.queryByRole("tooltip")).toBeNull();
  });

  it("hides the tooltip on Escape", async () => {
    const user = userEvent.setup();
    render(<TrendChart summary={summary} />);
    act(() => target(NOV).focus());
    expect(screen.getByRole("tooltip")).toBeTruthy();

    await user.keyboard("{Escape}");

    expect(screen.queryByRole("tooltip")).toBeNull();
  });

  it("moves the tooltip to the new month when the keyboard moves focus", async () => {
    const user = userEvent.setup();
    render(<TrendChart summary={summary} />);
    placeAt(target(SEPT), 100);
    placeAt(target(OCT), 300);
    act(() => target(SEPT).focus());
    const before = screen.getByRole("tooltip").style.left;

    await user.keyboard("{ArrowRight}");

    const tooltip = screen.getByRole("tooltip");
    expect(tooltip.textContent).toContain("October 2026");
    expect(tooltip.style.left).not.toBe(before);
    expect(tooltip.style.left).toBe("325px");
  });

  it("keeps the focused month's tooltip when the pointer leaves another month", async () => {
    const user = userEvent.setup();
    render(<TrendChart summary={summary} />);
    act(() => target(NOV).focus());

    await user.hover(target(SEPT));
    await user.unhover(target(SEPT));

    expect(screen.getByRole("tooltip").textContent).toContain("November 2026");
  });
});

// Gives a target a fixed viewport rectangle so the tooltip has a real anchor to measure in jsdom.
function placeAt(element: HTMLElement, left: number): void {
  const width = 50;
  const rect = { left, right: left + width, top: 300, bottom: 340, width, height: 40, x: left, y: 300, toJSON: () => ({}) };
  Object.defineProperty(element, "getBoundingClientRect", { value: () => rect, configurable: true });
}
