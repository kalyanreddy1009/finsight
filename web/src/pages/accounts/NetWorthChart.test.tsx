import { act, fireEvent, render, screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it } from "vitest";
import type { NetWorthPoint } from "../../api/types";
import { NetWorthChart } from "./NetWorthChart";

const points: NetWorthPoint[] = [
  { month: "2026-09", date: "2026-09-30", assets_minor: 1000000, liabilities_minor: -300000, net_worth_minor: 700000 },
  { month: "2026-10", date: "2026-10-31", assets_minor: 1100000, liabilities_minor: -300000, net_worth_minor: 800000 },
  { month: "2026-11", date: "2026-11-30", assets_minor: 1050000, liabilities_minor: -400000, net_worth_minor: 650000 },
];

// Consecutive months from January 2026, with a rising net worth.
function monthsOf(count: number): NetWorthPoint[] {
  return Array.from({ length: count }, (_, index) => {
    const month = `2026-${String(index + 1).padStart(2, "0")}`;
    return { month, date: `${month}-28`, assets_minor: 100000, liabilities_minor: 0, net_worth_minor: 100000 + index * 1000 };
  });
}

const SEPT = "September 2026: net worth ₹7,000.00";
const OCT = "October 2026: net worth ₹8,000.00";
const NOV = "November 2026: net worth ₹6,500.00";

function target(name: string): HTMLElement {
  return screen.getByRole("button", { name });
}

function readout(): string {
  return screen.queryByRole("tooltip")?.textContent ?? "";
}

describe("NetWorthChart targets", () => {
  it("gives every month an accessible name with its net worth", () => {
    render(<NetWorthChart points={points} />);

    expect(screen.getAllByRole("button").map((button) => button.getAttribute("aria-label"))).toEqual([SEPT, OCT, NOV]);
  });

  it("prints no tooltip until a month is focused", () => {
    render(<NetWorthChart points={points} />);

    expect(screen.queryByRole("tooltip")).toBeNull();
  });

  it("shows the month's assets, liabilities as a positive amount, and net worth on focus", () => {
    render(<NetWorthChart points={points} />);

    act(() => target(OCT).focus());

    expect(readout()).toContain("October 2026");
    expect(readout()).toContain("Net worth ₹8,000.00");
    expect(readout()).toContain("You own ₹11,000.00");
    expect(readout()).toContain("You owe ₹3,000.00");
  });

  it("moves with the arrow keys, Home and End", async () => {
    const user = userEvent.setup();
    render(<NetWorthChart points={points} />);

    target(SEPT).focus();
    await user.keyboard("{ArrowRight}");
    expect(readout()).toContain("October 2026");
    await user.keyboard("{ArrowRight}{ArrowRight}");
    expect(readout()).toContain("November 2026");
    await user.keyboard("{Home}");
    expect(readout()).toContain("September 2026");
    await user.keyboard("{End}");
    expect(readout()).toContain("November 2026");
  });

  it("clears the tooltip on Escape", async () => {
    const user = userEvent.setup();
    render(<NetWorthChart points={points} />);

    target(OCT).focus();
    await user.keyboard("{Escape}");

    expect(readout()).toBe("");
  });

  it("moves with ArrowLeft", async () => {
    const user = userEvent.setup();
    render(<NetWorthChart points={points} />);

    target(NOV).focus();
    await user.keyboard("{ArrowLeft}");

    expect(readout()).toContain("October 2026");
  });

  it("focuses a month when it is clicked, so the tooltip cannot stick on iOS", () => {
    render(<NetWorthChart points={points} />);

    fireEvent.click(target(OCT));
    expect(document.activeElement).toBe(target(OCT));
    expect(readout()).toContain("October 2026");

    act(() => target(OCT).blur());

    expect(readout()).toBe("");
  });

  it("closes a tooltip opened by hover when Escape is pressed", async () => {
    const user = userEvent.setup();
    render(<NetWorthChart points={points} />);

    await user.hover(target(OCT));
    expect(readout()).toContain("October 2026");
    await user.keyboard("{Escape}");

    expect(readout()).toBe("");
  });

  it("keeps one month in the tab order, the latest by default", () => {
    render(<NetWorthChart points={points} />);

    const tabStops = screen.getAllByRole("button").filter((button) => button.tabIndex === 0);
    expect(tabStops.map((button) => button.getAttribute("aria-label"))).toEqual([NOV]);
  });

  it("labels the group with the start, the end and the direction", () => {
    render(<NetWorthChart points={points} />);

    const group = screen.getByRole("group");
    expect(group.getAttribute("aria-label")).toContain("September 2026 to ₹6,500.00 in November 2026, down.");
  });
});

