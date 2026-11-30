import { render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { beforeEach, describe, expect, it, vi } from "vitest";
import { ApiError } from "../../api/client";
import {
  linkMerchantAlias,
  listMerchantReview,
  listMerchants,
  type MerchantReviewItem,
} from "../../api/merchants";
import { clearLoaderCache } from "../../hooks/loaderCache";
import { MerchantReviewSection } from "./MerchantReviewSection";
import { installDialogStub } from "./testDialog";

vi.mock("../../api/merchants", () => ({
  listMerchantReview: vi.fn(),
  listMerchants: vi.fn(),
  linkMerchantAlias: vi.fn(),
}));

const reviewMock = vi.mocked(listMerchantReview);
const merchantsMock = vi.mocked(listMerchants);
const linkMock = vi.mocked(linkMerchantAlias);

const withSuggestion: MerchantReviewItem = {
  descriptor_key: "BUNDL TECHNOLOGIES",
  sample_description: "BUNDL TECHNOLOGIES PVT",
  transaction_count: 3,
  total_minor: 45700,
  last_seen: "2026-11-02",
  suggestion: { merchant_id: "m1", merchant_name: "Swiggy", confidence_pct: 82 },
};

const withoutSuggestion: MerchantReviewItem = {
  descriptor_key: "ACME STORES",
  sample_description: "ACME STORES",
  transaction_count: 1,
  total_minor: 1200,
  last_seen: "2026-10-20",
  suggestion: null,
};

function renderSection(onLinked: () => void = vi.fn()) {
  return render(<MerchantReviewSection onLinked={onLinked} />);
}

const withSecondSuggestion: MerchantReviewItem = {
  descriptor_key: "ACME STORES",
  sample_description: "ACME STORES",
  transaction_count: 1,
  total_minor: 1200,
  last_seen: "2026-10-20",
  suggestion: { merchant_id: "m2", merchant_name: "Acme", confidence_pct: 70 },
};

function dialogIsOpen(): boolean {
  return document.querySelector("dialog")?.hasAttribute("open") === true;
}

function rowList(): HTMLElement {
  return screen.getByRole("list", { name: "Merchants to review" });
}

beforeEach(() => {
  clearLoaderCache();
  installDialogStub();
  reviewMock.mockReset();
  merchantsMock.mockReset();
  linkMock.mockReset();
  merchantsMock.mockResolvedValue([{ id: "m1", name: "Swiggy", alias_count: 2, transaction_count: 14 }]);
});

describe("MerchantReviewSection loading and states", () => {
  it("shows the heading, the help line and a loading message before the rows arrive", () => {
    reviewMock.mockReturnValue(new Promise(() => {}));
    renderSection();

    expect(screen.getByRole("heading", { name: "Merchants to Review" })).toBeTruthy();
    expect(screen.getByText(/Statement names often differ from brand names/)).toBeTruthy();
    expect(screen.getByText("Loading merchants…")).toBeTruthy();
  });

  it("lists each unrecognised statement name with its count, total and last date", async () => {
    reviewMock.mockResolvedValue([withSuggestion, withoutSuggestion]);
    renderSection();

    expect(await screen.findByText("BUNDL TECHNOLOGIES PVT")).toBeTruthy();
    expect(screen.getByText("3 transactions · ₹457.00 · last 2 Nov 2026")).toBeTruthy();
    expect(screen.getByText("1 transaction · ₹12.00 · last 20 Oct 2026")).toBeTruthy();
  });

  it("requests the review list with the limit of 50 only", async () => {
    reviewMock.mockResolvedValue([]);
    renderSection();

    await screen.findByText("Every merchant is recognised.");
    expect(reviewMock).toHaveBeenCalledWith(50);
  });

  it("shows the empty message when every merchant is recognised", async () => {
    reviewMock.mockResolvedValue([]);
    renderSection();

    expect(await screen.findByText("Every merchant is recognised.")).toBeTruthy();
  });

  it("shows an error message, and Try Again loads the list once more", async () => {
    const user = userEvent.setup();
    reviewMock
      .mockRejectedValueOnce(new ApiError(500, "HTTP_ERROR", "Server detail"))
      .mockResolvedValueOnce([withoutSuggestion]);
    renderSection();

    expect(await screen.findByText("Could not load merchants to review. Check your connection and try again.")).toBeTruthy();
    await user.click(screen.getByRole("button", { name: "Try Again" }));

    expect(await screen.findByText("ACME STORES")).toBeTruthy();
    expect(reviewMock).toHaveBeenCalledTimes(2);
  });
});

describe("MerchantReviewSection suggestion", () => {
  it("shows the likely merchant as text and a one-tap button only for rows with a suggestion", async () => {
    reviewMock.mockResolvedValue([withSuggestion, withoutSuggestion]);
    renderSection();

    expect(await screen.findByText("Likely Swiggy")).toBeTruthy();
    expect(screen.getByRole("button", { name: "Use Swiggy for BUNDL TECHNOLOGIES" })).toBeTruthy();
    expect(screen.getByRole("button", { name: "Name merchant for ACME STORES" })).toBeTruthy();
    expect(screen.queryByRole("button", { name: /^Use .* for ACME/ })).toBeNull();
  });

  it("posts the suggested name when the one-tap button is pressed, then announces and refreshes", async () => {
    const user = userEvent.setup();
    reviewMock.mockResolvedValueOnce([withSuggestion, withoutSuggestion]).mockResolvedValueOnce([withoutSuggestion]);
    linkMock.mockResolvedValue({ merchant_id: "m1", merchant_name: "Swiggy", updated_transactions: 3 });
    renderSection();

    await user.click(await screen.findByRole("button", { name: "Use Swiggy for BUNDL TECHNOLOGIES" }));

    expect(linkMock).toHaveBeenCalledWith({ descriptor_key: "BUNDL TECHNOLOGIES", merchant_name: "Swiggy" });
    expect(await screen.findByText("Linked to Swiggy. 3 transactions updated.")).toBeTruthy();
    await waitFor(() => expect(screen.queryByText("BUNDL TECHNOLOGIES PVT")).toBeNull());
    expect(reviewMock).toHaveBeenCalledTimes(2);
  });

  it("sends one link while a one-tap link is pending, even when the button is pressed again", async () => {
    const user = userEvent.setup();
    reviewMock.mockResolvedValue([withSuggestion]);
    linkMock.mockReturnValue(new Promise(() => {}));
    renderSection();

    const useButton = await screen.findByRole("button", { name: "Use Swiggy for BUNDL TECHNOLOGIES" });
    await user.click(useButton);
    await user.click(useButton);

    expect(linkMock).toHaveBeenCalledTimes(1);
  });

  it("shows the conflict message in the section when the one-tap name is already linked elsewhere", async () => {
    const user = userEvent.setup();
    reviewMock.mockResolvedValue([withSuggestion]);
    linkMock.mockRejectedValue(new ApiError(409, "ALIAS_EXISTS", "Server detail"));
    renderSection();

    await user.click(await screen.findByRole("button", { name: "Use Swiggy for BUNDL TECHNOLOGIES" }));

    expect(await screen.findByText("This statement name is already linked to another merchant.")).toBeTruthy();
    expect(screen.getByText("BUNDL TECHNOLOGIES PVT")).toBeTruthy();
  });
});

describe("MerchantReviewSection accessible names", () => {
  it("gives every row button a name that includes its descriptor key, and no two names match", async () => {
    reviewMock.mockResolvedValue([withSuggestion, withoutSuggestion]);
    renderSection();
    await screen.findByText("ACME STORES");

    const names = within(rowList())
      .getAllByRole("button")
      .map((button) => button.getAttribute("aria-label") ?? button.textContent ?? "");

    expect(names).toEqual([
      "Use Swiggy for BUNDL TECHNOLOGIES",
      "Name merchant for BUNDL TECHNOLOGIES",
      "Name merchant for ACME STORES",
    ]);
    expect(new Set(names).size).toBe(names.length);
  });

  it("keeps button names distinct when two rows show the same sample text", async () => {
    const sameSample: MerchantReviewItem = {
      descriptor_key: "BUNDL TECHNOLOGIES BLR",
      sample_description: "BUNDL TECHNOLOGIES PVT",
      transaction_count: 2,
      total_minor: 9900,
      last_seen: "2026-11-05",
      suggestion: null,
    };
    reviewMock.mockResolvedValue([withSuggestion, sameSample]);
    renderSection();
    await screen.findByText("2 transactions · ₹99.00 · last 5 Nov 2026");

    const names = within(rowList())
      .getAllByRole("button")
      .map((button) => button.getAttribute("aria-label") ?? button.textContent ?? "");

    expect(names).toEqual([
      "Use Swiggy for BUNDL TECHNOLOGIES",
      "Name merchant for BUNDL TECHNOLOGIES",
      "Name merchant for BUNDL TECHNOLOGIES BLR",
    ]);
    expect(new Set(names).size).toBe(names.length);
    expect(screen.getAllByText("BUNDL TECHNOLOGIES PVT")).toHaveLength(2);
  });
});

describe("MerchantReviewSection focus, retry and pending state", () => {
  it("moves focus to the status line after a one-tap link", async () => {
    const user = userEvent.setup();
    reviewMock.mockResolvedValueOnce([withSuggestion]).mockResolvedValueOnce([]);
    linkMock.mockResolvedValue({ merchant_id: "m1", merchant_name: "Swiggy", updated_transactions: 3 });
    renderSection();

    await user.click(await screen.findByRole("button", { name: "Use Swiggy for BUNDL TECHNOLOGIES" }));
    await screen.findByText("Linked to Swiggy. 3 transactions updated.");

    expect(document.activeElement).toBe(screen.getByRole("status"));
  });

  it("moves focus to the status line after a dialog save", async () => {
    const user = userEvent.setup();
    reviewMock.mockResolvedValueOnce([withoutSuggestion]).mockResolvedValueOnce([]);
    linkMock.mockResolvedValue({ merchant_id: "m9", merchant_name: "Acme", updated_transactions: 1 });
    renderSection();

    await user.click(await screen.findByRole("button", { name: "Name merchant for ACME STORES" }));
    await user.type(screen.getByRole("combobox", { name: "Merchant name" }), "Acme");
    await user.click(screen.getByRole("button", { name: "Save" }));
    await screen.findByText("Linked to Acme. 1 transaction updated.");

    expect(document.activeElement).toBe(screen.getByRole("status"));
  });

  it("tells the page to refresh its transactions after a one-tap link", async () => {
    const user = userEvent.setup();
    const onLinked = vi.fn();
    reviewMock.mockResolvedValueOnce([withSuggestion]).mockResolvedValueOnce([]);
    linkMock.mockResolvedValue({ merchant_id: "m1", merchant_name: "Swiggy", updated_transactions: 3 });
    renderSection(onLinked);

    await user.click(await screen.findByRole("button", { name: "Use Swiggy for BUNDL TECHNOLOGIES" }));
    await screen.findByText("Linked to Swiggy. 3 transactions updated.");

    expect(onLinked).toHaveBeenCalledTimes(1);
  });

  it("tells the page to refresh its transactions after a dialog save", async () => {
    const user = userEvent.setup();
    const onLinked = vi.fn();
    reviewMock.mockResolvedValueOnce([withoutSuggestion]).mockResolvedValueOnce([]);
    linkMock.mockResolvedValue({ merchant_id: "m9", merchant_name: "Acme", updated_transactions: 1 });
    renderSection(onLinked);

    await user.click(await screen.findByRole("button", { name: "Name merchant for ACME STORES" }));
    await user.type(screen.getByRole("combobox", { name: "Merchant name" }), "Acme");
    await user.click(screen.getByRole("button", { name: "Save" }));
    await screen.findByText("Linked to Acme. 1 transaction updated.");

    expect(onLinked).toHaveBeenCalledTimes(1);
  });

  it("lets the user retry a one-tap link after it fails", async () => {
    const user = userEvent.setup();
    reviewMock.mockResolvedValue([withSuggestion]);
    linkMock
      .mockRejectedValueOnce(new ApiError(500, "HTTP_ERROR", "Server detail"))
      .mockResolvedValueOnce({ merchant_id: "m1", merchant_name: "Swiggy", updated_transactions: 3 });
    renderSection();

    await user.click(await screen.findByRole("button", { name: "Use Swiggy for BUNDL TECHNOLOGIES" }));
    expect(await screen.findByText("Server detail")).toBeTruthy();
    await user.click(screen.getByRole("button", { name: "Use Swiggy for BUNDL TECHNOLOGIES" }));

    expect(linkMock).toHaveBeenCalledTimes(2);
    expect(await screen.findByText("Linked to Swiggy. 3 transactions updated.")).toBeTruthy();
  });

  it("disables the other rows' Use buttons and sends nothing while one link is pending", async () => {
    const user = userEvent.setup();
    reviewMock.mockResolvedValue([withSuggestion, withSecondSuggestion]);
    linkMock.mockReturnValue(new Promise(() => {}));
    renderSection();

    await user.click(await screen.findByRole("button", { name: "Use Swiggy for BUNDL TECHNOLOGIES" }));
    const pending = await screen.findByRole("button", { name: "Linking Swiggy for BUNDL TECHNOLOGIES" });
    expect(pending.textContent).toBe("Linking Swiggy…");
    const other = screen.getByRole("button", { name: "Use Acme for ACME STORES" });
    expect(other.getAttribute("aria-disabled")).toBe("true");
    await user.click(other);

    expect(linkMock).toHaveBeenCalledTimes(1);
  });

  it("blocks Name Merchant on every row while a one-tap link is pending", async () => {
    const user = userEvent.setup();
    reviewMock.mockResolvedValue([withSuggestion, withoutSuggestion]);
    linkMock.mockReturnValue(new Promise(() => {}));
    renderSection();

    await user.click(await screen.findByRole("button", { name: "Use Swiggy for BUNDL TECHNOLOGIES" }));
    const name = screen.getByRole("button", { name: "Name merchant for ACME STORES" });
    expect(name.getAttribute("aria-disabled")).toBe("true");
    await user.click(name);

    expect(dialogIsOpen()).toBe(false);
    expect(linkMock).toHaveBeenCalledTimes(1);
  });

  it("removes the linked row before the list reload resolves", async () => {
    const user = userEvent.setup();
    reviewMock.mockResolvedValueOnce([withSuggestion]).mockReturnValueOnce(new Promise(() => {}));
    linkMock.mockResolvedValue({ merchant_id: "m1", merchant_name: "Swiggy", updated_transactions: 3 });
    renderSection();

    await user.click(await screen.findByRole("button", { name: "Use Swiggy for BUNDL TECHNOLOGIES" }));

    expect(await screen.findByText("Every merchant is recognised.")).toBeTruthy();
    expect(screen.queryByText("BUNDL TECHNOLOGIES PVT")).toBeNull();
    expect(reviewMock).toHaveBeenCalledTimes(2);
  });
});

describe("MerchantReviewSection naming dialog", () => {
  it("opens the dialog, saves the name, announces the result and refreshes the list", async () => {
    const user = userEvent.setup();
    reviewMock.mockResolvedValueOnce([withoutSuggestion]).mockResolvedValueOnce([]);
    linkMock.mockResolvedValue({ merchant_id: "m9", merchant_name: "Acme", updated_transactions: 1 });
    renderSection();

    await user.click(await screen.findByRole("button", { name: "Name merchant for ACME STORES" }));
    expect(screen.getByRole("dialog", { name: "Name Merchant" })).toBeTruthy();
    await user.type(screen.getByRole("combobox", { name: "Merchant name" }), "Acme");
    await user.click(screen.getByRole("button", { name: "Save" }));

    expect(linkMock).toHaveBeenCalledWith({ descriptor_key: "ACME STORES", merchant_name: "Acme" });
    expect(await screen.findByText("Linked to Acme. 1 transaction updated.")).toBeTruthy();
    expect(await screen.findByText("Every merchant is recognised.")).toBeTruthy();
    expect(reviewMock).toHaveBeenCalledTimes(2);
    await waitFor(() => expect(document.querySelector("dialog")?.hasAttribute("open")).toBe(false));
  });

  it("returns focus to the Name merchant button when the dialog is cancelled", async () => {
    const user = userEvent.setup();
    reviewMock.mockResolvedValue([withoutSuggestion]);
    renderSection();

    const opener = await screen.findByRole("button", { name: "Name merchant for ACME STORES" });
    await user.click(opener);
    await user.click(screen.getByRole("button", { name: "Cancel" }));

    expect(document.activeElement).toBe(opener);
  });

  it("shows the conflict message inside the dialog when the name belongs to another merchant", async () => {
    const user = userEvent.setup();
    reviewMock.mockResolvedValue([withoutSuggestion]);
    linkMock.mockRejectedValue(new ApiError(409, "ALIAS_EXISTS", "Server detail"));
    renderSection();

    await user.click(await screen.findByRole("button", { name: "Name merchant for ACME STORES" }));
    await user.type(screen.getByRole("combobox", { name: "Merchant name" }), "Swiggy");
    await user.click(screen.getByRole("button", { name: "Save" }));

    expect(await screen.findByText("This statement name is already linked to another merchant.")).toBeTruthy();
    expect(screen.getByRole("dialog", { name: "Name Merchant" })).toBeTruthy();
  });
});
