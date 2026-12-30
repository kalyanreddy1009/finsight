import { screen, waitFor, within } from "@testing-library/react";
import { beforeAll, beforeEach, describe, expect, it, vi } from "vitest";
import { listAccounts } from "../../api/accounts";
import { ApiError } from "../../api/client";
import {
  addCashflow,
  createHolding,
  deleteCashflow,
  deleteHolding,
  getPortfolio,
  listCashflows,
  matchBalance,
  updateHolding,
  type Cashflow,
} from "../../api/wealth";
import { clearLoaderCache } from "../../hooks/loaderCache";
import { chooseMenuAction } from "../plan/testMoney";
import { demat, fund, portfolio } from "./testData";
import { pageTitle, renderPage, row, stubDialog } from "./testPage";

vi.mock("../../api/accounts", () => ({ listAccounts: vi.fn() }));
vi.mock("../../api/cas", () => ({ previewCas: vi.fn(), importCas: vi.fn() }));
vi.mock("../../api/wealth", () => ({
  getPortfolio: vi.fn(),
  createHolding: vi.fn(),
  updateHolding: vi.fn(),
  deleteHolding: vi.fn(),
  listCashflows: vi.fn(),
  addCashflow: vi.fn(),
  deleteCashflow: vi.fn(),
  matchBalance: vi.fn(),
}));

const lost = () => new ApiError(0, "NETWORK_ERROR", "offline");
const bought: Cashflow = { id: "f1", holding_id: "h1", flow_date: "2026-01-05", kind: "BUY", amount_minor: 100_000, units_micro: 10_000_000, source: "MANUAL", created_at: "2026-01-05T00:00:00Z" };
const emptied = { account_id: "a2", name: "Old demat", holdings_value_minor: 0, ledger_balance_minor: 50_000 };
const nothingHeld = () => portfolio({ holdings: [], accounts: [], allocation: [], total_value_minor: 0 });

beforeAll(stubDialog);
beforeEach(() => {
  vi.resetAllMocks();
  clearLoaderCache();
  vi.mocked(getPortfolio).mockResolvedValue(portfolio());
  vi.mocked(listAccounts).mockResolvedValue([demat()]);
});

async function openEntries(user: ReturnType<typeof renderPage>) {
  await chooseMenuAction(user, await row(), "Nifty Index Fund", "Purchases and payouts");
  return screen.getByRole("dialog", { name: "Purchases and payouts" });
}

async function fillEntry(user: ReturnType<typeof renderPage>, dialog: HTMLElement) {
  await user.type(within(dialog).getByLabelText("Amount (₹)"), "1000");
  await user.type(within(dialog).getByLabelText("Units"), "10");
  await user.click(within(dialog).getByRole("button", { name: "Add entry" }));
}

describe("emptied accounts", () => {
  it("shows an account with no holdings on its own", async () => {
    vi.mocked(getPortfolio).mockResolvedValue({ ...nothingHeld(), accounts: [emptied] });
    renderPage();
    const group = await screen.findByRole("region", { name: "Old demat" });
    expect(within(group).getByText("Your net worth uses ₹500.00 for this account. Your holdings add up to ₹0.00.")).toBeTruthy();
    expect(within(group).getByRole("button", { name: "Use the holdings value" })).toBeTruthy();
    expect(screen.queryByText("No holdings yet")).toBeNull();
  });

  it("shows it beside other accounts, and focuses the title after the match", async () => {
    const both = portfolio({ accounts: [...portfolio().accounts, emptied] });
    vi.mocked(getPortfolio).mockResolvedValueOnce(both).mockResolvedValue(portfolio());
    vi.mocked(matchBalance).mockResolvedValue(undefined as never);
    const user = renderPage();
    expect(await screen.findByRole("region", { name: "Zerodha" })).toBeTruthy();
    await user.click(within(screen.getByRole("region", { name: "Old demat" })).getByRole("button", { name: "Use the holdings value" }));
    await user.click(screen.getByRole("button", { name: "Use ₹0.00" }));
    expect(matchBalance).toHaveBeenCalledWith("a2", 0, expect.any(String));
    await waitFor(() => expect(screen.queryByRole("region", { name: "Old demat" })).toBeNull());
    expect(document.activeElement).toBe(pageTitle());
  });
});

