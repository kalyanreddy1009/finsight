import { render } from "@testing-library/react";
import { describe, expect, it } from "vitest";
import { CategoryChip } from "./CategoryChip";

describe("CategoryChip", () => {
  it("tints the chip with the category family's hue and hides it from assistive technology", () => {
    const { container } = render(<CategoryChip name="Groceries" />);
    const chip = container.querySelector(".category-chip");
    expect(chip?.getAttribute("data-family")).toBe("groceries");
    expect(chip?.getAttribute("style")).toContain("--chip-hue: var(--cat-groceries)");
    expect(chip?.getAttribute("aria-hidden")).toBe("true");
  });

  it("takes the family from the prop over the category name when one is given", () => {
    const { container } = render(<CategoryChip name={null} family="transfer" />);
    const chip = container.querySelector(".category-chip");
    expect(chip?.getAttribute("data-family")).toBe("transfer");
    expect(chip?.getAttribute("style")).toContain("--chip-hue: var(--cat-transfer)");
  });

  it("uses the other family for an uncategorised row", () => {
    const { container } = render(<CategoryChip name={null} size="sm" />);
    expect(container.querySelector(".category-chip.is-sm")?.getAttribute("data-family")).toBe("other");
  });
});
