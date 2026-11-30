import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it, vi } from "vitest";
import { reverseTransaction } from "../../api/transactions";
import { ReverseSection } from "./ReverseSection";
import { makeTransaction } from "./testFixtures";

vi.mock("../../api/transactions", () => ({ reverseTransaction: vi.fn() }));

async function openConfirmation(user: ReturnType<typeof userEvent.setup>) {
  render(<ReverseSection transaction={makeTransaction()} onReversed={vi.fn()} />);
  await user.click(screen.getByRole("button", { name: "Reverse Transaction" }));
}

describe("ReverseSection Post Reversal button while the request is in flight", () => {
  it("keeps focus on the button and leaves it enabled (aria-disabled, not disabled)", async () => {
    vi.mocked(reverseTransaction).mockReset();
    vi.mocked(reverseTransaction).mockReturnValue(new Promise(() => {}));
    const user = userEvent.setup();
    await openConfirmation(user);

    await user.click(screen.getByRole("button", { name: "Post Reversal" }));

    const busy = screen.getByRole("button", { name: "Posting…" });
    expect(busy.hasAttribute("disabled")).toBe(false);
    expect(busy.getAttribute("aria-disabled")).toBe("true");
    expect(document.activeElement).toBe(busy);
  });

  it("does not post a second reversal when clicked again while in flight", async () => {
    vi.mocked(reverseTransaction).mockReset();
    vi.mocked(reverseTransaction).mockReturnValue(new Promise(() => {}));
    const user = userEvent.setup();
    await openConfirmation(user);

    await user.click(screen.getByRole("button", { name: "Post Reversal" }));
    await user.click(screen.getByRole("button", { name: "Posting…" }));

    expect(reverseTransaction).toHaveBeenCalledTimes(1);
  });

  it("does not post again after a successful reversal, even though the section stays mounted", async () => {
    vi.mocked(reverseTransaction).mockReset();
    vi.mocked(reverseTransaction).mockResolvedValue(makeTransaction());
    const onReversed = vi.fn();
    const user = userEvent.setup();
    render(<ReverseSection transaction={makeTransaction()} onReversed={onReversed} />);
    await user.click(screen.getByRole("button", { name: "Reverse Transaction" }));

    await user.click(screen.getByRole("button", { name: "Post Reversal" }));
    await vi.waitFor(() => expect(onReversed).toHaveBeenCalledTimes(1));
    await user.click(screen.getByRole("button", { name: "Posting…" }));

    expect(reverseTransaction).toHaveBeenCalledTimes(1);
  });
});
