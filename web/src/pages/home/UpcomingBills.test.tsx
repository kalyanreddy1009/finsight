import { render, screen, within } from "@testing-library/react";
import { MemoryRouter } from "react-router-dom";
import { afterEach, describe, expect, it, vi } from "vitest";
import type { UpcomingBill } from "../../api/types";
import { ReminderRow, UpcomingBills } from "./UpcomingBills";

const AS_OF = "2026-11-12";

function bill(id: string, name: string, date: string, amount = 180000): UpcomingBill {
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

function renderPanel(bills: UpcomingBill[], overdue: UpcomingBill[] = [], asOf = AS_OF) {
  return render(
    <MemoryRouter>
      <UpcomingBills bills={bills} overdue={overdue} asOf={asOf} />
    </MemoryRouter>,
  );
}

function renderReminder(overdue: UpcomingBill[], upcoming: UpcomingBill[]) {
  return render(
    <MemoryRouter>
      <ReminderRow overdue={overdue} upcoming={upcoming} />
    </MemoryRouter>,
  );
}

function rowsOf(container: HTMLElement): HTMLElement[] {
  return Array.from(container.querySelectorAll<HTMLElement>(".bill-row"));
}

afterEach(() => {
  vi.useRealTimers();
});

describe("ReminderRow", () => {
  it("says one upcoming bill in singular, with the total", () => {
    renderReminder([], [bill("a", "Gym", "2026-11-14")]);

    expect(screen.getByRole("link").textContent).toBe("1 bill due in the next 7 days · ₹1,800.00");
  });

  it("says several upcoming bills in plural", () => {
    renderReminder([], [bill("a", "Gym", "2026-11-14"), bill("b", "Phone", "2026-11-15"), bill("c", "Rent", "2026-11-16")]);

    expect(screen.getByRole("link").textContent).toBe("3 bills due in the next 7 days · ₹5,400.00");
  });

  it("says one overdue bill in singular", () => {
    renderReminder([bill("a", "Gym", "2026-11-10")], []);

    expect(screen.getByRole("link").textContent).toBe("1 bill overdue · ₹1,800.00");
  });

  it("says several overdue bills in plural", () => {
    renderReminder([bill("a", "Gym", "2026-11-10"), bill("b", "Phone", "2026-11-09")], []);

    expect(screen.getByRole("link").textContent).toBe("2 bills overdue · ₹3,600.00");
  });

  it("states overdue and upcoming counts together with the total of both", () => {
    renderReminder(
      [bill("a", "Gym", "2026-11-10", 180000)],
      [bill("b", "Phone", "2026-11-14", 50000), bill("c", "Rent", "2026-11-15", 25000)],
    );

    expect(screen.getByRole("link").textContent).toBe(
      "1 bill overdue, 2 due in the next 7 days · ₹2,550.00",
    );
  });

  it("formats the total with Indian digit grouping", () => {
    renderReminder([bill("a", "Rent", "2026-11-10", 12345600)], []);

    expect(screen.getByRole("link").textContent).toContain("₹1,23,456.00");
  });

  it("links to the plan", () => {
    renderReminder([bill("a", "Gym", "2026-11-10")], []);

    expect(screen.getByRole("link").getAttribute("href")).toBe("/plan");
  });

  it("renders nothing when no bill is overdue or upcoming", () => {
    const { container } = renderReminder([], []);

    expect(container.querySelector("a")).toBeNull();
    expect(container.textContent).toBe("");
  });
});

describe("UpcomingBills list", () => {
  it("shows the empty text for seven days when nothing is overdue or upcoming", () => {
    const { container } = renderPanel([], []);

    expect(screen.getByText("No bills in the next 7 days.")).toBeTruthy();
    expect(container.querySelector(".bill-list")).toBeNull();
  });

  it("drops the empty text when an overdue bill is listed", () => {
    renderPanel([], [bill("a", "Gym", "2026-11-10")]);

    expect(screen.queryByText("No bills in the next 7 days.")).toBeNull();
  });

  it("lists overdue bills before upcoming ones", () => {
    const { container } = renderPanel(
      [bill("up", "Upcoming", "2026-11-20")],
      [bill("late", "Overdue", "2026-11-01")],
    );

    const names = rowsOf(container).map((row) => row.querySelector(".bill-name")?.textContent);
    expect(names).toEqual(["Overdue", "Upcoming"]);
  });

  it("shows at most five rows and counts the rest in the All bills link", () => {
    const overdue = [bill("o1", "O1", "2026-11-01"), bill("o2", "O2", "2026-11-02")];
    const upcoming = Array.from({ length: 5 }, (_, index) => bill(`b${index}`, `Bill ${index}`, `2026-11-${15 + index}`));
    const { container } = renderPanel(upcoming, overdue);

    expect(rowsOf(container)).toHaveLength(5);
    expect(screen.getByRole("link", { name: "All bills (2 more)" }).getAttribute("href")).toBe("/plan");
  });

  it("reads All bills with no count when every bill fits", () => {
    renderPanel([bill("b1", "Gym", "2026-11-15")], [bill("o1", "Rent", "2026-11-10")]);

    expect(screen.getByRole("link", { name: "All bills" })).toBeTruthy();
  });

  it.each([
    ["2026-11-11", "Overdue by 1 day"],
    ["2026-11-08", "Overdue by 4 days"],
    ["2026-11-12", "Today"],
    ["2026-11-13", "Tomorrow"],
    ["2026-11-17", "In 5 days"],
  ])("captions a bill due %s as %s", (due, caption) => {
    const { container } = renderPanel([bill("b", "Gym", due)]);

    expect(within(rowsOf(container)[0] as HTMLElement).getByText(caption)).toBeTruthy();
  });

  it("marks overdue bills with the warning class and the same Due prefix as every row", () => {
    const { container } = renderPanel([], [bill("o", "Gym", "2026-11-10")]);

    const row = rowsOf(container)[0] as HTMLElement;
    expect(row.classList.contains("is-due-soon")).toBe(true);
    expect(within(row).getByText("Due", { exact: true, selector: ".visually-hidden" })).toBeTruthy();
    expect(within(row).queryByText("Overdue:", { exact: false })).toBeNull();
  });

  it("marks bills due within three days with the warning class and the same Due prefix", () => {
    const { container } = renderPanel([bill("s", "Gym", "2026-11-15"), bill("l", "Rent", "2026-11-16")]);

    const [soon, later] = rowsOf(container) as [HTMLElement, HTMLElement];
    expect(soon.classList.contains("is-due-soon")).toBe(true);
    expect(within(soon).getByText("Due", { exact: true, selector: ".visually-hidden" })).toBeTruthy();
    expect(within(soon).queryByText("Due soon:", { exact: false })).toBeNull();
    expect(later.classList.contains("is-due-soon")).toBe(false);
    expect(within(later).getByText("Due", { exact: true, selector: ".visually-hidden" })).toBeTruthy();
  });

  it("counts days from as_of, not from the browser clock", () => {
    vi.useFakeTimers({ toFake: ["Date"] });
    vi.setSystemTime(new Date("2030-06-01T10:00:00Z"));
    const { container } = renderPanel([bill("b", "Gym", "2026-11-13")]);

    expect(within(rowsOf(container)[0] as HTMLElement).getByText("Tomorrow")).toBeTruthy();
  });
});

describe("UpcomingBills layout", () => {
  it("puts the caption and the amount together on the line below the full-width name", () => {
    const { container } = renderPanel([bill("b", "Lakeview Apartments", "2026-11-13", 123456700)]);

    const row = rowsOf(container)[0] as HTMLElement;
    const meta = row.querySelector(".bill-meta") as HTMLElement;
    expect(meta).not.toBeNull();
    expect(within(meta).getByText("Tomorrow")).toBeTruthy();
    expect(meta.querySelector(".bill-amount")?.textContent).toBe("−₹12,34,567.00");
    expect(meta.querySelector(".bill-name")).toBeNull();
    expect(row.querySelector(".bill-name")?.textContent).toBe("Lakeview Apartments");
  });
});
