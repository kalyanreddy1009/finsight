import { act, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { beforeEach, describe, expect, it, vi } from "vitest";
import { ApiError } from "../../api/client";
import {
  createRecurring,
  dismissRecurringSuggestion,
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

  it("keeps the row, shows the error and leaves focus on its Dismiss when the dismiss fails", async () => {
    const user = userEvent.setup();
    vi.mocked(dismissRecurringSuggestion).mockRejectedValue(new Error("offline"));
    render(<BillsSection categories={categories} />);
    const dismiss = await screen.findByRole("button", { name: "Dismiss Netflix" });
    await user.click(dismiss);

    expect(await screen.findByText(DISMISS_ERROR)).toBeTruthy();
    expect(screen.getByRole("alert").textContent).toBe(DISMISS_ERROR);
    expect(screen.getByRole("button", { name: "Add Netflix" })).toBeTruthy();
    expect(dismiss.hasAttribute("aria-disabled")).toBe(false);
    expect((dismiss as HTMLButtonElement).disabled).toBe(false);
    expect(document.activeElement).toBe(dismiss);
  });

  it("clears the old error when a retry succeeds", async () => {
    const user = userEvent.setup();
    vi.mocked(dismissRecurringSuggestion).mockRejectedValueOnce(new Error("offline")).mockResolvedValueOnce(undefined);
    render(<BillsSection categories={categories} />);
    await user.click(await screen.findByRole("button", { name: "Dismiss Netflix" }));
    expect(await screen.findByText(DISMISS_ERROR)).toBeTruthy();

    await user.click(screen.getByRole("button", { name: "Dismiss Netflix" }));

    await waitFor(() => expect(screen.queryByRole("button", { name: "Add Netflix" })).toBeNull());
    expect(screen.queryByRole("alert")).toBeNull();
    expect(dismissRecurringSuggestion).toHaveBeenCalledTimes(2);
  });

  it("marks the row busy with aria-disabled and sends nothing on a second click", async () => {
    const pending = deferred<void>();
    vi.mocked(dismissRecurringSuggestion).mockReturnValue(pending.promise);
    render(<BillsSection categories={categories} />);
    const dismiss = await screen.findByRole("button", { name: "Dismiss Netflix" });

    fireEvent.click(dismiss);
    fireEvent.click(dismiss);

    await waitFor(() => expect(dismiss.getAttribute("aria-disabled")).toBe("true"));
    expect(screen.getByRole("button", { name: "Add Netflix" }).getAttribute("aria-disabled")).toBe("true");
    expect((dismiss as HTMLButtonElement).disabled).toBe(false);
    expect(dismissRecurringSuggestion).toHaveBeenCalledTimes(1);
    await act(async () => {
      pending.resolve();
    });
  });

  it("makes only its own row busy while two dismissals run, and never drops focus to the body", async () => {
    const user = userEvent.setup();
    const first = deferred<void>();
    const second = deferred<void>();
    vi.mocked(listRecurringSuggestions).mockResolvedValue([netflix, gym, insurance]);
    vi.mocked(dismissRecurringSuggestion).mockImplementation((id) => (id === "m-netflix" ? first.promise : second.promise));
    render(<BillsSection categories={categories} />);
    await user.click(await screen.findByRole("button", { name: "Dismiss Netflix" }));
    await user.click(screen.getByRole("button", { name: "Dismiss Gym" }));

    expect(screen.getByRole("button", { name: "Dismiss Gym" }).getAttribute("aria-disabled")).toBe("true");
    expect(screen.getByRole("button", { name: "Add Insurance" }).hasAttribute("aria-disabled")).toBe(false);
    expect(screen.getByRole("button", { name: "Dismiss Insurance" }).hasAttribute("aria-disabled")).toBe(false);

    await act(async () => {
      first.resolve();
    });
    await waitFor(() => expect(screen.queryByRole("button", { name: "Add Netflix" })).toBeNull());
    expect(screen.getByRole("button", { name: "Dismiss Gym" }).getAttribute("aria-disabled")).toBe("true");

    await act(async () => {
      second.reject(new Error("offline"));
    });
    expect(await screen.findByText(DISMISS_ERROR)).toBeTruthy();
    expect(screen.getByRole("button", { name: "Dismiss Gym" }).hasAttribute("aria-disabled")).toBe(false);
    expect(document.activeElement).not.toBe(document.body);
    expect(document.activeElement).toBe(screen.getByRole("button", { name: "Dismiss Gym" }));
  });

  it("does not move focus when a slow dismiss resolves after focus went elsewhere", async () => {
    const user = userEvent.setup();
    const pending = deferred<void>();
    vi.mocked(listRecurringSuggestions).mockResolvedValue([netflix, gym]);
    vi.mocked(dismissRecurringSuggestion).mockReturnValue(pending.promise);
    render(<BillsSection categories={categories} />);
    await user.click(await screen.findByRole("button", { name: "Dismiss Netflix" }));
    const addBill = screen.getByRole("button", { name: "Add bill" });
    act(() => addBill.focus());

    await act(async () => {
      pending.resolve();
    });
    await waitFor(() => expect(screen.queryByRole("button", { name: "Add Netflix" })).toBeNull());
    expect(document.activeElement).toBe(addBill);
  });

  it("does not move focus when a dismiss resolves while the bill dialog is open, and Cancel returns focus to that row's Add", async () => {
    const user = userEvent.setup();
    const pending = deferred<void>();
    vi.mocked(listRecurringSuggestions).mockResolvedValue([netflix, gym, insurance]);
    vi.mocked(dismissRecurringSuggestion).mockReturnValue(pending.promise);
    render(<BillsSection categories={categories} />);
    await user.click(await screen.findByRole("button", { name: "Dismiss Netflix" }));
    await user.click(screen.getByRole("button", { name: "Add Insurance" }));
    const dialog = screen.getByRole("dialog", { name: "Add Bill" });

    await act(async () => {
      pending.resolve();
    });
    await waitFor(() => expect(screen.queryByRole("button", { name: "Add Netflix" })).toBeNull());
    expect(screen.getByRole("dialog", { name: "Add Bill" })).toBe(dialog);

    await user.click(within(dialog).getByRole("button", { name: "Cancel" }));
    expect(document.activeElement).toBe(screen.getByRole("button", { name: "Add Insurance" }));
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

describe("BillSuggestions: a saved bill removes its suggestion", () => {
  it("removes the suggestion after an edit saves the same merchant", async () => {
    const user = userEvent.setup();
    const saved = ruleFixture({ id: "netflix", merchant_name: "Netflix" });
    vi.mocked(listRecurring).mockResolvedValue([saved]);
    vi.mocked(updateRecurring).mockResolvedValue(saved);
    render(<BillsSection categories={categories} />);
    const billRow = (await screen.findByRole("button", { name: "More actions for Netflix" })).closest("li") as HTMLElement;
    await chooseMenuAction(user, billRow, "Netflix", "Edit");
    await user.click(within(screen.getByRole("dialog", { name: "Edit Bill" })).getByRole("button", { name: "Save Bill" }));

    await waitFor(() => expect(screen.queryByRole("button", { name: "Add Netflix" })).toBeNull());
    expect(suggestedHeading()).toBeNull();
  });

  it("removes the suggestion after an ordinary Add saves the same merchant, without moving focus", async () => {
    const user = userEvent.setup();
    vi.mocked(createRecurring).mockResolvedValue(ruleFixture({ id: "typed", merchant_name: "Netflix", merchant_id: "m-netflix", is_mandatory: false }));
    render(<BillsSection categories={categories} />);
    await user.click(await screen.findByRole("button", { name: "Add bill" }));
    const dialog = screen.getByRole("dialog", { name: "Add Bill" });
    await user.type(within(dialog).getByLabelText("Merchant"), "Netflix");
    await user.type(within(dialog).getByLabelText("Amount (₹)"), "499");
    await user.selectOptions(within(dialog).getByLabelText("Category"), "food");
    await user.click(within(dialog).getByRole("button", { name: "Add Bill" }));

    await waitFor(() => expect(screen.queryByRole("button", { name: "Add Netflix" })).toBeNull());
    expect(document.activeElement).toBe(screen.getByRole("button", { name: "Add bill" }));
  });
});

describe("BillSuggestions: remounting", () => {
  it("keeps a dismissed row gone after the section remounts", async () => {
    const user = userEvent.setup();
    vi.mocked(listRecurringSuggestions).mockResolvedValue([netflix, gym]);
    vi.mocked(dismissRecurringSuggestion).mockResolvedValue(undefined);
    const first = render(<BillsSection categories={categories} />);
    await user.click(await screen.findByRole("button", { name: "Dismiss Netflix" }));
    await waitFor(() => expect(screen.queryByRole("button", { name: "Add Netflix" })).toBeNull());
    first.unmount();

    vi.mocked(listRecurringSuggestions).mockReturnValue(new Promise(() => {}));
    render(<BillsSection categories={categories} />);
    expect(await screen.findByRole("button", { name: "Add Gym" })).toBeTruthy();
    await settle();
    expect(screen.queryByRole("button", { name: "Add Netflix" })).toBeNull();
  });

  it("keeps a dismissed row gone when a stale reload finishes after another write cleared the cache", async () => {
    const user = userEvent.setup();
    vi.mocked(listRecurringSuggestions).mockResolvedValue([netflix, gym]);
    vi.mocked(dismissRecurringSuggestion).mockResolvedValue(undefined);
    const first = render(<BillsSection categories={categories} />);
    await user.click(await screen.findByRole("button", { name: "Dismiss Netflix" }));
    await waitFor(() => expect(screen.queryByRole("button", { name: "Add Netflix" })).toBeNull());
    first.unmount();

    const stale = deferred<RecurringSuggestion[]>();
    vi.mocked(listRecurringSuggestions).mockReturnValueOnce(stale.promise).mockResolvedValue([gym]);
    render(<BillsSection categories={categories} />);
    act(() => clearLoaderCache());
    await act(async () => {
      stale.resolve([netflix, gym]);
    });
    await settle();
    expect(screen.queryByRole("button", { name: "Add Netflix" })).toBeNull();
    expect(screen.getByRole("button", { name: "Add Gym" })).toBeTruthy();
  });
});

describe("BillSuggestions: categories that load after the form opens", () => {
  const rent: Category = {
    id: "rent",
    name: "Rent",
    parent_category_id: null,
    category_type: "EXPENSE",
    default_tax_section: "NONE",
    is_discretionary: true,
    is_sensitive_private: false,
    is_system_category: false,
    created_at: "2026-01-01T00:00:00Z",
  };

  it("applies the suggested category once the categories load", async () => {
    const user = userEvent.setup();
    const { rerender } = render(<BillsSection categories={null} />);
    await user.click(await screen.findByRole("button", { name: "Add Netflix" }));
    const select = within(screen.getByRole("dialog", { name: "Add Bill" })).getByLabelText("Category") as HTMLSelectElement;
    expect(select.value).toBe("");

    rerender(<BillsSection categories={categories} />);
    await waitFor(() => expect(select.value).toBe("food"));
  });

  it("keeps the category the owner picked when the categories load", async () => {
    const user = userEvent.setup();
    const { rerender } = render(<BillsSection categories={null} />);
    await user.click(await screen.findByRole("button", { name: "Add Netflix" }));
    rerender(<BillsSection categories={[...categories, rent]} />);
    const select = within(screen.getByRole("dialog", { name: "Add Bill" })).getByLabelText("Category") as HTMLSelectElement;
    await waitFor(() => expect(select.value).toBe("food"));

    await user.selectOptions(select, "rent");
    rerender(<BillsSection categories={[...categories, rent]} />);
    expect(select.value).toBe("rent");
  });

  it("leaves the category empty when the suggested category is not an expense", async () => {
    const user = userEvent.setup();
    vi.mocked(listRecurringSuggestions).mockResolvedValue([suggestionFixture({ merchant_id: "m-pay", merchant_name: "Payroll", category_id: "salary" })]);
    const { rerender } = render(<BillsSection categories={null} />);
    await user.click(await screen.findByRole("button", { name: "Add Payroll" }));
    rerender(<BillsSection categories={categories} />);

    const dialog = screen.getByRole("dialog", { name: "Add Bill" });
    expect((within(dialog).getByLabelText("Category") as HTMLSelectElement).value).toBe("");
    await settle();
    await user.click(within(dialog).getByRole("button", { name: "Add Bill" }));
    expect(await within(dialog).findByText("Choose a spending category.")).toBeTruthy();
    expect(createRecurring).not.toHaveBeenCalled();
  });
});

function deferred<T>() {
  let resolve: (value: T) => void = () => undefined;
  let reject: (error: unknown) => void = () => undefined;
  const promise = new Promise<T>((resolveValue, rejectValue) => {
    resolve = resolveValue;
    reject = rejectValue;
  });
  return { promise, resolve, reject };
}
