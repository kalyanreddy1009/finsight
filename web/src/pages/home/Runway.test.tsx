import { act, render, screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, describe, expect, it, vi } from "vitest";
import type { SafeToSpend, UpcomingBill } from "../../api/types";
import { Runway } from "./Runway";

function safeFixture(overrides: Partial<SafeToSpend> = {}): SafeToSpend {
  return {
    liquid_cash_minor: 72987000,
    card_liability_minor: 6351000,
    upcoming_obligations_minor: 2604700,
    goal_locks_minor: 0,
    safe_to_spend_minor: 64031300,
    daily_safe_burn_minor: 2065525,
    is_liquidity_deficit: false,
    deficit_minor: 0,
    days_remaining_in_month: 31,
    ...overrides,
  };
}

function bill(id: string, name: string, date: string, amount: number): UpcomingBill {
  return {
    id,
    merchant_id: `m-${id}`,
    merchant_name: name,
    category_id: null,
    expected_amount_minor: amount,
    frequency: "MONTHLY",
    next_expected_date: date,
    is_mandatory: true,
  };
}

const BILLS = [
  bill("1", "Rent", "2026-12-06", 2000000),
  bill("2", "Internet", "2026-12-06", 59900),
  bill("3", "Gym", "2026-12-03", 150000),
];

function renderRunway(safe: SafeToSpend = safeFixture(), bills: UpcomingBill[] = BILLS) {
  return render(<Runway safe={safe} asOf="2026-12-01" bills={bills} />);
}

function days(): HTMLElement[] {
  return within(screen.getByRole("group", { name: "Days left this month" })).getAllByRole("button");
}

afterEach(() => {
  delete (window as Partial<Window>).matchMedia;
});

