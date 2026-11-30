import { render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { beforeEach, describe, expect, it, vi } from "vitest";
import { ApiError } from "../../api/client";
import { linkMerchantAlias, listMerchants, type MerchantReviewItem } from "../../api/merchants";
import { clearLoaderCache } from "../../hooks/loaderCache";
import { MerchantNameDialog } from "./MerchantNameDialog";
import { installDialogStub } from "./testDialog";

vi.mock("../../api/merchants", () => ({ listMerchants: vi.fn(), linkMerchantAlias: vi.fn() }));

const listMerchantsMock = vi.mocked(listMerchants);
const linkMock = vi.mocked(linkMerchantAlias);

const item: MerchantReviewItem = {
  descriptor_key: "BUNDL TECHNOLOGIES",
  sample_description: "BUNDL TECHNOLOGIES PVT",
  transaction_count: 3,
  total_minor: 45700,
  last_seen: "2026-11-02",
  suggestion: null,
};

const merchantNames = [
  { id: "m1", name: "Swiggy", alias_count: 2, transaction_count: 14 },
  { id: "m2", name: "Zomato", alias_count: 0, transaction_count: 4 },
];

function renderDialog(onLinked = vi.fn(), onClose = vi.fn()) {
  render(<MerchantNameDialog open item={item} onClose={onClose} onLinked={onLinked} />);
  return { onLinked, onClose };
}

beforeEach(() => {
  clearLoaderCache();
  installDialogStub();
  listMerchantsMock.mockReset();
  linkMock.mockReset();
  listMerchantsMock.mockResolvedValue(merchantNames);
});

describe("MerchantNameDialog", () => {
  it("is labelled Name Merchant and shows the statement name it will link", async () => {
    renderDialog();

    expect(screen.getByRole("dialog", { name: "Name Merchant" })).toBeTruthy();
    expect(screen.getByText(/BUNDL TECHNOLOGIES PVT/)).toBeTruthy();
    await waitFor(() => expect(document.querySelectorAll("datalist option")).toHaveLength(2));
  });

  it("offers existing merchant names as autocomplete options", async () => {
    renderDialog();

    const input = screen.getByRole("combobox", { name: "Merchant name" });
    const datalistId = input.getAttribute("list");
    expect(datalistId).toBeTruthy();
    await waitFor(() => {
      const options = Array.from(document.querySelectorAll(`datalist[id="${datalistId}"] option`), (option) =>
        option.getAttribute("value"),
      );
      expect(options).toEqual(["Swiggy", "Zomato"]);
    });
  });

  it("saves the typed merchant name and reports the link", async () => {
    linkMock.mockResolvedValue({ merchant_id: "m1", merchant_name: "Swiggy", updated_transactions: 3 });
    const user = userEvent.setup();
    const { onLinked } = renderDialog();

    await user.type(screen.getByRole("combobox", { name: "Merchant name" }), "  Swiggy ");
    await user.click(screen.getByRole("button", { name: "Save" }));

    expect(linkMock).toHaveBeenCalledWith({ descriptor_key: "BUNDL TECHNOLOGIES", merchant_name: "Swiggy" });
    await waitFor(() =>
      expect(onLinked).toHaveBeenCalledWith(item, { merchant_id: "m1", merchant_name: "Swiggy", updated_transactions: 3 }),
    );
  });

  it("asks for a name and sends nothing when the field is blank", async () => {
    const user = userEvent.setup();
    const { onLinked } = renderDialog();

    await user.click(screen.getByRole("button", { name: "Save" }));

    expect(linkMock).not.toHaveBeenCalled();
    expect(onLinked).not.toHaveBeenCalled();
    expect(screen.getByRole("alert").textContent).toBe("Enter a merchant name.");
  });

  it("shows the conflict message inline when the statement name belongs to another merchant", async () => {
    linkMock.mockRejectedValue(new ApiError(409, "ALIAS_EXISTS", "Server detail"));
    const user = userEvent.setup();
    const { onLinked } = renderDialog();

    await user.type(screen.getByRole("combobox", { name: "Merchant name" }), "Zomato");
    await user.click(screen.getByRole("button", { name: "Save" }));

    const alert = await screen.findByRole("alert");
    expect(alert.textContent).toBe("This statement name is already linked to another merchant.");
    const input = screen.getByRole("combobox", { name: "Merchant name" });
    expect(input.getAttribute("aria-invalid")).toBe("true");
    expect(input.getAttribute("aria-describedby")).toContain(alert.id);
    expect(onLinked).not.toHaveBeenCalled();
    expect(screen.getByRole("button", { name: "Save" }).getAttribute("aria-disabled")).toBeNull();
  });

  it("sends one request while a save is pending, even when Save is clicked again", async () => {
    linkMock.mockReturnValue(new Promise(() => {}));
    const user = userEvent.setup();
    renderDialog();

    await user.type(screen.getByRole("combobox", { name: "Merchant name" }), "Swiggy");
    await user.click(screen.getByRole("button", { name: "Save" }));
    await user.click(screen.getByRole("button", { name: "Saving…" }));

    expect(linkMock).toHaveBeenCalledTimes(1);
    expect(screen.getByRole("button", { name: "Saving…" }).getAttribute("aria-disabled")).toBe("true");
  });

  it("sends no second request after a successful save, while the dialog stays mounted", async () => {
    linkMock.mockResolvedValue({ merchant_id: "m1", merchant_name: "Swiggy", updated_transactions: 3 });
    const user = userEvent.setup();
    const { onLinked } = renderDialog();

    await user.type(screen.getByRole("combobox", { name: "Merchant name" }), "Swiggy");
    await user.click(screen.getByRole("button", { name: "Save" }));
    await waitFor(() => expect(onLinked).toHaveBeenCalledTimes(1));
    await user.click(screen.getByRole("button", { name: "Saving…" }));

    expect(linkMock).toHaveBeenCalledTimes(1);
  });

  it("keeps the form usable when the merchant list cannot be loaded", async () => {
    listMerchantsMock.mockRejectedValue(new ApiError(500, "HTTP_ERROR", "Server detail"));
    renderDialog();

    expect(await screen.findByText("Existing merchants could not be loaded. You can still type a name.")).toBeTruthy();
    expect(screen.getByRole("combobox", { name: "Merchant name" })).toBeTruthy();
  });

  it("closes through Cancel without saving", async () => {
    const user = userEvent.setup();
    const { onClose } = renderDialog();

    await user.click(screen.getByRole("button", { name: "Cancel" }));

    expect(onClose).toHaveBeenCalledTimes(1);
    expect(linkMock).not.toHaveBeenCalled();
  });

  it("lets the user save again after a failed save, because the guard resets on failure", async () => {
    linkMock
      .mockRejectedValueOnce(new ApiError(500, "HTTP_ERROR", "Server detail"))
      .mockResolvedValueOnce({ merchant_id: "m1", merchant_name: "Swiggy", updated_transactions: 3 });
    const user = userEvent.setup();
    const { onLinked } = renderDialog();

    await user.type(screen.getByRole("combobox", { name: "Merchant name" }), "Swiggy");
    await user.click(screen.getByRole("button", { name: "Save" }));
    expect(await screen.findByText("Server detail")).toBeTruthy();
    await user.click(screen.getByRole("button", { name: "Save" }));

    await waitFor(() => expect(onLinked).toHaveBeenCalledTimes(1));
    expect(linkMock).toHaveBeenCalledTimes(2);
  });

  it("ignores Cancel while a save is pending", async () => {
    linkMock.mockReturnValue(new Promise(() => {}));
    const user = userEvent.setup();
    const { onClose } = renderDialog();

    await user.type(screen.getByRole("combobox", { name: "Merchant name" }), "Swiggy");
    await user.click(screen.getByRole("button", { name: "Save" }));
    const cancel = screen.getByRole("button", { name: "Cancel" });
    expect(cancel.getAttribute("aria-disabled")).toBe("true");
    await user.click(cancel);

    expect(onClose).not.toHaveBeenCalled();
  });

  it("limits the merchant name to 80 characters", () => {
    renderDialog();

    expect(screen.getByRole("combobox", { name: "Merchant name" }).getAttribute("maxlength")).toBe("80");
  });
});
