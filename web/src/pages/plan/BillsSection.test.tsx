import { fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import {
  advanceRecurring,
  createRecurring,
  deleteRecurring,
  getBillCalendar,
  listRecurring,
  listRecurringSuggestions,
  updateRecurring,
  type RecurringRule,
  type RecurringSuggestion,
} from "../../api/recurring";
import type { Category } from "../../api/types";
import { clearLoaderCache } from "../../hooks/loaderCache";
import { installDialogStub } from "../transactions/testDialog";
import { BillsSection } from "./BillsSection";
import { chooseMenuAction, moneyText } from "./testMoney";

vi.mock("../../api/recurring", () => ({
  listRecurring: vi.fn(),
  listRecurringSuggestions: vi.fn(),
  dismissRecurringSuggestion: vi.fn(),
  createRecurring: vi.fn(),
  updateRecurring: vi.fn(),
  advanceRecurring: vi.fn(),
  deleteRecurring: vi.fn(),
  getBillCalendar: vi.fn(),
}));

const categories: Category[] = [
  {
    id: "food",
    name: "Food",
    parent_category_id: null,
    category_type: "EXPENSE",
    default_tax_section: "NONE",
    is_discretionary: true,
    is_sensitive_private: false,
    is_system_category: false,
    created_at: "2026-01-01T00:00:00Z",
  },
];

function ruleFixture(overrides: Partial<RecurringRule> & Pick<RecurringRule, "id" | "merchant_name">): RecurringRule {
  return {
    merchant_id: `m-${overrides.id}`,
    category_id: "food",
    category_name: "Food",
    account_id: null,
    expected_amount_minor: 49900,
    frequency: "MONTHLY",
    next_expected_date: "2026-12-05",
    is_mandatory: true,
    is_active: true,
    ...overrides,
  };
}

const rules: RecurringRule[] = [
  ruleFixture({ id: "netflix", merchant_name: "Netflix", next_expected_date: "2026-12-05" }),
  ruleFixture({ id: "insurance", merchant_name: "Insurance", expected_amount_minor: 1200000, frequency: "YEARLY", next_expected_date: "2026-11-20" }),
  ruleFixture({ id: "gym", merchant_name: "Gym", expected_amount_minor: 150000, next_expected_date: "2026-11-18", is_mandatory: false }),
  ruleFixture({ id: "magazine", merchant_name: "Magazine", next_expected_date: "2026-11-01", is_mandatory: false, is_active: false }),
];

beforeEach(() => {
  clearLoaderCache();
  installDialogStub();
  vi.resetAllMocks();
  vi.mocked(listRecurringSuggestions).mockResolvedValue([]);
});

function rowOf(title: string): HTMLElement {
  const row = screen.getByText(title).closest("li");
  expect(row).not.toBeNull();
  return row as HTMLElement;
}

describe("BillsSection", () => {
  it("lists bills by next due date with a date chip, amount, frequency and an Optional tag", async () => {
    vi.mocked(listRecurring).mockResolvedValue(rules);
    const { container } = render(<BillsSection categories={categories} />);

    await screen.findByText("Netflix");
    const titles = Array.from(container.querySelectorAll(".row-title")).map((node) => node.textContent);
    expect(titles.slice(0, 3)).toEqual(["Gym", "Insurance", "Netflix"]);
    expect(within(rowOf("Netflix")).getByText(/^Due 5 Dec 2026/)).toBeTruthy();
    expect(within(rowOf("Insurance")).getByText("20 Nov")).toBeTruthy();
    expect(within(rowOf("Insurance")).getByText("Yearly")).toBeTruthy();
    expect(within(rowOf("Netflix")).getByText("Monthly")).toBeTruthy();
    expect(within(rowOf("Gym")).getByText("Optional")).toBeTruthy();
    expect(within(rowOf("Netflix")).queryByText("Optional")).toBeNull();
  });

  it("shows the amount in the row with the name, and a Mark paid button that stays visible", async () => {
    vi.mocked(listRecurring).mockResolvedValue(rules);
    render(<BillsSection categories={categories} />);

    await screen.findByText("Netflix");
    const row = rowOf("Netflix");
    expect(within(row).getByText(moneyText("₹499.00"))).toBeTruthy();
    expect(within(row).getByRole("button", { name: "Mark paid" })).toBeTruthy();
    expect(within(row).getByRole("button", { name: "More actions for Netflix" })).toBeTruthy();
    // Edit, Pause and Delete are not repeated on every row: they live in the menu.
    expect(within(row).queryByRole("button", { name: "Edit" })).toBeNull();
  });

  it("edits a bill with a prefilled form and sends only the changed fields in the PATCH", async () => {
    const user = userEvent.setup();
    vi.mocked(listRecurring).mockResolvedValue(rules);
    vi.mocked(updateRecurring).mockResolvedValue(
      ruleFixture({ id: "netflix", merchant_name: "Netflix", expected_amount_minor: 64900, next_expected_date: "2026-12-05" }),
    );
    render(<BillsSection categories={categories} />);
    await screen.findByText("Netflix");

    await chooseMenuAction(user, rowOf("Netflix"), "Netflix", "Edit");
    const dialog = screen.getByRole("dialog", { name: "Edit Bill" });
    const merchant = within(dialog).getByLabelText("Merchant") as HTMLInputElement;
    expect(merchant.value).toBe("Netflix");
    expect(merchant.disabled).toBe(true);
    const amount = within(dialog).getByLabelText("Amount (₹)") as HTMLInputElement;
    expect(amount.value).toBe("499.00");
    await user.clear(amount);
    await user.type(amount, "649");
    await user.click(within(dialog).getByRole("button", { name: "Save Bill" }));

    await waitFor(() =>
      expect(updateRecurring).toHaveBeenCalledWith("netflix", { expected_amount_minor: 64900 }),
    );
    expect(await screen.findByText(moneyText("₹649.00"))).toBeTruthy();
    expect(screen.queryByRole("dialog", { name: "Edit Bill" })).toBeNull();
  });

  it("sends no request when an edit changes nothing", async () => {
    const user = userEvent.setup();
    vi.mocked(listRecurring).mockResolvedValue(rules);
    vi.mocked(updateRecurring).mockClear();
    render(<BillsSection categories={categories} />);
    await screen.findByText("Netflix");

    await chooseMenuAction(user, rowOf("Netflix"), "Netflix", "Edit");
    const dialog = screen.getByRole("dialog", { name: "Edit Bill" });
    await user.click(within(dialog).getByRole("button", { name: "Save Bill" }));

    await waitFor(() => expect(screen.queryByRole("dialog", { name: "Edit Bill" })).toBeNull());
    expect(updateRecurring).not.toHaveBeenCalled();
  });

  it("keeps the Edit Bill title while the dialog closes", async () => {
    const user = userEvent.setup();
    vi.mocked(listRecurring).mockResolvedValue(rules);
    render(<BillsSection categories={categories} />);
    await screen.findByText("Netflix");

    await chooseMenuAction(user, rowOf("Netflix"), "Netflix", "Edit");
    const dialog = screen.getByRole("dialog", { name: "Edit Bill" });
    await user.click(within(dialog).getByRole("button", { name: "Close" }));

    expect(dialog.querySelector(".dialog-title")?.textContent).toBe("Edit Bill");
  });

  it("shows the server error and keeps the edit dialog open when saving fails", async () => {
    const user = userEvent.setup();
    vi.mocked(listRecurring).mockResolvedValue(rules);
    vi.mocked(updateRecurring).mockRejectedValue(new Error("offline"));
    render(<BillsSection categories={categories} />);
    await screen.findByText("Netflix");

    await chooseMenuAction(user, rowOf("Netflix"), "Netflix", "Edit");
    const dialog = screen.getByRole("dialog", { name: "Edit Bill" });
    const amount = within(dialog).getByLabelText("Amount (₹)");
    await user.clear(amount);
    await user.type(amount, "649");
    await user.click(within(dialog).getByRole("button", { name: "Save Bill" }));

    expect(await within(dialog).findByText("Could not save. Try again.")).toBeTruthy();
  });

  it("puts inactive bills under a Paused heading", async () => {
    const user = userEvent.setup();
    vi.mocked(listRecurring).mockResolvedValue(rules);
    render(<BillsSection categories={categories} />);

    const pausedHeading = await screen.findByRole("heading", { name: "Paused" });
    const pausedGroup = pausedHeading.closest("section") as HTMLElement;
    expect(within(pausedGroup).getByText("Magazine")).toBeTruthy();
    await user.click(within(pausedGroup).getByRole("button", { name: "More actions for Magazine" }));
    expect(screen.getByRole("menuitem", { name: "Resume" })).toBeTruthy();
  });

  it("offers to add a bill when there are none", async () => {
    vi.mocked(listRecurring).mockResolvedValue([]);
    render(<BillsSection categories={categories} />);

    expect(await screen.findByText("No recurring bills yet. Add a bill to see what is due next.")).toBeTruthy();
    expect(screen.getByRole("button", { name: "Add bill" })).toBeTruthy();
  });

  it("shows an error with a retry", async () => {
    const user = userEvent.setup();
    vi.mocked(listRecurring).mockRejectedValueOnce(new Error("offline")).mockResolvedValueOnce(rules);
    render(<BillsSection categories={categories} />);

    expect(await screen.findByText("Could not load your bills. Check your connection and try again.")).toBeTruthy();
    await user.click(screen.getByRole("button", { name: "Try Again" }));
    expect(await screen.findByText("Netflix")).toBeTruthy();
  });

  it("adds a bill with the body converted to paise and shows it in the list", async () => {
    const user = userEvent.setup();
    vi.mocked(listRecurring).mockResolvedValue(rules);
    vi.mocked(createRecurring).mockResolvedValue(ruleFixture({ id: "power", merchant_name: "Electricity", expected_amount_minor: 125050 }));
    render(<BillsSection categories={categories} />);
    await user.click(await screen.findByRole("button", { name: "Add bill" }));

    const dialog = screen.getByRole("dialog", { name: "Add Bill" });
    await user.type(within(dialog).getByLabelText("Merchant"), "  Electricity ");
    await user.type(within(dialog).getByLabelText("Amount (₹)"), "1,250.50");
    await user.selectOptions(within(dialog).getByLabelText("Category"), "food");
    fireEvent.change(within(dialog).getByLabelText("Next due date"), { target: { value: "2026-12-01" } });
    await user.click(within(dialog).getByLabelText("Mandatory"));
    await user.click(within(dialog).getByRole("button", { name: "Add Bill" }));

    await waitFor(() =>
      expect(createRecurring).toHaveBeenCalledWith({
        merchant_name: "Electricity",
        category_id: "food",
        expected_amount_minor: 125050,
        frequency: "MONTHLY",
        next_expected_date: "2026-12-01",
        is_mandatory: false,
      }),
    );
    expect(await screen.findByText("Electricity")).toBeTruthy();
  });

  it("Mark paid calls advance and moves the row to its next date", async () => {
    const user = userEvent.setup();
    vi.mocked(listRecurring).mockResolvedValue(rules);
    vi.mocked(advanceRecurring).mockResolvedValue(ruleFixture({ id: "gym", merchant_name: "Gym", expected_amount_minor: 150000, next_expected_date: "2026-12-18", is_mandatory: false }));
    render(<BillsSection categories={categories} />);
    await screen.findByText("Gym");

    await user.click(within(rowOf("Gym")).getByRole("button", { name: "Mark paid" }));

    expect(advanceRecurring).toHaveBeenCalledWith("gym", "2026-11-18");
    expect(await within(rowOf("Gym")).findByText("18 Dec")).toBeTruthy();
  });

  it("Pause sends is_active false and Resume sends it back (from the menu)", async () => {
    const user = userEvent.setup();
    vi.mocked(listRecurring).mockResolvedValue(rules);
    vi.mocked(updateRecurring)
      .mockResolvedValueOnce(ruleFixture({ id: "gym", merchant_name: "Gym", next_expected_date: "2026-11-18", is_mandatory: false, is_active: false }))
      .mockResolvedValueOnce(ruleFixture({ id: "gym", merchant_name: "Gym", next_expected_date: "2026-11-18", is_mandatory: false, is_active: true }));
    render(<BillsSection categories={categories} />);
    await screen.findByText("Gym");

    await chooseMenuAction(user, rowOf("Gym"), "Gym", "Pause");
    expect(updateRecurring).toHaveBeenLastCalledWith("gym", { is_active: false });
    const paused = (await screen.findByRole("heading", { name: "Paused" })).closest("section") as HTMLElement;
    expect(within(paused).getByText("Gym")).toBeTruthy();

    await chooseMenuAction(user, rowOf("Gym"), "Gym", "Resume");
    expect(updateRecurring).toHaveBeenLastCalledWith("gym", { is_active: true });
  });

  it("Delete asks for a second click in place before removing the bill", async () => {
    const user = userEvent.setup();
    vi.mocked(listRecurring).mockResolvedValue(rules);
    vi.mocked(deleteRecurring).mockResolvedValue();
    render(<BillsSection categories={categories} />);
    await screen.findByText("Gym");

    await chooseMenuAction(user, rowOf("Gym"), "Gym", "Delete");
    const confirm = within(rowOf("Gym")).getByRole("group", { name: "Delete Gym?" });
    expect(deleteRecurring).not.toHaveBeenCalled();

    await user.click(within(confirm).getByRole("button", { name: "Confirm Delete" }));
    await waitFor(() => expect(deleteRecurring).toHaveBeenCalledWith("gym"));
    await waitFor(() => expect(screen.queryByText("Gym")).toBeNull());
  });

  it("disables Mark paid while the delete confirmation for that row is open", async () => {
    const user = userEvent.setup();
    vi.mocked(listRecurring).mockResolvedValue(rules);
    render(<BillsSection categories={categories} />);
    await screen.findByText("Gym");

    await chooseMenuAction(user, rowOf("Gym"), "Gym", "Delete");
    within(rowOf("Gym")).getByRole("group", { name: "Delete Gym?" });
    const markPaid = within(rowOf("Gym")).getByRole("button", { name: "Mark paid" }) as HTMLButtonElement;
    expect(markPaid.disabled).toBe(true);
    const more = within(rowOf("Gym")).getByRole("button", { name: "More actions for Gym" }) as HTMLButtonElement;
    expect(more.disabled).toBe(true);
  });

  describe("price creep", () => {
    const creepRule = ruleFixture({
      id: "power",
      merchant_name: "Electricity",
      expected_amount_minor: 125050,
      next_expected_date: "2026-12-01",
      latest_charge_minor: 111650,
      latest_charge_date: "2026-11-05",
      price_change_bps: 1200,
      is_price_creep: true,
    });

    it("shows an Up percent badge and the last charge on the caption line", async () => {
      vi.mocked(listRecurring).mockResolvedValue([creepRule]);
      render(<BillsSection categories={categories} />);

      await screen.findByText("Electricity");
      const row = rowOf("Electricity");
      expect(within(row).getByText("Up 12%")).toBeTruthy();
      expect(within(row).getByText(moneyText("₹1,250.50"))).toBeTruthy();
      expect(within(row).getByText("Monthly · Last charged ₹1,116.50 on 5 Nov")).toBeTruthy();
    });

    it("shows one decimal for a rise under 10 percent", async () => {
      vi.mocked(listRecurring).mockResolvedValue([{ ...creepRule, price_change_bps: 550 }]);
      render(<BillsSection categories={categories} />);

      await screen.findByText("Electricity");
      expect(within(rowOf("Electricity")).getByText("Up 5.5%")).toBeTruthy();
    });

    it("hides the badge and the last charge when is_price_creep is false", async () => {
      vi.mocked(listRecurring).mockResolvedValue([{ ...creepRule, is_price_creep: false }]);
      render(<BillsSection categories={categories} />);

      await screen.findByText("Electricity");
      const row = rowOf("Electricity");
      expect(within(row).queryByText(/^Up /)).toBeNull();
      expect(within(row).queryByText(/Last charged/)).toBeNull();
    });

    it("hides the badge when the price-creep fields are absent from an older backend", async () => {
      vi.mocked(listRecurring).mockResolvedValue(rules);
      render(<BillsSection categories={categories} />);

      await screen.findByText("Netflix");
      expect(screen.queryByText(/^Up \d/)).toBeNull();
      expect(screen.queryByText(/Last charged/)).toBeNull();
    });

    it("rounds a rise just over 5 percent up to one decimal so it does not read as 5 percent", async () => {
      vi.mocked(listRecurring).mockResolvedValue([{ ...creepRule, price_change_bps: 501 }]);
      render(<BillsSection categories={categories} />);

      await screen.findByText("Electricity");
      expect(within(rowOf("Electricity")).getByText("Up 5.1%")).toBeTruthy();
    });

    it("omits the last-charge text when the earlier charge is unknown", async () => {
      vi.mocked(listRecurring).mockResolvedValue([
        { ...creepRule, latest_charge_minor: null, latest_charge_date: null },
      ]);
      render(<BillsSection categories={categories} />);

      await screen.findByText("Electricity");
      expect(within(rowOf("Electricity")).getByText("Up 12%")).toBeTruthy();
      expect(within(rowOf("Electricity")).queryByText(/Last charged/)).toBeNull();
    });
  });
});

describe("BillsSection overdue bills", () => {
  afterEach(() => {
    vi.useRealTimers();
  });

  it("marks an active bill past its due date as Overdue in its caption and in the hidden date label", async () => {
    vi.useFakeTimers({ toFake: ["Date"] });
    vi.setSystemTime(new Date("2026-12-24T10:00:00+05:30"));
    vi.mocked(listRecurring).mockResolvedValue([
      ruleFixture({ id: "late", merchant_name: "Late Gym", next_expected_date: "2026-12-20" }),
      ruleFixture({ id: "soon", merchant_name: "Soon Phone", next_expected_date: "2026-12-26" }),
      ruleFixture({ id: "later", merchant_name: "Later Rent", next_expected_date: "2027-01-20" }),
      ruleFixture({ id: "paused", merchant_name: "Paused Club", next_expected_date: "2026-12-01", is_active: false }),
    ]);
    render(<BillsSection categories={categories} />);

    await screen.findByText("Late Gym");
    expect(rowOf("Paused Club").textContent).not.toMatch(/overdue/i);
    const late = rowOf("Late Gym");
    expect(late.querySelector(".plan-bill-meta")?.textContent).toContain("Overdue");
    expect(within(late).getByText("Due 20 Dec 2026, overdue")).toBeTruthy();
    expect(within(rowOf("Soon Phone")).getByText("Due 26 Dec 2026, due soon")).toBeTruthy();
    expect(rowOf("Soon Phone").querySelector(".plan-bill-meta")?.textContent).not.toContain("Overdue");
    expect(within(rowOf("Later Rent")).getByText("Due 20 Jan 2027")).toBeTruthy();
    expect(rowOf("Later Rent").querySelector(".plan-bill-meta")?.textContent).not.toContain("Overdue");
  });
});

describe("BillsSection bill views", () => {
  const suggestion: RecurringSuggestion = {
    merchant_id: "m-spotify",
    merchant_name: "Spotify",
    category_id: "food",
    category_name: "Food",
    expected_amount_minor: 11900,
    frequency: "MONTHLY",
    occurrences: 3,
    last_charge_date: "2026-11-02",
    next_expected_date: "2026-12-02",
  };
  const emptyMonth = { month: "2026-12", today: "2026-12-24", total_minor: 0, items: [], overdue_items: [] };

  function viewSwitch(): HTMLElement {
    return screen.getByRole("group", { name: "Bills view" });
  }

  it("shows the List and Calendar switch only when there are bills", async () => {
    vi.mocked(listRecurring).mockResolvedValue([]);
    render(<BillsSection categories={categories} />);

    expect(await screen.findByText("No recurring bills yet. Add a bill to see what is due next.")).toBeTruthy();
    expect(screen.queryByRole("group", { name: "Bills view" })).toBeNull();
  });

  it("starts on the list with the List button pressed", async () => {
    vi.mocked(listRecurring).mockResolvedValue(rules);
    render(<BillsSection categories={categories} />);

    await screen.findByText("Netflix");
    expect(within(viewSwitch()).getByRole("button", { name: "List" }).getAttribute("aria-pressed")).toBe("true");
    expect(within(viewSwitch()).getByRole("button", { name: "Calendar" }).getAttribute("aria-pressed")).toBe("false");
    expect(screen.getAllByRole("button", { name: "Mark paid" }).length).toBeGreaterThan(0);
  });

  it("switches to the calendar, which loads the current month and hides the list and suggestions", async () => {
    const user = userEvent.setup();
    vi.mocked(listRecurring).mockResolvedValue(rules);
    vi.mocked(listRecurringSuggestions).mockResolvedValue([suggestion]);
    vi.mocked(getBillCalendar).mockResolvedValue(emptyMonth);
    render(<BillsSection categories={categories} />);
    await screen.findByText("Netflix");
    expect(screen.getByText("Spotify")).toBeTruthy();

    await user.click(within(viewSwitch()).getByRole("button", { name: "Calendar" }));

    expect(within(viewSwitch()).getByRole("button", { name: "Calendar" }).getAttribute("aria-pressed")).toBe("true");
    expect(await screen.findByText(/^No bills due in /)).toBeTruthy();
    expect(vi.mocked(getBillCalendar).mock.calls).toEqual([[undefined]]);
    expect(screen.queryAllByRole("button", { name: "Mark paid" })).toHaveLength(0);
    expect(screen.queryByText("Spotify")).toBeNull();

    await user.click(within(viewSwitch()).getByRole("button", { name: "List" }));
    expect(screen.getAllByRole("button", { name: "Mark paid" }).length).toBeGreaterThan(0);
    expect(screen.getByText("Spotify")).toBeTruthy();
  });

  it("loads the calendar again when a bill is added while it is open", async () => {
    const user = userEvent.setup();
    vi.mocked(listRecurring).mockResolvedValue(rules);
    vi.mocked(getBillCalendar).mockResolvedValue(emptyMonth);
    vi.mocked(createRecurring).mockImplementation(() => {
      clearLoaderCache();
      return Promise.resolve(ruleFixture({ id: "power", merchant_name: "Electricity" }));
    });
    render(<BillsSection categories={categories} />);
    await screen.findByText("Netflix");
    await user.click(within(viewSwitch()).getByRole("button", { name: "Calendar" }));
    await screen.findByText(/^No bills due in /);
    expect(getBillCalendar).toHaveBeenCalledTimes(1);

    await user.click(screen.getByRole("button", { name: "Add bill" }));
    const dialog = screen.getByRole("dialog", { name: "Add Bill" });
    await user.type(within(dialog).getByLabelText("Merchant"), "Electricity");
    await user.type(within(dialog).getByLabelText("Amount (₹)"), "1,250.50");
    await user.selectOptions(within(dialog).getByLabelText("Category"), "food");
    fireEvent.change(within(dialog).getByLabelText("Next due date"), { target: { value: "2026-12-01" } });
    await user.click(within(dialog).getByRole("button", { name: "Add Bill" }));
    await waitFor(() => expect(screen.queryByRole("dialog", { name: "Add Bill" })).toBeNull());
    expect(createRecurring).toHaveBeenCalledTimes(1);
    await waitFor(() => expect(getBillCalendar).toHaveBeenCalledTimes(2));
  });

  it("loads the calendar again when Mark paid finishes after the view changed", async () => {
    const user = userEvent.setup();
    let finish: (rule: RecurringRule) => void = () => undefined;
    vi.mocked(listRecurring).mockResolvedValue(rules);
    vi.mocked(getBillCalendar).mockResolvedValue(emptyMonth);
    vi.mocked(advanceRecurring).mockReturnValue(new Promise((resolve) => (finish = resolve)));
    render(<BillsSection categories={categories} />);
    await screen.findByText("Netflix");
    await user.click(within(rowOf("Netflix")).getByRole("button", { name: "Mark paid" }));
    await user.click(within(viewSwitch()).getByRole("button", { name: "Calendar" }));
    await screen.findByText(/^No bills due in /);

    clearLoaderCache();
    finish(ruleFixture({ id: "netflix", merchant_name: "Netflix" }));
    await waitFor(() => expect(getBillCalendar).toHaveBeenCalledTimes(2));
  });

  it("keeps the action error visible in both views", async () => {
    const user = userEvent.setup();
    vi.mocked(listRecurring).mockResolvedValue(rules);
    vi.mocked(advanceRecurring).mockRejectedValue(new Error("boom"));
    vi.mocked(getBillCalendar).mockResolvedValue(emptyMonth);
    render(<BillsSection categories={categories} />);
    await screen.findByText("Netflix");
    await user.click(within(rowOf("Netflix")).getByRole("button", { name: "Mark paid" }));
    expect(await screen.findByText("Could not mark this bill as paid. Try again.")).toBeTruthy();

    await user.click(within(viewSwitch()).getByRole("button", { name: "Calendar" }));
    expect(await screen.findByText(/^No bills due in /)).toBeTruthy();
    expect(screen.getByRole("alert").textContent).toBe("Could not mark this bill as paid. Try again.");

    await user.click(within(viewSwitch()).getByRole("button", { name: "List" }));
    expect(screen.getByRole("alert").textContent).toBe("Could not mark this bill as paid. Try again.");
  });
});
