import { act, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { beforeEach, describe, expect, it, vi } from "vitest";
import { ApiError } from "../../api/client";
import {
  createRecurring,
  dismissRecurringSuggestion,
  listRecurring,
  listRecurringSuggestions,
  type RecurringRule,
  type RecurringSuggestion,
} from "../../api/recurring";
import type { Category } from "../../api/types";
import { clearLoaderCache } from "../../hooks/loaderCache";
import { installDialogStub } from "../transactions/testDialog";
import { BillsSection } from "./BillsSection";
import { moneyText } from "./testMoney";

vi.mock("../../api/recurring", () => ({
  listRecurring: vi.fn(),
  listRecurringSuggestions: vi.fn(),
  dismissRecurringSuggestion: vi.fn(),
  createRecurring: vi.fn(),
  updateRecurring: vi.fn(),
  advanceRecurring: vi.fn(),
  deleteRecurring: vi.fn(),
}));

const DISMISS_ERROR = "Could not dismiss this suggestion. Try again.";
const SUGGESTED_HEADING = "Suggested";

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
  {
    id: "salary",
    name: "Salary",
    parent_category_id: null,
    category_type: "INCOME",
    default_tax_section: "NONE",
    is_discretionary: true,
    is_sensitive_private: false,
    is_system_category: false,
    created_at: "2026-01-01T00:00:00Z",
  },
];

function suggestionFixture(overrides: Partial<RecurringSuggestion> & Pick<RecurringSuggestion, "merchant_id" | "merchant_name">): RecurringSuggestion {
  return {
    category_id: "food",
    category_name: "Food",
    expected_amount_minor: 49900,
    frequency: "MONTHLY",
    occurrences: 5,
    last_charge_date: "2026-12-05",
    next_expected_date: "2027-01-05",
    ...overrides,
  };
}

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

const netflix = suggestionFixture({ merchant_id: "m-netflix", merchant_name: "Netflix" });
const gym = suggestionFixture({ merchant_id: "m-gym", merchant_name: "Gym", expected_amount_minor: 150000, occurrences: 1 });
const insurance = suggestionFixture({ merchant_id: "m-insurance", merchant_name: "Insurance", frequency: "YEARLY" });

const savedBill = ruleFixture({ id: "electric", merchant_name: "Electricity", expected_amount_minor: 125050 });

beforeEach(() => {
  clearLoaderCache();
  installDialogStub();
  vi.resetAllMocks();
  vi.mocked(listRecurring).mockResolvedValue([savedBill]);
  vi.mocked(listRecurringSuggestions).mockResolvedValue([netflix]);
});

// Lets pending loader promises settle before asserting that something is absent.
async function settle(): Promise<void> {
  await act(async () => {
    await new Promise((resolve) => setTimeout(resolve, 0));
  });
}

function suggestionRow(name: string): HTMLElement {
  const row = screen.getByRole("button", { name: `Add ${name}` }).closest("li");
  expect(row).not.toBeNull();
  return row as HTMLElement;
}

function suggestedHeading(): HTMLElement | null {
  return screen.queryByRole("heading", { name: SUGGESTED_HEADING });
}

describe("BillSuggestions: rows", () => {
  it("shows each suggestion with its caption, amount, and Add and Dismiss buttons", async () => {
    render(<BillsSection categories={categories} />);

    expect(await screen.findByRole("heading", { name: SUGGESTED_HEADING })).toBeTruthy();
    expect(screen.getByText("Charges that repeat. Nothing is added until you choose Add.")).toBeTruthy();
    const row = suggestionRow("Netflix");
    expect(within(row).getByText("Netflix").className).toContain("row-title");
    expect(within(row).getByText("Monthly · 5 charges · last on 5 Dec")).toBeTruthy();
    expect(within(row).getByText(moneyText("₹499.00"))).toBeTruthy();
    expect(within(row).getByRole("button", { name: "Add Netflix" }).textContent).toBe("Add");
    expect(within(row).getByRole("button", { name: "Dismiss Netflix" }).textContent).toBe("Dismiss");
  });

  it("uses the singular for one charge", async () => {
    vi.mocked(listRecurringSuggestions).mockResolvedValue([gym]);
    render(<BillsSection categories={categories} />);

    expect(await screen.findByText("Monthly · 1 charge · last on 5 Dec")).toBeTruthy();
    expect(screen.queryByText(/1 charges/)).toBeNull();
  });

  it("keeps the suggestions in the order the backend sends them", async () => {
    vi.mocked(listRecurringSuggestions).mockResolvedValue([insurance, netflix]);
    const { container } = render(<BillsSection categories={categories} />);

    await screen.findByRole("button", { name: "Add Insurance" });
    const names = Array.from(container.querySelectorAll(".plan-suggestion .row-title")).map((node) => node.textContent);
    expect(names).toEqual(["Insurance", "Netflix"]);
  });
});

