import { render, screen, within } from "@testing-library/react";
import { describe, expect, it } from "vitest";
import type { CategoryInsight, SpendingSplitTotals } from "../../api/types";
import { CategorySpend } from "./CategorySpend";
import { splitParts } from "./splitParts";

const categories: CategoryInsight[] = [
  { category_id: "c-rent", name: "Rent", spent_minor: 600000, previous_minor: 0, share_bp: 6000 },
];

function split(overrides: Partial<SpendingSplitTotals>): SpendingSplitTotals {
  return { essential_minor: 0, optional_minor: 0, uncategorized_minor: 0, ...overrides };
}


describe("splitParts", () => {
  it("returns the non-zero parts in Essential, Optional, Uncategorized order with shares of the positive total", () => {
    const parts = splitParts(split({ essential_minor: 600000, optional_minor: 300000, uncategorized_minor: 100000 }));

    expect(parts.map((part) => [part.key, part.label, part.shareBp])).toEqual([
      ["essential", "Essential", 6000],
      ["optional", "Optional", 3000],
      ["uncategorized", "Uncategorized", 1000],
    ]);
  });

  it("drops zero parts and gives a negative part no share", () => {
    const parts = splitParts(split({ essential_minor: 1000, optional_minor: -200 }));

    expect(parts).toEqual([
      { key: "essential", label: "Essential", minor: 1000, shareBp: 10000 },
      { key: "optional", label: "Optional", minor: -200, shareBp: null },
    ]);
  });

  it("rounds shares to tenths of a percent that add up to exactly 100%", () => {
    const parts = splitParts(split({ essential_minor: 1, optional_minor: 2 }));

    expect(parts.map((part) => part.shareBp)).toEqual([3330, 6670]);
    const thirds = splitParts(split({ essential_minor: 1, optional_minor: 1, uncategorized_minor: 1 }));
    expect(thirds.reduce((sum, part) => sum + (part.shareBp ?? 0), 0)).toBe(10000);
    const real = splitParts(split({ essential_minor: 13920000, optional_minor: 452800 }));
    expect(real.map((part) => part.shareBp)).toEqual([9680, 320]);
  });
});

describe("CategorySpend with the essential and optional split", () => {
  it("shows the split under the category list when essential or optional has spending", () => {
    render(<CategorySpend categories={categories} split={split({ essential_minor: 600000, optional_minor: 400000 })} />);

    expect(screen.getByRole("heading", { name: "Essential and optional" })).toBeTruthy();
    const rows = screen.getAllByRole("listitem").filter((item) => item.classList.contains("split-row"));
    expect(rows.map((row) => row.querySelector(".split-name")?.textContent)).toEqual(["Essential", "Optional"]);
    expect(rows[0]?.querySelector(".split-amount")?.textContent).toBe("₹6,000.00");
    expect(within(rows[0] as HTMLElement).getByText("60%")).toBeTruthy();
    expect(within(rows[1] as HTMLElement).getByText("40%")).toBeTruthy();
  });

  it("hides the panel section when no split is given", () => {
    const { container } = render(<CategorySpend categories={categories} />);

    expect(screen.queryByRole("heading", { name: "Essential and optional" })).toBeNull();
    expect(container.querySelector(".split")).toBeNull();
  });

  it("hides the split when only uncategorized spending is positive", () => {
    render(<CategorySpend categories={categories} split={split({ uncategorized_minor: 50000 })} />);

    expect(screen.queryByRole("heading", { name: "Essential and optional" })).toBeNull();
  });

  it("shows the uncategorized caption only when that part is positive", () => {
    const caption = "Sort uncategorized spending into categories to include it.";
    const { unmount } = render(<CategorySpend categories={categories} split={split({ essential_minor: 100, uncategorized_minor: 50 })} />);
    expect(screen.getByText(caption)).toBeTruthy();
    unmount();

    render(<CategorySpend categories={categories} split={split({ essential_minor: 100, uncategorized_minor: -50 })} />);
    expect(screen.queryByText(caption)).toBeNull();
  });

  it("gives a negative part an amount but no percent", () => {
    const { container } = render(<CategorySpend categories={categories} split={split({ essential_minor: 1000, optional_minor: -200 })} />);

    const rows = Array.from(container.querySelectorAll<HTMLElement>(".split-row"));
    expect(rows).toHaveLength(2);
    expect(rows[1]?.querySelector(".split-percent")).toBeNull();
    expect(rows[1]?.querySelector(".split-amount")?.textContent).toBe("−₹2.00");
  });
});