describe("figures and words", () => {
  it("says how much of the value the gain covers", async () => {
    vi.mocked(getPortfolio).mockResolvedValue(portfolio({ gain_covered_value_minor: 20_000 }));
    renderPage();
    expect(await screen.findByText("The gain covers ₹200.00 of ₹1,200.00, where a cost is added.")).toBeTruthy();
  });

  it("shows no gain figure or coverage when the gain is unknown", async () => {
    vi.mocked(getPortfolio).mockResolvedValue(portfolio({ gain_minor: null, gain_bps: null, gain_covered_value_minor: 0 }));
    renderPage();
    await row();
    expect(screen.queryByText(/The gain covers/)).toBeNull();
    expect(screen.getByText("Cost not added")).toBeTruthy();
  });

  it("says when the return is from sold holdings only", async () => {
    vi.mocked(getPortfolio).mockResolvedValue(portfolio({ xirr_covered_value_minor: 0 }));
    renderPage();
    expect(await screen.findByText("The yearly return is from sold holdings only.")).toBeTruthy();
    expect(screen.queryByText(/yearly return covers/)).toBeNull();
  });

  it("words an incomplete unit history so a late entry is covered too", async () => {
    const holding = fund({ xirr_bps: null, xirr_reason: "HISTORY_INCOMPLETE" });
    vi.mocked(getPortfolio).mockResolvedValue(portfolio({ holdings: [holding] }));
    renderPage();
    expect(within(await row()).getByText("Your entries do not match this holding's units or value date.")).toBeTruthy();
  });

  it("keeps the notice live region mounted", async () => {
    const differing = { ...portfolio().accounts[0]!, ledger_balance_minor: 100_000 };
    vi.mocked(getPortfolio).mockResolvedValue(portfolio({ accounts: [differing] }));
    vi.mocked(matchBalance).mockRejectedValue(new ApiError(409, "HOLDINGS_CHANGED", "changed"));
    const user = renderPage();
    await row();
    const regions = screen.getAllByRole("status");
    await user.click(screen.getByRole("button", { name: "Use the holdings value" }));
    await user.click(screen.getByRole("button", { name: "Use ₹1,200.00" }));
    const notice = await screen.findByText(/holdings changed/i);
    expect(regions).toContain(notice);
    expect(document.activeElement).toBe(pageTitle());
  });
});

describe("writes whose outcome is unknown", () => {
  it("reloads after a delete that may have happened", async () => {
    vi.mocked(deleteHolding).mockRejectedValue(new ApiError(502, "HTTP_ERROR", "Something went wrong. Try again."));
    const user = renderPage();
    await chooseMenuAction(user, await row(), "Nifty Index Fund", "Delete");
    await user.click(screen.getByRole("button", { name: "Confirm delete" }));
    expect((await screen.findByRole("alert")).textContent).toMatch(/may have been saved\. Check the list/);
    expect(getPortfolio).toHaveBeenCalledTimes(2);
  });

  it("reloads and keeps the message when a deleted holding was already gone", async () => {
    vi.mocked(getPortfolio).mockResolvedValueOnce(portfolio()).mockResolvedValue(nothingHeld());
    vi.mocked(deleteHolding).mockRejectedValue(new ApiError(404, "NOT_FOUND", "Holding not found."));
    const user = renderPage();
    await chooseMenuAction(user, await row(), "Nifty Index Fund", "Delete");
    await user.click(screen.getByRole("button", { name: "Confirm delete" }));
    expect(await screen.findByText("No holdings yet")).toBeTruthy();
    expect(screen.getByRole("alert").textContent).toBe("Holding not found.");
    expect(document.activeElement).toBe(pageTitle());
  });

  it.each([
    ["adding", "add"],
    ["deleting", "delete"],
  ])("reloads the entries and the portfolio after %s an entry fails without an answer", async (_label, action) => {
    vi.mocked(listCashflows).mockResolvedValue({ flows: [bought], holdingVersion: 1 });
    vi.mocked(addCashflow).mockRejectedValue(lost());
    vi.mocked(deleteCashflow).mockRejectedValue(lost());
    const user = renderPage();
    const dialog = await openEntries(user);
    await within(dialog).findByRole("button", { name: "Delete Bought on 5 Jan 2026" });
    if (action === "add") {
      await fillEntry(user, dialog);
    } else {
      await user.click(within(dialog).getByRole("button", { name: "Delete Bought on 5 Jan 2026" }));
      await user.click(within(dialog).getByRole("button", { name: "Confirm delete" }));
    }
    expect((await within(dialog).findByRole("alert")).textContent).toMatch(/may have been saved/);
    await waitFor(() => expect(listCashflows).toHaveBeenCalledTimes(2));
    expect(getPortfolio).toHaveBeenCalledTimes(2);
  });

  it.each(["VERSION_CONFLICT", "NOT_FOUND"])("reloads the portfolio after %s on an entry delete", async (code) => {
    vi.mocked(listCashflows).mockResolvedValue({ flows: [bought], holdingVersion: 1 });
    vi.mocked(deleteCashflow).mockRejectedValue(new ApiError(code === "NOT_FOUND" ? 404 : 409, code, "refused"));
    const user = renderPage();
    const dialog = await openEntries(user);
    await user.click(await within(dialog).findByRole("button", { name: "Delete Bought on 5 Jan 2026" }));
    await user.click(within(dialog).getByRole("button", { name: "Confirm delete" }));
    await waitFor(() => expect(getPortfolio).toHaveBeenCalledTimes(2));
    expect(listCashflows).toHaveBeenCalledTimes(2);
  });

  it("takes a new key once a field changes after a reused one", async () => {
    vi.mocked(listCashflows).mockResolvedValueOnce({ flows: [], holdingVersion: 1 }).mockRejectedValue(lost());
    vi.mocked(addCashflow).mockRejectedValue(new ApiError(409, "IDEMPOTENCY_KEY_REUSED", "reused"));
    const user = renderPage();
    const dialog = await openEntries(user);
    await within(dialog).findByText(/No entries yet/);
    await fillEntry(user, dialog);
    await user.click(within(dialog).getByRole("button", { name: "Add entry" }));
    await user.type(within(dialog).getByLabelText("Amount (₹)"), "1");
    await user.click(within(dialog).getByRole("button", { name: "Add entry" }));
    const keys = vi.mocked(addCashflow).mock.calls.map((call) => call[2]);
    expect(keys[1]).toBe(keys[0]);
    expect(keys[2]).not.toBe(keys[0]);
  });

  it("takes a new key after a reused one once the list has reloaded", async () => {
    vi.mocked(listCashflows).mockImplementation(async () => ({ flows: [], holdingVersion: 1 }));
    vi.mocked(addCashflow).mockRejectedValue(new ApiError(409, "IDEMPOTENCY_KEY_REUSED", "reused"));
    const user = renderPage();
    const dialog = await openEntries(user);
    await within(dialog).findByText(/No entries yet/);
    await fillEntry(user, dialog);
    await waitFor(() => expect(listCashflows).toHaveBeenCalledTimes(2));
    await user.click(within(dialog).getByRole("button", { name: "Add entry" }));
    const keys = vi.mocked(addCashflow).mock.calls.map((call) => call[2]);
    expect(keys[1]).not.toBe(keys[0]);
  });
});

