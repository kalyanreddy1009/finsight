import { render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { beforeEach, describe, expect, it, vi } from "vitest";
import { createCategory, listCategories, setCategoryEssential, setCategoryPrivate } from "../../api/categories";
import { getBudget } from "../../api/budgets";
import { listGoals } from "../../api/goals";
import { listRecurring, listRecurringSuggestions } from "../../api/recurring";
import { getTaxSummary } from "../../api/tax";
import type { Category } from "../../api/types";
import { clearLoaderCache } from "../../hooks/loaderCache";
import { installDialogStub } from "../transactions/testDialog";
import { PlanPage } from "./PlanPage";

vi.mock("../../api/categories", () => ({
  listCategories: vi.fn(),
  createCategory: vi.fn(),
  setCategoryEssential: vi.fn(),
  setCategoryPrivate: vi.fn(),
}));
vi.mock("../../api/budgets", () => ({ getBudget: vi.fn(), saveBudget: vi.fn(), deleteBudget: vi.fn() }));
vi.mock("../../api/recurring", () => ({
  listRecurring: vi.fn(),
  listRecurringSuggestions: vi.fn(),
  dismissRecurringSuggestion: vi.fn(),
  createRecurring: vi.fn(),
  updateRecurring: vi.fn(),
  advanceRecurring: vi.fn(),
  deleteRecurring: vi.fn(),
}));
vi.mock("../../api/goals", () => ({ listGoals: vi.fn(), createGoal: vi.fn(), updateGoal: vi.fn(), deleteGoal: vi.fn() }));
vi.mock("../../api/tax", () => ({ getTaxSummary: vi.fn() }));

function categoryFixture(overrides: Partial<Category> & Pick<Category, "id" | "name">): Category {
  return {
    parent_category_id: null,
    category_type: "EXPENSE",
    default_tax_section: "NONE",
    is_discretionary: true,
    is_sensitive_private: false,
    is_system_category: false,
    created_at: "2026-01-01T00:00:00Z",
    ...overrides,
  };
}

const categories: Category[] = [
  categoryFixture({ id: "c1", name: "Groceries", default_tax_section: "80C", is_discretionary: false, is_sensitive_private: true }),
  categoryFixture({ id: "c2", name: "Uncategorized", is_system_category: true }),
  categoryFixture({ id: "c3", name: "Salary", category_type: "INCOME" }),
];

beforeEach(() => {
  installDialogStub();
  clearLoaderCache();
  vi.resetAllMocks();
  vi.mocked(getBudget).mockResolvedValue({ month: "2026-11", budget: null });
  vi.mocked(listRecurring).mockResolvedValue([]);
  vi.mocked(listRecurringSuggestions).mockResolvedValue([]);
  vi.mocked(listGoals).mockResolvedValue([]);
  vi.mocked(getTaxSummary).mockResolvedValue({ fy: 2026, start_date: "2026-04-01", end_date: "2027-03-31", sections: [], total_minor: 0 });
});

function groupOf(heading: string): HTMLElement {
  const section = screen.getByRole("heading", { name: heading }).closest("section");
  expect(section).not.toBeNull();
  return section as HTMLElement;
}

describe("PlanPage categories", () => {
  it("lists categories grouped under Spending and Income with their secondary facts", async () => {
    vi.mocked(listCategories).mockResolvedValue(categories);
    render(<PlanPage />);
    await screen.findByText("Groceries");

    const spending = groupOf("Spending");
    expect(within(spending).getByText("Groceries")).toBeTruthy();
    expect(within(spending).getByText("Tax 80C")).toBeTruthy();
    expect(within(spending).getByText("Essential")).toBeTruthy();
    expect(within(spending).getByText("Private")).toBeTruthy();
    expect(within(spending).getByText("Built in")).toBeTruthy();
    expect(within(groupOf("Income")).getByText("Salary")).toBeTruthy();
  });

  it("shows Budget, Bills, Goals, Categories and Tax in that order", async () => {
    vi.mocked(listCategories).mockResolvedValue(categories);
    const { container } = render(<PlanPage />);
    await screen.findByText("Groceries");
    await screen.findByText("No tax-tagged transactions in this year. Set a tax section on a transaction to see it here.");

    const headings = Array.from(container.querySelectorAll(".section-title")).map((node) => node.textContent);
    expect(headings).toEqual(["Budget", "Bills", "Goals", "Categories", "Tax"]);
  });

  it("uses the standard bordered button for Add category, not the filled primary one", async () => {
    vi.mocked(listCategories).mockResolvedValue(categories);
    render(<PlanPage />);

    const addCategory = await screen.findByRole("button", { name: "Add category" });
    expect(addCategory.classList.contains("btn-secondary")).toBe(true);
    expect(addCategory.classList.contains("btn-primary")).toBe(false);
  });

  it("submits is_discretionary false when Essential spending is checked", async () => {
    const user = userEvent.setup();
    vi.mocked(listCategories).mockResolvedValue([]);
    vi.mocked(createCategory).mockResolvedValue(categoryFixture({ id: "c9", name: "Gym" }));
    render(<PlanPage />);

    await user.click(await screen.findByRole("button", { name: "Add category" }));
    const dialog = screen.getByRole("dialog", { name: "Add category" });
    await user.type(within(dialog).getByLabelText("Name"), "  Gym  ");
    await user.click(within(dialog).getByLabelText("Essential spending"));
    await user.click(within(dialog).getByRole("button", { name: "Add category" }));

    await waitFor(() =>
      expect(createCategory).toHaveBeenCalledWith({
        name: "Gym",
        category_type: "EXPENSE",
        default_tax_section: "NONE",
        is_discretionary: false,
        is_sensitive_private: false,
      }),
    );
  });

  it("asks for a name before submitting", async () => {
    const user = userEvent.setup();
    vi.mocked(listCategories).mockResolvedValue([]);
    render(<PlanPage />);

    await user.click(await screen.findByRole("button", { name: "Add category" }));
    const dialog = screen.getByRole("dialog", { name: "Add category" });
    await user.click(within(dialog).getByRole("button", { name: "Add category" }));

    expect(within(dialog).getByText("Enter a name for the category.")).toBeTruthy();
    expect(createCategory).not.toHaveBeenCalled();
  });

  it("keeps one stable categories root across loading and loaded", async () => {
    let resolve: (value: Category[]) => void = () => undefined;
    vi.mocked(listCategories).mockReturnValue(new Promise<Category[]>((done) => (resolve = done)));
    const { container } = render(<PlanPage />);
    const root = container.querySelector(".plan-categories");
    expect(root).not.toBeNull();
    expect(await within(root as HTMLElement).findByText("Loading categories…")).toBeTruthy();

    resolve(categories);
    await screen.findByText("Groceries");
    expect(container.querySelector(".plan-categories")).toBe(root);
    expect(root?.parentElement?.hasAttribute("data-enter")).toBe(true);
  });

  it("renders the boolean options as native switches that toggle from the keyboard", async () => {
    const user = userEvent.setup();
    vi.mocked(listCategories).mockResolvedValue([]);
    render(<PlanPage />);

    await user.click(await screen.findByRole("button", { name: "Add category" }));
    const dialog = screen.getByRole("dialog", { name: "Add category" });
    const essential = within(dialog).getByRole("switch", { name: "Essential spending" }) as HTMLInputElement;
    expect(essential.type).toBe("checkbox");
    expect(essential.checked).toBe(false);

    essential.focus();
    await user.keyboard(" ");
    expect(essential.checked).toBe(true);
    await user.keyboard(" ");
    expect(essential.checked).toBe(false);
  });
});

describe("PlanPage essential marks", () => {
  const withOptional = [...categories, categoryFixture({ id: "c4", name: "Fun", is_discretionary: true })];

  async function openMenu(user: ReturnType<typeof userEvent.setup>, name: string) {
    await user.click(screen.getByRole("button", { name: `More actions for ${name}` }));
  }

  it("offers the opposite mark on spending categories and no menu on built-in or income rows", async () => {
    const user = userEvent.setup();
    vi.mocked(listCategories).mockResolvedValue(withOptional);
    render(<PlanPage />);
    await screen.findByText("Groceries");

    await openMenu(user, "Groceries");
    expect(screen.getByRole("menuitem", { name: "Mark as optional" })).toBeTruthy();
    await user.keyboard("{Escape}");
    await openMenu(user, "Fun");
    expect(screen.getByRole("menuitem", { name: "Mark as essential" })).toBeTruthy();
    await user.keyboard("{Escape}");
    expect(screen.queryByRole("button", { name: "More actions for Uncategorized" })).toBeNull();
  });

  it("offers only the assistant item on income categories", async () => {
    const user = userEvent.setup();
    vi.mocked(listCategories).mockResolvedValue(categories);
    render(<PlanPage />);
    await screen.findByText("Salary");

    await openMenu(user, "Salary");
    const items = screen.getAllByRole("menuitem");
    expect(items.map((item) => item.textContent)).toEqual(["Hide from the assistant"]);
  });

  it("shows and announces the saved mark, and keeps focus in a menu reopened while saving", async () => {
    const user = userEvent.setup();
    vi.mocked(listCategories).mockResolvedValue(categories);
    let finish: (value: Category) => void = () => undefined;
    vi.mocked(setCategoryEssential).mockReturnValue(
      new Promise<Category>((resolve) => {
        finish = resolve;
      }),
    );
    render(<PlanPage />);
    await screen.findByText("Groceries");

    await openMenu(user, "Groceries");
    await user.click(screen.getByRole("menuitem", { name: "Mark as optional" }));

    expect(setCategoryEssential).toHaveBeenCalledWith("c1", false);
    await openMenu(user, "Groceries");
    finish(categoryFixture({ id: "c1", name: "Groceries", is_discretionary: true }));

    const item = await screen.findByRole("menuitem", { name: "Mark as essential" });
    expect(document.activeElement).toBe(item);
    expect(screen.getByText("Groceries marked as optional.").getAttribute("role")).toBe("status");
    expect(listCategories).toHaveBeenCalledTimes(1);
  });

  it("shows an alert in the row and keeps focus on the menu button when the change fails", async () => {
    const user = userEvent.setup();
    vi.mocked(listCategories).mockResolvedValue(categories);
    vi.mocked(setCategoryEssential).mockRejectedValue(new Error("offline"));
    render(<PlanPage />);
    await screen.findByText("Groceries");

    await openMenu(user, "Groceries");
    await user.click(screen.getByRole("menuitem", { name: "Mark as optional" }));

    const alert = await screen.findByRole("alert");
    expect(alert.textContent).toBe("Could not change this category. Try again.");
    expect(document.activeElement).toBe(screen.getByRole("button", { name: "More actions for Groceries" }));
    expect(listCategories).toHaveBeenCalledTimes(1);
  });

  it("sends one request when the mark is activated again while it is saving", async () => {
    const user = userEvent.setup();
    let finish: (value: Category) => void = () => undefined;
    vi.mocked(listCategories).mockResolvedValue(categories);
    vi.mocked(setCategoryEssential).mockReturnValue(
      new Promise<Category>((resolve) => {
        finish = resolve;
      }),
    );
    render(<PlanPage />);
    await screen.findByText("Groceries");

    await openMenu(user, "Groceries");
    await user.click(screen.getByRole("menuitem", { name: "Mark as optional" }));
    await openMenu(user, "Groceries");
    await user.click(screen.getByRole("menuitem", { name: "Mark as optional" }));

    expect(setCategoryEssential).toHaveBeenCalledTimes(1);
    finish(categoryFixture({ id: "c1", name: "Groceries" }));
    expect(await screen.findByText(/^Groceries marked as/)).toBeTruthy();
  });
});

describe("PlanPage assistant visibility", () => {
  const withOptional = [...categories, categoryFixture({ id: "c4", name: "Fun", is_discretionary: true })];

  function rowOf(name: string): HTMLElement {
    const row = screen.getByRole("button", { name: `More actions for ${name}` }).closest("li");
    expect(row).not.toBeNull();
    return row as HTMLElement;
  }

  async function openMenu(user: ReturnType<typeof userEvent.setup>, name: string) {
    await user.click(screen.getByRole("button", { name: `More actions for ${name}` }));
  }

  it("lists the essential and assistant items on spending categories, in that order", async () => {
    const user = userEvent.setup();
    vi.mocked(listCategories).mockResolvedValue(withOptional);
    render(<PlanPage />);
    await screen.findByText("Fun");

    await openMenu(user, "Fun");
    const items = screen.getAllByRole("menuitem");
    expect(items.map((item) => item.textContent)).toEqual(["Mark as essential", "Hide from the assistant"]);
  });

  it("shows the Show item on a private category and sends is_sensitive_private false", async () => {
    const user = userEvent.setup();
    vi.mocked(listCategories).mockResolvedValue(categories);
    vi.mocked(setCategoryPrivate).mockResolvedValue(categoryFixture({ id: "c1", name: "Groceries", is_discretionary: false }));
    render(<PlanPage />);
    await screen.findByText("Groceries");

    await openMenu(user, "Groceries");
    await user.click(screen.getByRole("menuitem", { name: "Show to the assistant" }));

    expect(setCategoryPrivate).toHaveBeenCalledWith("c1", false);
    expect(await screen.findByText("Groceries is now visible to the assistant.")).toBeTruthy();
    expect(screen.queryByText("Private")).toBeNull();
  });

  it("hides a visible category and shows the Private tag once saved", async () => {
    const user = userEvent.setup();
    vi.mocked(listCategories).mockResolvedValue(withOptional);
    vi.mocked(setCategoryPrivate).mockResolvedValue(categoryFixture({ id: "c4", name: "Fun", is_discretionary: true, is_sensitive_private: true }));
    render(<PlanPage />);
    await screen.findByText("Fun");

    await openMenu(user, "Fun");
    await user.click(screen.getByRole("menuitem", { name: "Hide from the assistant" }));

    expect(setCategoryPrivate).toHaveBeenCalledWith("c4", true);
    expect(await screen.findByText("Fun is now hidden from the assistant.")).toBeTruthy();
    expect(within(rowOf("Fun")).getByText("Private")).toBeTruthy();
  });

  it("keeps the old tag and shows the error when the change fails", async () => {
    const user = userEvent.setup();
    vi.mocked(listCategories).mockResolvedValue(categories);
    vi.mocked(setCategoryPrivate).mockRejectedValue(new Error("offline"));
    render(<PlanPage />);
    await screen.findByText("Groceries");

    await openMenu(user, "Groceries");
    await user.click(screen.getByRole("menuitem", { name: "Show to the assistant" }));

    const alert = await screen.findByRole("alert");
    expect(alert.textContent).toBe("Could not change this category. Try again.");
    expect(within(rowOf("Groceries")).getByText("Private")).toBeTruthy();
  });

  it("sends one request when the assistant item is activated again while it is saving", async () => {
    const user = userEvent.setup();
    let finish: (value: Category) => void = () => undefined;
    vi.mocked(listCategories).mockResolvedValue(withOptional);
    vi.mocked(setCategoryPrivate).mockReturnValue(
      new Promise<Category>((resolve) => {
        finish = resolve;
      }),
    );
    render(<PlanPage />);
    await screen.findByText("Fun");

    await openMenu(user, "Fun");
    await user.click(screen.getByRole("menuitem", { name: "Hide from the assistant" }));
    await openMenu(user, "Fun");
    await user.click(screen.getByRole("menuitem", { name: "Hide from the assistant" }));

    expect(setCategoryPrivate).toHaveBeenCalledTimes(1);
    finish(categoryFixture({ id: "c4", name: "Fun", is_discretionary: true, is_sensitive_private: true }));
    expect(await screen.findByText("Fun is now hidden from the assistant.")).toBeTruthy();
  });

  it("describes the hide switch in the add dialog with the aggregate-total hint", async () => {
    const user = userEvent.setup();
    vi.mocked(listCategories).mockResolvedValue([]);
    render(<PlanPage />);

    await user.click(await screen.findByRole("button", { name: "Add category" }));
    const dialog = screen.getByRole("dialog", { name: "Add category" });
    const hide = within(dialog).getByRole("switch", { name: "Hide from the assistant" });
    expect(hide.getAttribute("aria-describedby")).toBeTruthy();
    expect(hide.getAttribute("aria-describedby")).toBe(within(dialog).getByText(/combined total/).id);
    expect(within(dialog).getByText("The assistant sees only one combined total for hidden categories, never their names or transactions.")).toBeTruthy();
  });
});
