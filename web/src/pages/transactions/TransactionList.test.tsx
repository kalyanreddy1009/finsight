import { render, screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { TransactionList } from "./TransactionList";
import type { TransactionListView } from "./useTransactionList";
import { makeTransaction } from "./testFixtures";

function view(overrides: Partial<TransactionListView> = {}): TransactionListView {
  return {
    status: "ready",
    items: [],
    nextCursor: null,
    isLoadingMore: false,
    loadMoreFailed: false,
    loadMore: vi.fn(),
    reload: vi.fn(),
    ...overrides,
  };
}

function renderList(listView: TransactionListView, filtersActive = false) {
  const onSelect = vi.fn();
  const onAdd = vi.fn();
  const onClearFilters = vi.fn();
  render(
    <TransactionList
      view={listView}
      filtersActive={filtersActive}
      onSelect={onSelect}
      onAdd={onAdd}
      onClearFilters={onClearFilters}
    />,
  );
  return { onSelect, onAdd, onClearFilters };
}

describe("TransactionList", () => {
  // Day headings omit the year only for the current year, so pin the clock to the fixtures' year.
  beforeEach(() => {
    vi.useFakeTimers({ toFake: ["Date"] });
    vi.setSystemTime(new Date("2026-12-01T09:00:00Z"));
  });

  afterEach(() => {
    vi.useRealTimers();
  });

  it("groups rows under date headings and marks money out and in with a sign and hidden text", () => {
    renderList(
      view({
        items: [
          makeTransaction({ id: "t1", transaction_date: "2026-11-12", clean_description: "Swiggy", amount_minor: 45000, direction: "DEBIT" }),
          makeTransaction({ id: "t2", transaction_date: "2026-11-12", clean_description: null, description: "SALARY NOV", amount_minor: 1000000, direction: "CREDIT", category_name: null }),
          makeTransaction({ id: "t3", transaction_date: "2026-11-10", clean_description: "Metro", amount_minor: 2500, direction: "DEBIT" }),
        ],
      }),
    );

    expect(screen.getByRole("heading", { name: "Thu, 12 Nov" })).toBeTruthy();
    expect(screen.getByRole("heading", { name: "Tue, 10 Nov" })).toBeTruthy();

    const out = screen.getByRole("button", { name: /Swiggy/ });
    expect(out.textContent).toContain("−₹450.00");
    expect(within(out).getByText("out")).toBeTruthy();

    const incoming = screen.getByRole("button", { name: /Salary Nov/ });
    expect(incoming.textContent).toContain("+₹10,000.00");
    expect(within(incoming).getByText("in")).toBeTruthy();
    expect(incoming.textContent).toContain("No category");
  });

  it("shows each day's net in whole rupees: a minus for spending, a plus for an income day", () => {
    renderList(
      view({
        items: [
          makeTransaction({ id: "a", transaction_date: "2026-11-29", amount_minor: 450000, direction: "DEBIT" }),
          makeTransaction({ id: "b", transaction_date: "2026-11-29", amount_minor: 56950, direction: "DEBIT" }),
          makeTransaction({ id: "c", transaction_date: "2026-11-28", transaction_type: "INCOME", amount_minor: 2100000, direction: "CREDIT" }),
        ],
      }),
    );

    const spendDay = screen.getByRole("region", { name: "Sun, 29 Nov" });
    expect(spendDay.querySelector(".tx-day-net")?.textContent).toBe("Day total −₹5,069");
    const incomeDay = screen.getByRole("region", { name: "Sat, 28 Nov" });
    expect(incomeDay.querySelector(".tx-day-net--in")?.textContent).toBe("Day total +₹21,000");
  });

  it("leaves transfers and reversed rows out of the day net", () => {
    renderList(
      view({
        items: [
          makeTransaction({ id: "a", amount_minor: 10000, direction: "DEBIT" }),
          makeTransaction({ id: "b", transaction_type: "TRANSFER", amount_minor: 500000, direction: "DEBIT" }),
          makeTransaction({ id: "c", review_status: "SUPERSEDED", amount_minor: 700000, direction: "DEBIT" }),
        ],
      }),
    );

    expect(screen.getByRole("region", { name: "Thu, 12 Nov" }).querySelector(".tx-day-net")?.textContent).toBe(
      "Day total −₹100",
    );
  });

  it("adds the year to a day heading outside the current year", () => {
    renderList(view({ items: [makeTransaction({ transaction_date: "2025-12-30" })] }));

    expect(screen.getByRole("heading", { name: "Tue, 30 Dec 2025" })).toBeTruthy();
  });

  it("labels a reversed row and strikes it through", () => {
    renderList(view({ items: [makeTransaction({ id: "t9", review_status: "SUPERSEDED", clean_description: "Rent" })] }));

    const row = screen.getByRole("button", { name: /Rent/ });

    expect(within(row).getByText("Reversed · Food · HDFC Savings")).toBeTruthy();
    expect(row.className).toContain("tx-row--reversed");
  });

  it("shows Provisional and Needs review in the caption", () => {
    renderList(
      view({
        items: [
          makeTransaction({ id: "p1", review_status: "PROVISIONAL", clean_description: "Hotel" }),
          makeTransaction({ id: "p2", review_status: "PENDING_REVIEW", clean_description: "Cab" }),
        ],
      }),
    );

    expect(within(screen.getByRole("button", { name: /Hotel/ })).getByText("Provisional · Food · HDFC Savings")).toBeTruthy();
    expect(within(screen.getByRole("button", { name: /Cab/ })).getByText("Needs review · Food · HDFC Savings")).toBeTruthy();
  });

  it("calls onSelect with the row's transaction", async () => {
    const user = userEvent.setup();
    const transaction = makeTransaction({ clean_description: "Swiggy" });
    const { onSelect } = renderList(view({ items: [transaction] }));

    await user.click(screen.getByRole("button", { name: /Swiggy/ }));

    expect(onSelect).toHaveBeenCalledWith(transaction);
  });

  it("shows Load More only while a next cursor exists and calls loadMore", async () => {
    const user = userEvent.setup();
    const loadMore = vi.fn();
    renderList(view({ items: [makeTransaction()], nextCursor: "abc", loadMore }));

    await user.click(screen.getByRole("button", { name: "Load More" }));

    expect(loadMore).toHaveBeenCalledTimes(1);
  });

  it("hides Load More when there is no next cursor", () => {
    renderList(view({ items: [makeTransaction()], nextCursor: null }));

    expect(screen.queryByRole("button", { name: "Load More" })).toBeNull();
  });

  it("keeps the busy Load More button focusable (aria-disabled, not disabled) so keyboard focus is not lost", () => {
    renderList(view({ items: [makeTransaction()], nextCursor: "abc", isLoadingMore: true }));

    const busy = screen.getByRole("button", { name: "Loading…" });
    busy.focus();

    expect(busy.hasAttribute("disabled")).toBe(false);
    expect(busy.getAttribute("aria-disabled")).toBe("true");
    expect(document.activeElement).toBe(busy);
  });

  it("shows the empty state with an Add expense button", async () => {
    const user = userEvent.setup();
    const { onAdd } = renderList(view({ items: [] }));

    expect(screen.getByText("No transactions yet")).toBeTruthy();
    await user.click(screen.getByRole("button", { name: "Add expense" }));

    expect(onAdd).toHaveBeenCalledTimes(1);
  });

  it("shows a filtered empty message with Clear filters instead of the add button", async () => {
    const user = userEvent.setup();
    const { onClearFilters } = renderList(view({ items: [] }), true);

    expect(screen.queryByRole("button", { name: "Add expense" })).toBeNull();
    expect(screen.getByText("No transactions match these filters.")).toBeTruthy();
    await user.click(screen.getByRole("button", { name: "Clear filters" }));

    expect(onClearFilters).toHaveBeenCalledTimes(1);
  });

  it("shows an inline error with Try Again that reloads", async () => {
    const user = userEvent.setup();
    const reload = vi.fn();
    renderList(view({ status: "error", reload }));

    expect(screen.getByRole("alert").textContent).toContain("Could not load transactions");
    await user.click(screen.getByRole("button", { name: "Try Again" }));

    expect(reload).toHaveBeenCalledTimes(1);
  });

  it("shows a loading skeleton while loading", () => {
    renderList(view({ status: "loading" }));

    expect(screen.getByRole("status").textContent).toBe("Loading transactions");
  });
});
