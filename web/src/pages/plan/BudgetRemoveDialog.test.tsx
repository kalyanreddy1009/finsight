import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it, vi } from "vitest";
import { deleteBudget } from "../../api/budgets";
import { installDialogStub } from "../transactions/testDialog";
import { BudgetRemoveDialog } from "./BudgetRemoveDialog";

vi.mock("../../api/budgets", () => ({ deleteBudget: vi.fn() }));

function renderDialog() {
  installDialogStub();
  render(
    <BudgetRemoveDialog open month="2026-11" monthName="November 2026" onClose={vi.fn()} onRemoved={vi.fn()} />,
  );
}

describe("BudgetRemoveDialog confirm button while the removal is in flight", () => {
  it("keeps focus on the button and leaves it enabled (aria-disabled, not disabled)", async () => {
    vi.mocked(deleteBudget).mockReset();
    vi.mocked(deleteBudget).mockReturnValue(new Promise(() => {}));
    const user = userEvent.setup();
    renderDialog();

    await user.click(screen.getByRole("button", { name: "Yes, Remove Budget" }));

    const busy = screen.getByRole("button", { name: "Removing…" });
    expect(busy.hasAttribute("disabled")).toBe(false);
    expect(busy.getAttribute("aria-disabled")).toBe("true");
    expect(document.activeElement).toBe(busy);
  });

  it("does not send a second delete when clicked again while in flight", async () => {
    vi.mocked(deleteBudget).mockReset();
    vi.mocked(deleteBudget).mockReturnValue(new Promise(() => {}));
    const user = userEvent.setup();
    renderDialog();

    await user.click(screen.getByRole("button", { name: "Yes, Remove Budget" }));
    await user.click(screen.getByRole("button", { name: "Removing…" }));

    expect(deleteBudget).toHaveBeenCalledTimes(1);
  });

  it("does not send a second delete after a successful removal, even though the dialog stays mounted", async () => {
    vi.mocked(deleteBudget).mockReset();
    vi.mocked(deleteBudget).mockResolvedValue(undefined);
    const onRemoved = vi.fn();
    const user = userEvent.setup();
    installDialogStub();
    render(<BudgetRemoveDialog open month="2026-11" monthName="November 2026" onClose={vi.fn()} onRemoved={onRemoved} />);

    await user.click(screen.getByRole("button", { name: "Yes, Remove Budget" }));
    await vi.waitFor(() => expect(onRemoved).toHaveBeenCalledTimes(1));
    await user.click(screen.getByRole("button", { name: "Removing…" }));

    expect(deleteBudget).toHaveBeenCalledTimes(1);
  });
});
