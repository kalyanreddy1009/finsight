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
  it("renders the ranked rows in spend order with name, amount and share", () => {
    render(<CategorySpend categories={categories} />);

    const names = rows().map((row) => row.querySelector(".cat-name")?.textContent);
    expect(names).toEqual(["Rent", "Food", "Fun"]);
    expect(within(rows()[0] as HTMLElement).getByText("60%")).toBeTruthy();
    expect(within(rows()[1] as HTMLElement).getByText("36%")).toBeTruthy();
    expect(within(rows()[2] as HTMLElement).getByText("4%")).toBeTruthy();
  });

  it("scales each fill with transform rather than width", () => {
    render(<CategorySpend categories={categories} />);

    const fills = Array.from(document.querySelectorAll<HTMLElement>(".cat-fill"));
    expect(fills).toHaveLength(3);
    for (const fill of fills) {
      expect(fill.getAttribute("style")).toContain("scaleX(");
      expect(fill.getAttribute("style")).not.toContain("width");
    }
    expect(fills[0]?.getAttribute("style")).toContain("scaleX(0.6)");
  });

  it("renders the empty state without rows when there is no spending", () => {
    render(<CategorySpend categories={[]} />);

    expect(document.querySelectorAll(".cat-row")).toHaveLength(0);
    expect(screen.getByText("No spending has been recorded this month yet.")).toBeTruthy();
  });
});
