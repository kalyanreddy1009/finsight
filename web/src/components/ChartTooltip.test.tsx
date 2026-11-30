import { render, screen } from "@testing-library/react";
import { afterEach, describe, expect, it } from "vitest";
import { ChartTooltip } from "./ChartTooltip";

let anchor: HTMLButtonElement | null = null;

function makeAnchor(): HTMLButtonElement {
  const button = document.createElement("button");
  button.textContent = "anchor";
  document.body.appendChild(button);
  anchor = button;
  return button;
}

describe("ChartTooltip", () => {
  afterEach(() => {
    anchor?.remove();
    anchor = null;
  });

  it("renders a role tooltip into document.body, outside its parent", () => {
    const { container } = render(
      <ChartTooltip id="tip-1" anchors={{ current: [makeAnchor()] }} index={0}>
        November 2026
      </ChartTooltip>,
    );

    const tooltip = screen.getByRole("tooltip");
    expect(tooltip.id).toBe("tip-1");
    expect(tooltip.className).toContain("chart-tooltip");
    expect(tooltip.textContent).toBe("November 2026");
    expect(tooltip.parentElement).toBe(document.body);
    expect(container.contains(tooltip)).toBe(false);
  });

  it("positions itself with fixed coordinates", () => {
    render(
      <ChartTooltip id="tip-2" anchors={{ current: [makeAnchor()] }} index={0}>
        text
      </ChartTooltip>,
    );

    const tooltip = screen.getByRole("tooltip");
    expect(tooltip.style.left).toMatch(/px$/);
    expect(tooltip.style.top).toMatch(/px$/);
  });
});
