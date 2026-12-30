import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";
import { getNetWorthHistory } from "../../api/netWorth";
import { ApiError } from "../../api/client";
import type { Account, NetWorthHistory } from "../../api/types";
import { clearLoaderCache } from "../../hooks/loaderCache";
import { NetWorthSection } from "./NetWorthSection";

vi.mock("../../api/netWorth", () => ({ getNetWorthHistory: vi.fn() }));

const twoPoints: NetWorthHistory = {
  as_of: "2026-11-12",
  points: [
    { month: "2026-10", date: "2026-10-31", assets_minor: 1000000, liabilities_minor: -200000, net_worth_minor: 800000 },
    { month: "2026-11", date: "2026-11-12", assets_minor: 2500000, liabilities_minor: -500000, net_worth_minor: 2000000 },
  ],
};

const onePoint: NetWorthHistory = { as_of: "2026-11-12", points: [twoPoints.points[1]!] };

const laterPoints: NetWorthHistory = {
  as_of: "2026-11-20",
  points: [
    twoPoints.points[0]!,
    { month: "2026-11", date: "2026-11-20", assets_minor: 3500000, liabilities_minor: -500000, net_worth_minor: 3000000 },
  ],
};

function account(id: string, balance: number): Account {
  return {
    id,
    name: id,
    account_class: "ASSET",
    account_subtype: "BANK_SAVINGS",
    institution: null,
    account_last4: null,
    currency: "INR",
    opening_balance_minor: null,
    current_balance_minor: balance,
    credit_limit_minor: null,
    billing_day: null,
    due_day: null,
    is_liquid: false,
    is_active: true,
    version: 1,
    created_at: "2026-01-01T00:00:00Z",
    updated_at: "2026-01-01T00:00:00Z",
  };
}

const savings = account("a1", 2000000);
const added = account("a2", 1000000);

beforeEach(() => {
  vi.resetAllMocks();
  clearLoaderCache();
});

describe("NetWorthSection", () => {
  it("shows a skeleton while the history loads", () => {
    vi.mocked(getNetWorthHistory).mockReturnValue(new Promise(() => {}));
    render(<NetWorthSection accounts={[savings]} />);

    expect(screen.getByRole("heading", { name: "Net worth" })).toBeTruthy();
    expect(screen.getByRole("status").textContent).toBe("Loading your net worth");
  });

  it("shows the current net worth in whole rupees with the change since last month", async () => {
    vi.mocked(getNetWorthHistory).mockResolvedValue(twoPoints);
    const { container } = render(<NetWorthSection accounts={[savings]} />);

    expect(await screen.findByText("Up ₹12,000 since the end of October")).toBeTruthy();
    expect(container.querySelector(".hero-figure")?.textContent).toBe("₹20,000");
    expect(container.querySelector("svg")).not.toBeNull();
  });

  it("says history starts this month and draws no chart with one point", async () => {
    vi.mocked(getNetWorthHistory).mockResolvedValue(onePoint);
    const { container } = render(<NetWorthSection accounts={[savings]} />);

    expect(await screen.findByText("History starts this month")).toBeTruthy();
    expect(container.querySelector(".hero-figure")?.textContent).toBe("₹20,000");
    expect(container.querySelector("svg")).toBeNull();
  });

  it("shows one error line with Try again, and retries the request", async () => {
    vi.mocked(getNetWorthHistory)
      .mockRejectedValueOnce(new ApiError(500, "INTERNAL", "boom"))
      .mockResolvedValueOnce(twoPoints);
    render(<NetWorthSection accounts={[savings]} />);

    expect(await screen.findByText("Could not load your net worth history.")).toBeTruthy();
    fireEvent.click(screen.getByRole("button", { name: "Try again" }));

    expect(await screen.findByText("Up ₹12,000 since the end of October")).toBeTruthy();
    expect(getNetWorthHistory).toHaveBeenCalledTimes(2);
  });

  it("treats an empty history as an error it can retry", async () => {
    vi.mocked(getNetWorthHistory).mockResolvedValue({ as_of: "2026-11-12", points: [] });
    render(<NetWorthSection accounts={[savings]} />);

    await waitFor(() => expect(screen.getByText("Could not load your net worth history.")).toBeTruthy());
  });

  it("refetches when an account is added while the page stays open", async () => {
    vi.mocked(getNetWorthHistory).mockResolvedValueOnce(twoPoints).mockResolvedValueOnce(laterPoints);
    const { rerender } = render(<NetWorthSection accounts={[savings]} />);
    expect(await screen.findByText("Up ₹12,000 since the end of October")).toBeTruthy();

    rerender(<NetWorthSection accounts={[savings, added]} />);

    expect(await screen.findByText("Up ₹22,000 since the end of October")).toBeTruthy();
    expect(getNetWorthHistory).toHaveBeenCalledTimes(2);
  });

  it("does not refetch when the account list is unchanged", async () => {
    vi.mocked(getNetWorthHistory).mockResolvedValue(twoPoints);
    const { rerender } = render(<NetWorthSection accounts={[savings]} />);
    expect(await screen.findByText("Up ₹12,000 since the end of October")).toBeTruthy();

    rerender(<NetWorthSection accounts={[account("a1", 2000000)]} />);

    expect(getNetWorthHistory).toHaveBeenCalledTimes(1);
  });
});
