import { render, screen, within } from "@testing-library/react";
import { describe, expect, it } from "vitest";
import { TransactionRow } from "./TransactionRow";
import { makeTransaction } from "./testFixtures";

function renderRow(overrides: Parameters<typeof makeTransaction>[0]) {
  return render(
    <ul>
      <TransactionRow transaction={makeTransaction(overrides)} onSelect={() => undefined} />
    </ul>,
  );
}

describe("TransactionRow content", () => {
  it("shows the display name, a category chip, the caption and a signed amount", () => {
    const { container } = renderRow({
      clean_description: null,
      description: "ZOMATO BLR IN",
      category_name: "Food",
      account_name: "SBI Salary Account",
      amount_minor: 45000,
      direction: "DEBIT",
    });

    const row = screen.getByRole("button", { name: /Zomato/ });
    expect(within(row).getByText("Zomato")).toBeTruthy();
    expect(within(row).getByText("Food · SBI Salary Account")).toBeTruthy();
    expect(row.textContent).toContain("−₹450.00");
    expect(container.querySelector(".category-chip")?.getAttribute("aria-hidden")).toBe("true");
    expect(container.querySelector(".tx-review-dot")).toBeNull();
  });

  it("marks a needs-review row with a dot and a caption prefix", () => {
    const { container } = renderRow({
      review_status: "PENDING_REVIEW",
      category_name: "Food",
      account_name: "SBI Salary Account",
    });

    expect(screen.getByText("Needs review · Food · SBI Salary Account")).toBeTruthy();
    expect(container.querySelector(".tx-review-dot")?.getAttribute("aria-hidden")).toBe("true");
  });

  it("shows money in with a plus sign and the positive tone", () => {
    const { container } = renderRow({ direction: "CREDIT", amount_minor: 1000000 });

    expect(screen.getByRole("button").textContent).toContain("+₹10,000.00");
    expect(container.querySelector(".tx-amount")?.classList.contains("tx-amount--in")).toBe(true);
  });

  it("leaves money out in the neutral text colour", () => {
    const { container } = renderRow({ direction: "DEBIT" });

    expect(container.querySelector(".tx-amount")?.classList.contains("tx-amount--in")).toBe(false);
  });

  it("has no chevron and no letter avatar", () => {
    const { container } = renderRow({});

    expect(container.querySelector(".row-chevron, .tx-avatar")).toBeNull();
  });
});

describe("TransactionRow split expenses", () => {
  it("shows Your share when the user's share differs from the expense amount", () => {
    renderRow({ transaction_type: "EXPENSE", amount_minor: 100000, user_share_minor: 40000 });

    expect(screen.getByText("Your share ₹400.00")).toBeTruthy();
  });

  it("shows no share line for an expense that is not split", () => {
    renderRow({ transaction_type: "EXPENSE", amount_minor: 100000, user_share_minor: 100000 });

    expect(screen.queryByText(/Your share/)).toBeNull();
  });
});