describe("BillSuggestions: when nothing is shown", () => {
  it("shows nothing for suggestions while they load, and the bills still show", async () => {
    vi.mocked(listRecurringSuggestions).mockReturnValue(new Promise(() => {}));
    render(<BillsSection categories={categories} />);

    expect(await screen.findByText("Electricity")).toBeTruthy();
    expect(suggestedHeading()).toBeNull();
  });

  it("shows nothing when the suggestions fail to load, and the bills still show", async () => {
    vi.mocked(listRecurringSuggestions).mockRejectedValue(new Error("offline"));
    render(<BillsSection categories={categories} />);

    expect(await screen.findByText("Electricity")).toBeTruthy();
    await settle();
    expect(suggestedHeading()).toBeNull();
    expect(screen.queryByRole("alert")).toBeNull();
  });

  it("shows nothing for an empty suggestion list", async () => {
    vi.mocked(listRecurringSuggestions).mockResolvedValue([]);
    render(<BillsSection categories={categories} />);

    expect(await screen.findByText("Electricity")).toBeTruthy();
    await settle();
    expect(suggestedHeading()).toBeNull();
  });

  it("shows nothing for suggestions while the bills are loading", async () => {
    vi.mocked(listRecurring).mockReturnValue(new Promise(() => {}));
    render(<BillsSection categories={categories} />);

    expect(await screen.findByRole("status")).toBeTruthy();
    await waitFor(() => expect(listRecurringSuggestions).toHaveBeenCalled());
    await settle();
    expect(suggestedHeading()).toBeNull();
  });

  it("shows nothing for suggestions when the bills fail to load", async () => {
    vi.mocked(listRecurring).mockRejectedValue(new Error("offline"));
    render(<BillsSection categories={categories} />);

    expect(await screen.findByText("Could not load your bills. Check your connection and try again.")).toBeTruthy();
    await waitFor(() => expect(listRecurringSuggestions).toHaveBeenCalled());
    await settle();
    expect(suggestedHeading()).toBeNull();
  });

  it("shows the suggestions under the empty bills state", async () => {
    vi.mocked(listRecurring).mockResolvedValue([]);
    render(<BillsSection categories={categories} />);

    expect(await screen.findByText("No recurring bills yet. Add a bill to see what is due next.")).toBeTruthy();
    expect(await screen.findByRole("button", { name: "Add Netflix" })).toBeTruthy();
    expect(suggestedHeading()).not.toBeNull();
  });
});

