import { render, screen, within } from "@testing-library/react";
import { describe, expect, it } from "vitest";
import type { CategoryInsight } from "../../api/types";
import { CategorySpend } from "./CategorySpend";

const categories: CategoryInsight[] = [
  { category_id: "c-food", name: "Food", spent_minor: 1200000, previous_minor: 0, share_bp: 3600 },
  { category_id: "c-rent", name: "Rent", spent_minor: 2000000, previous_minor: 0, share_bp: 6000 },
  { category_id: "c-fun", name: "Fun", spent_minor: 125000, previous_minor: 0, share_bp: 400 },
];

function rows(): HTMLElement[] {
  return screen.getAllByRole("listitem").filter((item) => item.classList.contains("cat-row"));
}

describe("CategorySpend", () => {
  it("titles the panel Where it went and renders the ranked rows in spend order with name, amount and share", () => {
    render(<CategorySpend categories={categories} />);

    expect(screen.getByRole("heading", { name: "Where it went" })).toBeTruthy();
    const names = rows().map((row) => row.querySelector(".cat-name")?.textContent);
    expect(names).toEqual(["Rent", "Food", "Fun"]);
    expect(within(rows()[0] as HTMLElement).getByText("60%")).toBeTruthy();
    expect(rows()[0]?.querySelector(".cat-amount")?.textContent).toBe("₹20,000.00");
    expect(within(rows()[1] as HTMLElement).getByText("36%")).toBeTruthy();
    expect(within(rows()[2] as HTMLElement).getByText("4%")).toBeTruthy();
  });

  it("scales each fill with transform rather than width and tints it with the category hue", () => {
    render(<CategorySpend categories={categories} />);

    const fills = Array.from(document.querySelectorAll<HTMLElement>(".cat-fill"));
    expect(fills).toHaveLength(3);
    for (const fill of fills) {
      expect(fill.getAttribute("style")).toContain("scaleX(");
      expect(fill.getAttribute("style")).not.toContain("width");
    }
    expect(fills[0]?.getAttribute("style")).toContain("scaleX(0.6)");
    expect(rows()[0]?.style.getPropertyValue("--chip-hue")).toBe("var(--cat-utilities)");
  });

  it("shows at most six rows and folds the rest into one Other row", () => {
    const many: CategoryInsight[] = Array.from({ length: 8 }, (_, index) => ({
      category_id: `c${index}`,
      name: `Category ${index}`,
      spent_minor: (8 - index) * 100000,
      previous_minor: 0,
      share_bp: (8 - index) * 100,
    }));

    render(<CategorySpend categories={many} />);

    const names = rows().map((row) => row.querySelector(".cat-name")?.textContent);
    expect(names).toEqual(["Category 0", "Category 1", "Category 2", "Category 3", "Category 4", "Category 5", "Other"]);
    // Categories 6 and 7 spent 2,00,000 + 1,00,000 paise at 200 + 100 bp.
    expect(rows()[6]?.querySelector(".cat-amount")?.textContent).toBe("₹3,000.00");
    expect(within(rows()[6] as HTMLElement).getByText("3%")).toBeTruthy();
  });

  it("renders a compact empty state: one caption, no list", () => {
    const { container } = render(<CategorySpend categories={[]} />);

    expect(screen.getByText("No spending yet this month.")).toBeTruthy();
    expect(screen.queryByRole("list")).toBeNull();
    expect(container.querySelectorAll(".cat-row")).toHaveLength(0);
    expect(container.querySelector(".category-panel")?.children).toHaveLength(2);
  });

  it("treats categories with no spending as empty", () => {
    render(<CategorySpend categories={[{ category_id: "x", name: "Food", spent_minor: 0, previous_minor: 0, share_bp: 0 }]} />);

    expect(screen.getByText("No spending yet this month.")).toBeTruthy();
  });
});