describe("dialogs", () => {
  it("focuses the title after the first holding is added", async () => {
    vi.mocked(getPortfolio).mockResolvedValueOnce(nothingHeld()).mockResolvedValue(portfolio());
    vi.mocked(createHolding).mockResolvedValue(fund());
    const user = renderPage();
    await user.click(await screen.findByRole("button", { name: "Add your first holding" }));
    const dialog = screen.getByRole("dialog", { name: "Add holding" });
    await user.type(within(dialog).getByLabelText("Name"), "Fund");
    await user.type(within(dialog).getByLabelText("Units"), "1");
    await user.type(within(dialog).getByLabelText("Price per unit (₹)"), "10");
    await user.click(within(dialog).getByRole("button", { name: "Add holding" }));
    await row();
    expect(document.activeElement).toBe(pageTitle());
  });

  it("moves the value date to today only while a figure differs", async () => {
    const user = renderPage();
    await chooseMenuAction(user, await row(), "Nifty Index Fund", "Edit");
    const dialog = screen.getByRole("dialog", { name: "Edit holding" });
    const units = within(dialog).getByLabelText("Units") as HTMLInputElement;
    const date = within(dialog).getByLabelText("Value date") as HTMLInputElement;
    await user.type(units, "5");
    expect(date.value).not.toBe("2026-12-01");
    await user.type(units, "{Backspace}");
    expect(date.value).toBe("2026-12-01");
  });

  it("changes the class of a unit holding, but not to a deposit or provident fund", async () => {
    vi.mocked(updateHolding).mockResolvedValue(fund());
    const user = renderPage();
    await chooseMenuAction(user, await row(), "Nifty Index Fund", "Edit");
    const dialog = screen.getByRole("dialog", { name: "Edit holding" });
    const select = within(dialog).getByLabelText("Class");
    expect(within(select).queryByRole("option", { name: "Fixed deposit" })).toBeNull();
    expect(within(select).queryByRole("option", { name: "EPF or PPF" })).toBeNull();
    await user.selectOptions(select, "ETF");
    await user.click(within(dialog).getByRole("button", { name: "Save holding" }));
    expect(updateHolding).toHaveBeenCalledWith("h1", 1, { asset_class: "ETF" });
  });

  it("keeps the class of a deposit fixed", async () => {
    const deposit = fund({ asset_class: "FD", nav_micro: null, units_micro: 0 });
    vi.mocked(getPortfolio).mockResolvedValue(portfolio({ holdings: [deposit] }));
    const user = renderPage();
    await chooseMenuAction(user, await row(), "Nifty Index Fund", "Edit");
    const dialog = screen.getByRole("dialog", { name: "Edit holding" });
    expect(within(dialog).queryByLabelText("Class")).toBeNull();
    expect(within(dialog).getByText("Class: Fixed deposit")).toBeTruthy();
  });
});