describe("BillSuggestions: Add", () => {
  it("opens the bill form prefilled from the suggestion, with Mandatory off and the merchant locked", async () => {
    const user = userEvent.setup();
    render(<BillsSection categories={categories} />);
    await user.click(await screen.findByRole("button", { name: "Add Netflix" }));

    const dialog = screen.getByRole("dialog", { name: "Add Bill" });
    const merchant = within(dialog).getByLabelText("Merchant") as HTMLInputElement;
    expect(merchant.value).toBe("Netflix");
    expect(merchant.disabled).toBe(true);
    expect(within(dialog).getByText("This bill is linked to the merchant in your transactions.")).toBeTruthy();
    expect((within(dialog).getByLabelText("Amount (₹)") as HTMLInputElement).value).toBe("499.00");
    expect((within(dialog).getByLabelText("Category") as HTMLSelectElement).value).toBe("food");
    expect((within(dialog).getByLabelText("Frequency") as HTMLSelectElement).value).toBe("MONTHLY");
    expect((within(dialog).getByLabelText("Next due date") as HTMLInputElement).value).toBe("2027-01-05");
    expect((within(dialog).getByRole("switch", { name: "Mandatory" }) as HTMLInputElement).checked).toBe(false);
  });

  it("posts the form as a new bill, then lists the bill and removes the suggestion", async () => {
    const user = userEvent.setup();
    vi.mocked(createRecurring).mockResolvedValue(ruleFixture({ id: "new-netflix", merchant_name: "Netflix", next_expected_date: "2027-01-05", is_mandatory: false }));
    render(<BillsSection categories={categories} />);
    await user.click(await screen.findByRole("button", { name: "Add Netflix" }));
    const dialog = screen.getByRole("dialog", { name: "Add Bill" });
    await user.click(within(dialog).getByRole("button", { name: "Add Bill" }));

    await waitFor(() =>
      expect(createRecurring).toHaveBeenCalledWith({
        merchant_name: "Netflix",
        category_id: "food",
        expected_amount_minor: 49900,
        frequency: "MONTHLY",
        next_expected_date: "2027-01-05",
        is_mandatory: false,
      }),
    );
    await waitFor(() => expect(screen.queryByRole("dialog", { name: "Add Bill" })).toBeNull());
    expect(screen.queryByRole("button", { name: "Add Netflix" })).toBeNull();
    expect(suggestedHeading()).toBeNull();
    expect(screen.getByText("Netflix").className).toContain("row-title");
  });

  it("cancel closes the form and keeps the suggestion", async () => {
    const user = userEvent.setup();
    render(<BillsSection categories={categories} />);
    await user.click(await screen.findByRole("button", { name: "Add Netflix" }));

    await user.click(within(screen.getByRole("dialog", { name: "Add Bill" })).getByRole("button", { name: "Cancel" }));

    expect(screen.queryByRole("dialog", { name: "Add Bill" })).toBeNull();
    expect(screen.getByRole("button", { name: "Add Netflix" })).toBeTruthy();
    expect(createRecurring).not.toHaveBeenCalled();
  });

  it("keeps the form open and the suggestion listed when saving fails", async () => {
    const user = userEvent.setup();
    vi.mocked(createRecurring).mockRejectedValue(new ApiError(500, "SERVER_ERROR", "Could not save the bill."));
    render(<BillsSection categories={categories} />);
    await user.click(await screen.findByRole("button", { name: "Add Netflix" }));
    const dialog = screen.getByRole("dialog", { name: "Add Bill" });
    await user.click(within(dialog).getByRole("button", { name: "Add Bill" }));

    expect(await within(dialog).findByText("Could not save the bill.")).toBeTruthy();
    expect(screen.getByRole("dialog", { name: "Add Bill" })).toBeTruthy();
    expect(screen.getByRole("button", { name: "Add Netflix" })).toBeTruthy();
  });

  it("leaves the category empty when the suggested category is not an expense, and asks for one", async () => {
    const user = userEvent.setup();
    vi.mocked(listRecurringSuggestions).mockResolvedValue([suggestionFixture({ merchant_id: "m-pay", merchant_name: "Payroll", category_id: "salary" })]);
    render(<BillsSection categories={categories} />);
    await user.click(await screen.findByRole("button", { name: "Add Payroll" }));
    const dialog = screen.getByRole("dialog", { name: "Add Bill" });
    expect((within(dialog).getByLabelText("Category") as HTMLSelectElement).value).toBe("");

    await user.click(within(dialog).getByRole("button", { name: "Add Bill" }));

    expect(await within(dialog).findByText("Choose a spending category.")).toBeTruthy();
    expect(createRecurring).not.toHaveBeenCalled();
  });

  it("ordinary Add bill still opens an empty form with Mandatory on", async () => {
    const user = userEvent.setup();
    render(<BillsSection categories={categories} />);
    await user.click(await screen.findByRole("button", { name: "Add bill" }));

    const dialog = screen.getByRole("dialog", { name: "Add Bill" });
    expect((within(dialog).getByLabelText("Merchant") as HTMLInputElement).value).toBe("");
    expect((within(dialog).getByLabelText("Merchant") as HTMLInputElement).disabled).toBe(false);
    expect(within(dialog).queryByText("This bill is linked to the merchant in your transactions.")).toBeNull();
    expect((within(dialog).getByRole("switch", { name: "Mandatory" }) as HTMLInputElement).checked).toBe(true);
  });
});

