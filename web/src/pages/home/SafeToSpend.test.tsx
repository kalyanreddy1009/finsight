import { fireEvent, render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it } from "vitest";
import type { SafeToSpend as SafeToSpendData } from "../../api/types";
import { SafeToSpend } from "./SafeToSpend";

const safe: SafeToSpendData = {
  liquid_cash_minor: 10000000,
  card_liability_minor: 1000000,
  upcoming_obligations_minor: 2000000,
  goal_locks_minor: 500000,
  safe_to_spend_minor: 6500000,
  daily_safe_burn_minor: 250000,
  is_liquidity_deficit: false,
  deficit_minor: 0,
  days_remaining_in_month: 18,
};

function segment(key: string): Element {
  return document.querySelector(`.breakdown-segment.seg-${key}`) as Element;
}

function legend(key: string): HTMLElement {
  return document.querySelector(`.legend-row[data-key="${key}"]`) as HTMLElement;
}

describe("SafeToSpend figure", () => {
  it("names the figure by its final amount, whatever digits are counting up", () => {
    render(<SafeToSpend safe={safe} />);

    expect(screen.getByRole("img", { name: "₹65,000.00" }).classList.contains("amount")).toBe(true);
  });
});

describe("SafeToSpend breakdown interaction", () => {
  it("highlights the matching legend item when a segment is hovered, and clears on leave", async () => {
    const user = userEvent.setup();
    render(<SafeToSpend safe={safe} />);

    await user.hover(segment("bills"));

    expect(legend("bills").classList.contains("is-active")).toBe(true);
    expect(legend("cards").classList.contains("is-dim")).toBe(true);
    await user.unhover(segment("bills"));
    expect(document.querySelectorAll(".is-active, .is-dim")).toHaveLength(0);
  });

  it("highlights the matching segment when a legend item is hovered, and clears on leave", async () => {
    const user = userEvent.setup();
    render(<SafeToSpend safe={safe} />);

    await user.hover(legend("goals"));

    expect(segment("goals").classList.contains("is-active")).toBe(true);
    expect(segment("cards").classList.contains("is-dim")).toBe(true);
    await user.unhover(legend("goals"));
    expect(document.querySelectorAll(".is-active, .is-dim")).toHaveLength(0);
  });

  it("does not highlight on touch pointers", () => {
    render(<SafeToSpend safe={safe} />);

    fireEvent.pointerEnter(segment("bills"), { pointerType: "touch" });

    expect(document.querySelectorAll(".is-active, .is-dim")).toHaveLength(0);
  });

  it("leaves legend rows out of the tab order", () => {
    render(<SafeToSpend safe={safe} />);

    expect(legend("cards").hasAttribute("tabindex")).toBe(false);
    expect(legend("cards").tabIndex).toBe(-1);
  });

  it("keeps segments pointer-only and hidden from assistive tech", () => {
    render(<SafeToSpend safe={safe} />);

    expect(segment("cards").getAttribute("aria-hidden")).toBe("true");
    expect(segment("cards").hasAttribute("tabindex")).toBe(false);
  });
});
