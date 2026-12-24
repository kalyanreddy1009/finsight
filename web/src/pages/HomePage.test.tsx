import { render, screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { MemoryRouter } from "react-router-dom";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { getDashboardSummary } from "../api/dashboard";
import { ApiError } from "../api/client";
import type { DashboardSummary } from "../api/types";
import { clearLoaderCache } from "../hooks/loaderCache";
import { HomePage } from "./HomePage";

vi.mock("../api/dashboard", () => ({ getDashboardSummary: vi.fn() }));
// Insights have their own tests (home/InsightsSection.test.tsx); here they only need to resolve.
vi.mock("../api/insights", () => ({
  getInsightsSummary: vi.fn(() =>
    Promise.resolve({
      as_of: "2026-11-12",
      month: "2026-11",
      income_minor: 0,
      expense_minor: 0,
      net_minor: 0,
      previous_expense_minor: 0,
      split: { essential_minor: 0, optional_minor: 0, uncategorized_minor: 0 },
      categories: [],
      trend: [],
      highlights: [],
    }),
  ),
}));

const getSummaryMock = vi.mocked(getDashboardSummary);

function bill(id: string, name: string, date: string) {
  return {
    id,
    merchant_id: `m-${id}`,
    merchant_name: name,
    category_id: null,
    expected_amount_minor: 180000,
    frequency: "MONTHLY",
    next_expected_date: date,
    is_mandatory: true,
  };
}

function summaryFixture(overrides: Partial<DashboardSummary> = {}): DashboardSummary {
  return {
    as_of: "2026-11-12",
    month: "2026-11",
    safe_to_spend: {
      liquid_cash_minor: 10000000,
      card_liability_minor: 2000000,
      upcoming_obligations_minor: 1500000,
      goal_locks_minor: 500000,
      safe_to_spend_minor: 6000000,
      daily_safe_burn_minor: 400000,
      is_liquidity_deficit: false,
      deficit_minor: 0,
      days_remaining_in_month: 19,
    },
    net_worth_minor: 12345650,
    month_expense_minor: 250050,
    month_income_minor: 900000,
    upcoming_bills: [bill("rule-1", "Electricity Board", "2026-11-15")],
    pending_review_count: 3,
    ...overrides,
  };
}

function renderHome() {
  return render(
    <MemoryRouter>
      <HomePage />
    </MemoryRouter>,
  );
}

describe("HomePage", () => {
  beforeEach(() => {
    getSummaryMock.mockReset();
    clearLoaderCache();
    // Reduced motion: the Runway shows its final state at once; these tests check settled figures.
    window.matchMedia = vi.fn(() => ({
      matches: true,
      addEventListener: vi.fn(),
      removeEventListener: vi.fn(),
    })) as unknown as typeof window.matchMedia;
  });

  afterEach(() => {
    delete (window as Partial<Window>).matchMedia;
  });

  it("shows the Home title with today's date as its meta line", async () => {
    getSummaryMock.mockResolvedValue(summaryFixture());

    renderHome();

    expect(screen.getByRole("heading", { level: 1, name: "Home" })).toBeTruthy();
    expect(document.querySelector(".page-header-meta")?.textContent).toMatch(/^[A-Z][a-z]+day, \d{1,2} [A-Z][a-z]+$/);
    await screen.findByRole("group", { name: "Days left this month" });
  });

  it("answers the per-day question first and shows the This month figures", async () => {
    getSummaryMock.mockResolvedValue(summaryFixture());

    const { container } = renderHome();

    expect(await screen.findByText(/You can spend ₹4,000 a day for the next 19 days; ₹60,000 is safe to spend until 30 November\./)).toBeTruthy();
    expect(container.querySelector(".hero-figure")?.textContent).toBe("₹4,000 a day");
    expect(container.querySelector(".runway-sub")?.textContent).toBe("₹60,000 safe until 30 Nov");
    expect(screen.getByText("₹1,23,456")).toBeTruthy();
    expect(screen.getByText("₹2,500")).toBeTruthy();
    expect(screen.getByText("₹9,000")).toBeTruthy();
    expect(screen.getByText("Cash ₹1,00,000 − card dues ₹20,000 − bills ₹15,000 − goals ₹5,000 = ₹60,000")).toBeTruthy();
  });

  it("replaces the per-day figure with a worded deficit state when commitments exceed cash", async () => {
    getSummaryMock.mockResolvedValue(
      summaryFixture({
        safe_to_spend: {
          liquid_cash_minor: 1000000,
          card_liability_minor: 1500000,
          upcoming_obligations_minor: 0,
          goal_locks_minor: 0,
          safe_to_spend_minor: 0,
          daily_safe_burn_minor: 0,
          is_liquidity_deficit: true,
          deficit_minor: 500000,
          days_remaining_in_month: 19,
        },
      }),
    );

    const { container } = renderHome();

    expect(await screen.findByText(/You are ₹5,000 short this month/)).toBeTruthy();
    expect(container.querySelector(".hero-figure")?.textContent).toBe("₹5,000 short this month");
    expect(screen.queryByText(/a day/)).toBeNull();
  });

  it("lists Coming up bills and marks only those due within three days of as-of as due soon", async () => {
    getSummaryMock.mockResolvedValue(
      summaryFixture({ upcoming_bills: [bill("soon", "Soon bill", "2026-11-13"), bill("later", "Later bill", "2026-11-22")] }),
    );

    const { container } = renderHome();

    await screen.findByRole("heading", { name: "Coming up" });
    const rows = container.querySelectorAll(".bill-row");
    expect(rows).toHaveLength(2);
    expect(rows[0]?.classList.contains("is-due-soon")).toBe(true);
    expect(within(rows[0] as HTMLElement).getByText("13 Nov")).toBeTruthy();
    expect(within(rows[0] as HTMLElement).getByText("Due", { exact: true, selector: ".visually-hidden" })).toBeTruthy();
    expect(rows[0]?.querySelector(".bill-amount")?.textContent).toBe("−₹1,800.00");
    expect(rows[1]?.classList.contains("is-due-soon")).toBe(false);
    expect(within(rows[1] as HTMLElement).getByText("Due", { exact: true, selector: ".visually-hidden" })).toBeTruthy();
  });

  it("shows at most five bills and links All bills to the plan", async () => {
    const bills = Array.from({ length: 7 }, (_, index) => bill(`b${index}`, `Bill ${index}`, `2026-11-${15 + index}`));
    getSummaryMock.mockResolvedValue(summaryFixture({ upcoming_bills: bills }));

    const { container } = renderHome();

    await screen.findByRole("heading", { name: "Coming up" });
    expect(container.querySelectorAll(".bill-row")).toHaveLength(5);
    expect(screen.getByRole("link", { name: "All bills (2 more)" }).getAttribute("href")).toBe("/plan");
  });

  it("shows a one-line empty state when no bills are due", async () => {
    getSummaryMock.mockResolvedValue(summaryFixture({ upcoming_bills: [] }));

    renderHome();

    const section = (await screen.findByRole("heading", { name: "Coming up" })).closest("section");
    expect(section).not.toBeNull();
    expect(within(section as HTMLElement).getByText("No bills in the next 7 days.")).toBeTruthy();
    expect(within(section as HTMLElement).queryByRole("list")).toBeNull();
  });

  it("links the inline review row to transactions with the pending count", async () => {
    getSummaryMock.mockResolvedValue(summaryFixture({ pending_review_count: 3 }));

    renderHome();

    const review = await screen.findByRole("link", { name: /3 transactions to review/ });
    expect(review.getAttribute("href")).toBe("/transactions?review=1");
  });

  it("renders no review row when nothing is pending", async () => {
    getSummaryMock.mockResolvedValue(summaryFixture({ pending_review_count: 0 }));

    renderHome();

    await screen.findByRole("group", { name: "Days left this month" });
    expect(screen.queryByRole("link", { name: /to review/ })).toBeNull();
    expect(screen.queryByText("Nothing to review")).toBeNull();
  });

  it("shows an error with a Try Again button that reloads the summary", async () => {
    getSummaryMock.mockRejectedValueOnce(new ApiError(0, "NETWORK_ERROR", "offline"));
    getSummaryMock.mockResolvedValueOnce(summaryFixture());
    renderHome();
    const user = userEvent.setup();

    const alert = await screen.findByRole("alert");
    expect(alert.textContent).toContain("Could not load your summary.");
    await user.click(within(alert).getByRole("button", { name: "Try Again" }));

    expect(await screen.findByRole("group", { name: "Days left this month" })).toBeTruthy();
    expect(getSummaryMock).toHaveBeenCalledTimes(2);
  });

  it("shows skeleton loading status before the summary arrives", () => {
    getSummaryMock.mockReturnValue(new Promise(() => undefined));

    const { container } = renderHome();

    expect(screen.getByRole("status").textContent).toBe("Loading your summary");
    expect(container.querySelector(".home-skeleton-runway")).not.toBeNull();
  });
  it("lists overdue bills first in Coming up and shows a reminder row that links to the plan", async () => {
    getSummaryMock.mockResolvedValue(
      summaryFixture({
        upcoming_bills: [bill("soon", "Soon bill", "2026-11-13")],
        overdue_bills: [bill("late", "Late bill", "2026-11-10")],
      }),
    );

    const { container } = renderHome();

    await screen.findByRole("heading", { name: "Coming up" });
    const names = Array.from(container.querySelectorAll(".bill-name")).map((node) => node.textContent);
    expect(names).toEqual(["Late bill", "Soon bill"]);
    const reminder = screen.getByRole("link", { name: /1 bill overdue, 1 due in the next 7 days/ });
    expect(reminder.getAttribute("href")).toBe("/plan");
    expect(reminder.textContent).toBe("1 bill overdue, 1 due in the next 7 days · ₹3,600.00");
  });

  it("treats an absent overdue_bills field as no overdue bills", async () => {
    getSummaryMock.mockResolvedValue(summaryFixture({ upcoming_bills: [bill("soon", "Soon bill", "2026-11-13")] }));

    const { container } = renderHome();

    await screen.findByRole("heading", { name: "Coming up" });
    expect(container.querySelectorAll(".bill-row")).toHaveLength(1);
    expect(screen.queryByRole("link", { name: /overdue/ })).toBeNull();
  });

  it("renders no reminder row when nothing is overdue or due within seven days", async () => {
    getSummaryMock.mockResolvedValue(summaryFixture({ upcoming_bills: [], overdue_bills: [] }));

    renderHome();

    await screen.findByRole("heading", { name: "Coming up" });
    expect(screen.queryByRole("link", { name: /due in the next 7 days/ })).toBeNull();
  });
});