describe("Runway", () => {
  it("gives the hero one accessible summary sentence", () => {
    const { container } = renderRunway();

    expect(
      screen.getByText("You can spend ₹20,655 a day for the next 31 days; ₹6,40,313 is safe to spend until 31 December."),
    ).toBeTruthy();
    // The visual headline is hidden from assistive technology so the figures are not read twice.
    expect(container.querySelector(".runway-headline")?.getAttribute("aria-hidden")).toBe("true");
  });

  it("shows the per-day figure and the safe-until line", () => {
    const { container } = renderRunway();

    expect(container.querySelector(".hero-figure")?.textContent).toBe("₹20,655 a day");
    expect(container.querySelector(".runway-sub")?.textContent).toBe("₹6,40,313 safe until 31 Dec");
  });

  it("draws one column per remaining day, today lit and first", () => {
    const { container } = renderRunway();

    expect(days()).toHaveLength(31);
    expect(days()[0]?.className).toContain("is-today");
    expect(container.querySelectorAll(".is-today")).toHaveLength(1);
    expect(days()[0]?.getAttribute("aria-label")).toBe("Today, Tuesday 1 December: no bills");
  });

  it("names days with their bill count and total, and marks them with a dot", () => {
    const { container } = renderRunway();

    expect(screen.getByRole("button", { name: "Sunday 6 December: 2 bills due, ₹20,599.00" })).toBeTruthy();
    expect(screen.getByRole("button", { name: "Thursday 3 December: 1 bill due, ₹1,500.00" })).toBeTruthy();
    expect(screen.getByRole("button", { name: "Wednesday 2 December: no bills" })).toBeTruthy();
    expect(container.querySelectorAll(".runway-dot")).toHaveLength(2);
  });

  it("prints a day number under today and under Mondays only", () => {
    const { container } = renderRunway();

    const numbers = Array.from(container.querySelectorAll(".runway-num")).map((node) => node.textContent);
    // 1 Dec 2026 is a Tuesday: Mondays are the 7th, 14th, 21st and 28th.
    expect(numbers).toEqual(["1", "7", "14", "21", "28"]);
  });

  it("writes the equation without zero terms", () => {
    renderRunway();

    expect(screen.getByText("Cash ₹7,29,870 − card dues ₹63,510 − bills ₹26,047 = ₹6,40,313")).toBeTruthy();
  });

  it("includes goals in the equation when they lock money", () => {
    renderRunway(safeFixture({ goal_locks_minor: 500000, safe_to_spend_minor: 63531300 }));

    expect(screen.getByText(/− goals ₹5,000 = ₹6,35,313$/)).toBeTruthy();
  });

  it("is a single tab stop and moves with arrows, Home and End", async () => {
    const user = userEvent.setup();
    render(
      <>
        <button type="button">before</button>
        <Runway safe={safeFixture()} asOf="2026-12-01" bills={BILLS} />
        <button type="button">after</button>
      </>,
    );

    expect(days().filter((day) => day.tabIndex === 0)).toHaveLength(1);
    await user.tab();
    await user.tab();
    expect(document.activeElement).toBe(days()[0]);
    await user.keyboard("{ArrowRight}{ArrowRight}");
    expect(document.activeElement).toBe(days()[2]);
    expect(days()[2]?.tabIndex).toBe(0);
    expect(days()[0]?.tabIndex).toBe(-1);
    await user.keyboard("{End}");
    expect(document.activeElement).toBe(days()[30]);
    await user.keyboard("{ArrowRight}");
    expect(document.activeElement).toBe(days()[30]);
    await user.keyboard("{Home}");
    expect(document.activeElement).toBe(days()[0]);
    await user.keyboard("{ArrowLeft}");
    expect(document.activeElement).toBe(days()[0]);
    await user.tab();
    expect(document.activeElement).toBe(screen.getByRole("button", { name: "after" }));
  });

  it("shows each bill and its amount in the tooltip on focus", () => {
    renderRunway();

    act(() => days()[5]?.focus());

    const tooltip = screen.getByRole("tooltip");
    expect(tooltip.textContent).toContain("Sunday 6 December");
    expect(tooltip.textContent).toContain("Rent ₹20,000.00");
    expect(tooltip.textContent).toContain("Internet ₹599.00");
    expect(days()[5]?.getAttribute("aria-describedby")).toBe(tooltip.id);
  });

  it("says No bills for a day without bills, and hides on Escape", async () => {
    const user = userEvent.setup();
    renderRunway();

    act(() => days()[1]?.focus());
    expect(screen.getByRole("tooltip").textContent).toContain("Wednesday 2 December");
    expect(screen.getByRole("tooltip").textContent).toContain("No bills");
    await user.keyboard("{Escape}");

    expect(screen.queryByRole("tooltip")).toBeNull();
  });

  it("shows the tooltip on hover and hides it when the pointer leaves", async () => {
    const user = userEvent.setup();
    renderRunway();

    await user.hover(days()[2] as HTMLElement);
    expect(screen.getByRole("tooltip").textContent).toContain("Thursday 3 December");
    await user.unhover(days()[2] as HTMLElement);

    expect(screen.queryByRole("tooltip")).toBeNull();
  });

  it("turns the headline into a negative short-this-month line and stops accenting today in a deficit", () => {
    const { container } = renderRunway(
      safeFixture({
        liquid_cash_minor: 1000000,
        card_liability_minor: 1500000,
        upcoming_obligations_minor: 0,
        safe_to_spend_minor: 0,
        daily_safe_burn_minor: 0,
        is_liquidity_deficit: true,
        deficit_minor: 500000,
      }),
    );

    expect(container.querySelector(".hero-figure")?.textContent).toBe("₹5,000 short this month");
    expect(container.querySelector(".runway-headline")?.classList.contains("is-deficit")).toBe(true);
    expect(screen.getAllByText("Bills and card dues are more than your cash.").length).toBeGreaterThan(0);
    expect(container.querySelectorAll(".is-today")).toHaveLength(0);
    expect(days()).toHaveLength(31);
    expect(screen.getByText("Cash ₹10,000 − card dues ₹15,000 = −₹5,000")).toBeTruthy();
  });

  it("uses the final state without motion when the user prefers reduced motion", () => {
    window.matchMedia = vi.fn(() => ({
      matches: true,
      addEventListener: vi.fn(),
      removeEventListener: vi.fn(),
    })) as unknown as typeof window.matchMedia;

    const { container } = renderRunway();

    expect(container.querySelector(".runway-strip")?.classList.contains("is-static")).toBe(true);
  });

  it("staggers the rise by column index", () => {
    const { container } = renderRunway();

    const columns = container.querySelectorAll<HTMLElement>(".runway-day");
    expect(columns[0]?.style.getPropertyValue("--i")).toBe("0");
    expect(columns[30]?.style.getPropertyValue("--i")).toBe("30");
  });

  it("draws a single column on the last day of the month", () => {
    render(
      <Runway safe={safeFixture({ days_remaining_in_month: 1, daily_safe_burn_minor: 64031300 })} asOf="2026-12-31" bills={[]} />,
    );

    expect(days()).toHaveLength(1);
    expect(screen.getByText(/You can spend ₹6,40,313 today;/)).toBeTruthy();
  });
});