describe("BillSuggestions: Dismiss", () => {
  it("sends the dismiss for that merchant and removes the row", async () => {
    const user = userEvent.setup();
    vi.mocked(dismissRecurringSuggestion).mockResolvedValue(undefined);
    render(<BillsSection categories={categories} />);
    await user.click(await screen.findByRole("button", { name: "Dismiss Netflix" }));

    await waitFor(() => expect(screen.queryByRole("button", { name: "Add Netflix" })).toBeNull());
    expect(dismissRecurringSuggestion).toHaveBeenCalledWith("m-netflix");
    expect(suggestedHeading()).toBeNull();
  });

  it("keeps the row and shows the error when the dismiss fails", async () => {
    const user = userEvent.setup();
    vi.mocked(dismissRecurringSuggestion).mockRejectedValue(new Error("offline"));
    render(<BillsSection categories={categories} />);
    await user.click(await screen.findByRole("button", { name: "Dismiss Netflix" }));

    expect(await screen.findByText(DISMISS_ERROR)).toBeTruthy();
    expect(screen.getByRole("alert").textContent).toBe(DISMISS_ERROR);
    expect(screen.getByRole("button", { name: "Add Netflix" })).toBeTruthy();
    expect((screen.getByRole("button", { name: "Dismiss Netflix" }) as HTMLButtonElement).disabled).toBe(false);
  });

  it("disables the row while the dismiss runs and sends nothing on a second click", async () => {
    vi.mocked(dismissRecurringSuggestion).mockReturnValue(new Promise(() => {}));
    render(<BillsSection categories={categories} />);
    const dismiss = await screen.findByRole("button", { name: "Dismiss Netflix" });

    fireEvent.click(dismiss);
    fireEvent.click(dismiss);

    await waitFor(() => expect((screen.getByRole("button", { name: "Dismiss Netflix" }) as HTMLButtonElement).disabled).toBe(true));
    expect((screen.getByRole("button", { name: "Add Netflix" }) as HTMLButtonElement).disabled).toBe(true);
    expect(dismissRecurringSuggestion).toHaveBeenCalledTimes(1);
  });
});

describe("BillSuggestions: focus after a row leaves", () => {
  it("moves focus to the next suggestion's Add when a middle row is dismissed", async () => {
    const user = userEvent.setup();
    vi.mocked(listRecurringSuggestions).mockResolvedValue([netflix, gym, insurance]);
    vi.mocked(dismissRecurringSuggestion).mockResolvedValue(undefined);
    render(<BillsSection categories={categories} />);
    await user.click(await screen.findByRole("button", { name: "Dismiss Gym" }));

    await waitFor(() => expect(screen.queryByRole("button", { name: "Add Gym" })).toBeNull());
    expect(document.activeElement).toBe(screen.getByRole("button", { name: "Add Insurance" }));
  });

  it("moves focus to the previous suggestion's Add when the last row is dismissed", async () => {
    const user = userEvent.setup();
    vi.mocked(listRecurringSuggestions).mockResolvedValue([netflix, gym]);
    vi.mocked(dismissRecurringSuggestion).mockResolvedValue(undefined);
    render(<BillsSection categories={categories} />);
    await user.click(await screen.findByRole("button", { name: "Dismiss Gym" }));

    await waitFor(() => expect(screen.queryByRole("button", { name: "Add Gym" })).toBeNull());
    expect(document.activeElement).toBe(screen.getByRole("button", { name: "Add Netflix" }));
  });

  it("moves focus to the Bills heading when the last suggestion is dismissed", async () => {
    const user = userEvent.setup();
    vi.mocked(dismissRecurringSuggestion).mockResolvedValue(undefined);
    render(<BillsSection categories={categories} />);
    await user.click(await screen.findByRole("button", { name: "Dismiss Netflix" }));

    await waitFor(() => expect(suggestedHeading()).toBeNull());
    const heading = screen.getByRole("heading", { name: "Bills" });
    expect(heading.getAttribute("tabindex")).toBe("-1");
    expect(document.activeElement).toBe(heading);
  });

  it("moves focus to the next suggestion's Add when a suggestion is added", async () => {
    const user = userEvent.setup();
    vi.mocked(listRecurringSuggestions).mockResolvedValue([netflix, gym]);
    vi.mocked(createRecurring).mockResolvedValue(ruleFixture({ id: "new-netflix", merchant_name: "Netflix", is_mandatory: false }));
    render(<BillsSection categories={categories} />);
    await user.click(await screen.findByRole("button", { name: "Add Netflix" }));
    await user.click(within(screen.getByRole("dialog", { name: "Add Bill" })).getByRole("button", { name: "Add Bill" }));

    await waitFor(() => expect(screen.queryByRole("dialog", { name: "Add Bill" })).toBeNull());
    expect(document.activeElement).toBe(screen.getByRole("button", { name: "Add Gym" }));
  });
});

describe("BillSuggestions: accessible names", () => {
  it("names each button with its visible word and the merchant", async () => {
    render(<BillsSection categories={categories} />);

    expect(await screen.findByRole("button", { name: "Add Netflix" })).toBeTruthy();
    expect(screen.getByRole("button", { name: "Dismiss Netflix" })).toBeTruthy();
  });

  it("labels the suggestions section with its heading", async () => {
    render(<BillsSection categories={categories} />);

    const heading = await screen.findByRole("heading", { name: SUGGESTED_HEADING });
    const section = heading.closest("section") as HTMLElement;
    expect(section.getAttribute("aria-labelledby")).toBe(heading.id);
  });
});
