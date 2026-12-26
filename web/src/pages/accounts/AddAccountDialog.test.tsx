import { render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { beforeAll, beforeEach, describe, expect, it, vi } from "vitest";
import { createAccount } from "../../api/accounts";
import { ApiError } from "../../api/client";
import { AddAccountDialog } from "./AddAccountDialog";

vi.mock("../../api/accounts", () => ({ createAccount: vi.fn() }));

// jsdom may not implement the native dialog methods; these stand-ins toggle the open attribute.
beforeAll(() => {
  if (typeof HTMLDialogElement.prototype.showModal !== "function") {
    HTMLDialogElement.prototype.showModal = function showModal(this: HTMLDialogElement) {
      this.setAttribute("open", "");
    };
  }
});

const REUSED_MESSAGE = "This account may already have been added. Check your accounts before trying again.";

function renderDialog() {
  const onCreated = vi.fn();
  const onRefresh = vi.fn();
  const onClose = vi.fn();
  render(<AddAccountDialog open onClose={onClose} onCreated={onCreated} onRefresh={onRefresh} />);
  return { onCreated, onRefresh, onClose };
}

async function fillForm(user: ReturnType<typeof userEvent.setup>) {
  const dialog = screen.getByRole("dialog");
  await user.type(within(dialog).getByLabelText("Account name"), "Goa Trip Cash");
  await user.selectOptions(within(dialog).getByLabelText("Account type"), "CASH");
  return within(dialog).getByRole("button", { name: "Add account" });
}

describe("AddAccountDialog retries", () => {
  beforeEach(() => {
    vi.mocked(createAccount).mockReset();
  });

  it("sends the same Idempotency-Key when the retry follows a network failure", async () => {
    vi.mocked(createAccount)
      .mockRejectedValueOnce(new TypeError("Failed to fetch"))
      .mockResolvedValueOnce({} as never);
    const user = userEvent.setup();
    const { onCreated } = renderDialog();

    const submit = await fillForm(user);
    await user.click(submit);
    await waitFor(() => expect(createAccount).toHaveBeenCalledTimes(1));
    await waitFor(() => expect(submit.hasAttribute("disabled")).toBe(false));
    await user.click(submit);

    await waitFor(() => expect(onCreated).toHaveBeenCalledTimes(1));
    const calls = vi.mocked(createAccount).mock.calls;
    expect(typeof calls[0]?.[1]).toBe("string");
    expect(calls[0]?.[1]).not.toBe("");
    expect(calls[1]?.[1]).toBe(calls[0]?.[1]);
  });

  it("refreshes the list and keeps the form open when the server reports a reused key", async () => {
    vi.mocked(createAccount).mockRejectedValueOnce(
      new ApiError(409, "IDEMPOTENCY_KEY_REUSED", "This Idempotency-Key was already used for a different request."),
    );
    const user = userEvent.setup();
    const { onCreated, onRefresh, onClose } = renderDialog();

    await user.click(await fillForm(user));

    await waitFor(() => expect(onRefresh).toHaveBeenCalledTimes(1));
    expect(screen.getByText(REUSED_MESSAGE)).toBeTruthy();
    expect(screen.getByRole("dialog")).toBeTruthy();
    expect(onCreated).not.toHaveBeenCalled();
    expect(onClose).not.toHaveBeenCalled();
  });
});
