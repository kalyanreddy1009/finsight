import { render, screen } from "@testing-library/react";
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

describe("TransactionRow avatar and amount tone", () => {
  it("shows the uppercase first letter of the category in a hidden avatar", () => {
    const { container } = renderRow({ category_name: "groceries" });

    const avatar = container.querySelector(".tx-avatar") as HTMLElement;
    expect(avatar.textContent).toBe("G");
    expect(avatar.getAttribute("aria-hidden")).toBe("true");
  });

  it("shows ? in the avatar when the row has no category", () => {
    const { container } = renderRow({ category_name: null });

    expect((container.querySelector(".tx-avatar") as HTMLElement).textContent).toBe("?");
  });

  it("marks money in with the positive tone and leaves money out in the default text color", () => {
    const { container } = renderRow({ direction: "CREDIT" });
    expect(container.querySelector(".row-amount")?.classList.contains("tx-amount--in")).toBe(true);
  });

  it("does not tone money out", () => {
    const { container } = renderRow({ direction: "DEBIT" });
    expect(container.querySelector(".row-amount")?.classList.contains("tx-amount--in")).toBe(false);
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