describe("NetWorthChart drawing", () => {
  it("hides the SVG from assistive technology", () => {
    const { container } = render(<NetWorthChart points={points} />);

    expect(container.querySelector("svg")?.getAttribute("aria-hidden")).toBe("true");
  });

  it("labels only the top and bottom of the scale", () => {
    const { container } = render(<NetWorthChart points={points} />);

    expect(container.querySelector(".worth-axis-top")?.textContent).toBe("₹8K");
    expect(container.querySelector(".worth-axis-bottom")?.textContent).toBe("₹0");
  });

  it("draws the zero line strongly when a value is negative", () => {
    const negative: NetWorthPoint[] = [
      { month: "2026-10", date: "2026-10-31", assets_minor: 100000, liabilities_minor: -300000, net_worth_minor: -200000 },
      { month: "2026-11", date: "2026-11-30", assets_minor: 900000, liabilities_minor: -100000, net_worth_minor: 800000 },
    ];
    const { container } = render(<NetWorthChart points={negative} />);

    expect(container.querySelector(".worth-zero.is-strong")).not.toBeNull();
    expect(container.querySelector(".worth-axis-bottom")?.textContent).toBe("−₹2K");
  });

  it("draws the end marker and no permanent value labels on the line", () => {
    const { container } = render(<NetWorthChart points={points} />);

    expect(container.querySelector(".worth-marker")).not.toBeNull();
    expect(container.querySelectorAll(".worth-axis").length).toBe(2);
  });

  it("never hides the last month label", () => {
    const { container } = render(<NetWorthChart points={points} />);

    const labels = container.querySelectorAll(".worth-months li");
    expect(labels).toHaveLength(3);
    expect(labels[2]?.classList.contains("worth-month-minor")).toBe(false);
  });

  it.each([8, 11, 12])("shows the last label and no two shown labels side by side with %i months", (count) => {
    const { container } = render(<NetWorthChart points={monthsOf(count)} />);

    const shown = Array.from(container.querySelectorAll(".worth-months li"))
      .map((label, index) => (label.classList.contains("worth-month-minor") ? null : index))
      .filter((index): index is number => index !== null);
    expect(shown).toContain(count - 1);
    expect(shown.every((index, position) => position === 0 || index - (shown[position - 1] ?? 0) > 1)).toBe(true);
  });

  it("reads the month with its year in the hidden table", () => {
    const { container } = render(<NetWorthChart points={points} />);

    const rows = within(container.querySelector("table") as HTMLElement).getAllByRole("row").slice(1);
    expect(rows[1]?.querySelector("th")?.textContent).toBe("October 2026");
  });

  it("lists every month in a hidden table", () => {
    const { container } = render(<NetWorthChart points={points} />);

    const table = container.querySelector("table") as HTMLElement;
    expect(table.parentElement?.classList.contains("visually-hidden")).toBe(true);
    const rows = within(table).getAllByRole("row").slice(1);
    expect(rows).toHaveLength(3);
    expect(rows[1]?.textContent).toContain("₹11,000.00");
    expect(rows[1]?.textContent).toContain("₹3,000.00");
    expect(rows[1]?.textContent).toContain("₹8,000.00");
  });
});
