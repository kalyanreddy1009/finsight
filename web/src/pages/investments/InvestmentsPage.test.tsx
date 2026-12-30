import { render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { MemoryRouter } from "react-router-dom";
import { beforeAll, beforeEach, describe, expect, it, vi } from "vitest";
import { listAccounts } from "../../api/accounts";
import { ApiError } from "../../api/client";
import { addCashflow, createHolding, deleteCashflow, deleteHolding, getPortfolio, listCashflows, matchBalance, updateHolding, type Cashflow } from "../../api/wealth";
import { clearLoaderCache } from "../../hooks/loaderCache";
import { chooseMenuAction, moneyText } from "../plan/testMoney";
import { InvestmentsPage } from "./InvestmentsPage";
import { demat, fund, portfolio } from "./testData";

vi.mock("../../api/accounts", () => ({ listAccounts: vi.fn() }));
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

beforeAll(() => {
  if (typeof HTMLDialogElement.prototype.showModal !== "function") {
    HTMLDialogElement.prototype.showModal = function showModal(this: HTMLDialogElement) {
      this.setAttribute("open", "");
    };
  }
  if (typeof HTMLDialogElement.prototype.close !== "function") {
    HTMLDialogElement.prototype.close = function close(this: HTMLDialogElement) {
      this.removeAttribute("open");
      this.dispatchEvent(new Event("close"));
    };
  }
});

const bought: Cashflow = { id: "f1", holding_id: "h1", flow_date: "2026-01-05", kind: "BUY", amount_minor: 100_000, units_micro: 10_000_000, source: "MANUAL", created_at: "2026-01-05T00:00:00Z" };

function renderPage() {
  render(
    <MemoryRouter>
      <InvestmentsPage />
    </MemoryRouter>,
  );
  return userEvent.setup();
}

async function row(name = "Nifty Index Fund") {
  return (await screen.findByText(name)).closest("li") as HTMLElement;
}

beforeEach(() => {
  vi.resetAllMocks();
  clearLoaderCache();
  vi.mocked(getPortfolio).mockResolvedValue(portfolio());
  vi.mocked(listAccounts).mockResolvedValue([demat()]);
});

describe("investments page", () => {
  it("shows the totals, allocation and holding with a way back", async () => {
    renderPage();
    const item = await row();
    expect(screen.getByRole("link", { name: "Back to accounts" }).getAttribute("href")).toBe("/accounts");
    expect(screen.getByText("As of 1 Dec 2026")).toBeTruthy();
    expect(within(item).getByText("Equity fund")).toBeTruthy();
    expect(within(item).getByText("12.34%")).toBeTruthy();
    expect(within(item).getByText(moneyText("+₹200.00"))).toBeTruthy();
    expect(within(screen.getByRole("region", { name: "Allocation" })).getByText("100%")).toBeTruthy();
    expect(screen.queryByText(/yearly return covers/)).toBeNull();
  });

  it("uses words when there is no return, and shows no gain without a cost", async () => {
    const holding = fund({ xirr_bps: null, xirr_reason: "TOO_RECENT", cost_basis_minor: 0, gain_bps: null, gain_minor: null });
    vi.mocked(getPortfolio).mockResolvedValue(portfolio({ xirr_bps: null, xirr_reason: "NO_HISTORY", gain_bps: null, gain_minor: null, gain_covered_value_minor: 0, total_cost_minor: 0, holdings: [holding] }));
    renderPage();
    const item = await row();
    expect(within(item).getByText("Shown after 90 days of history.")).toBeTruthy();
    expect(screen.getByText("Add your purchases to see the yearly return.")).toBeTruthy();
    expect(screen.getAllByText("Cost not added")).toHaveLength(2);
    expect(screen.queryByText(moneyText("+₹1,200.00"))).toBeNull();
  });

  it("says how much of the value the return covers", async () => {
    vi.mocked(getPortfolio).mockResolvedValue(portfolio({ xirr_covered_value_minor: 50_000 }));
    renderPage();
    expect(await screen.findByText("The yearly return covers ₹500.00 of ₹1,200.00.")).toBeTruthy();
  });

  it("links to adding an account when there is no investment account", async () => {
    vi.mocked(getPortfolio).mockResolvedValue(portfolio({ holdings: [], accounts: [], allocation: [], total_value_minor: 0 }));
    vi.mocked(listAccounts).mockResolvedValue([]);
    renderPage();
    expect((await screen.findByRole("link", { name: "Add an investment account" })).getAttribute("href")).toBe("/accounts");
    expect(screen.queryByRole("button", { name: "Add holding" })).toBeNull();
  });

  it("offers a retry when loading fails", async () => {
    vi.mocked(getPortfolio).mockRejectedValueOnce(new ApiError(0, "NETWORK_ERROR", "offline"));
    const user = renderPage();
    await user.click(await screen.findByRole("button", { name: "Try again" }));
    expect(await screen.findByText("Nifty Index Fund")).toBeTruthy();
  });

  it("adds a holding and reuses the key when the user retries", async () => {
    vi.mocked(createHolding).mockRejectedValueOnce(new ApiError(0, "NETWORK_ERROR", "offline")).mockResolvedValue(fund());
    const user = renderPage();
    await user.click(await screen.findByRole("button", { name: "Add holding" }));
    const dialog = screen.getByRole("dialog", { name: "Add holding" });
    await user.selectOptions(within(dialog).getByLabelText("Class"), "FD");
    expect(within(dialog).queryByLabelText("ISIN (optional)")).toBeNull();
    await user.type(within(dialog).getByLabelText("Name"), "Bank deposit");
    await user.type(within(dialog).getByLabelText("Current value (₹)"), "5000");
    await user.click(within(dialog).getByRole("button", { name: "Add holding" }));
    expect((await within(dialog).findByRole("alert")).textContent).toBe("offline It may have been saved. Check the list before trying again.");
    await user.click(within(dialog).getByRole("button", { name: "Add holding" }));
    await waitFor(() => expect(createHolding).toHaveBeenCalledTimes(2));
    const calls = vi.mocked(createHolding).mock.calls;
    expect(calls[0]?.[1]).toBe(calls[1]?.[1]);
    expect(calls[1]?.[0]).toMatchObject({ account_id: "a1", asset_class: "FD", current_value_minor: 500_000 });
    await waitFor(() => expect(getPortfolio).toHaveBeenCalledTimes(3));
  });

  it("edits with the version and explains a conflict", async () => {
    vi.mocked(updateHolding).mockRejectedValue(new ApiError(409, "VERSION_CONFLICT", "changed"));
    const user = renderPage();
    await chooseMenuAction(user, await row(), "Nifty Index Fund", "Edit");
    const dialog = screen.getByRole("dialog", { name: "Edit holding" });
    const name = within(dialog).getByLabelText("Name");
    await user.clear(name);
    await user.type(name, "Renamed");
    await user.click(within(dialog).getByRole("button", { name: "Save holding" }));
    expect((await within(dialog).findByRole("alert")).textContent).toMatch(/changed somewhere else/);
    expect(updateHolding).toHaveBeenCalledWith("h1", 1, { instrument_name: "Renamed" });
    expect(getPortfolio).toHaveBeenCalledTimes(2);
  });

  it("names what a delete loses before deleting", async () => {
    vi.mocked(deleteHolding).mockResolvedValue();
    const user = renderPage();
    await chooseMenuAction(user, await row(), "Nifty Index Fund", "Delete");
    expect(deleteHolding).not.toHaveBeenCalled();
    expect(screen.getByRole("group", { name: /purchases and payouts/ })).toBeTruthy();
    await user.click(screen.getByRole("button", { name: "Confirm delete" }));
    expect(deleteHolding).toHaveBeenCalledWith("h1", 1);
    expect(await screen.findByText("Nifty Index Fund deleted.")).toBeTruthy();
  });

  it("adds and deletes purchases, keeping the holding version current", async () => {
    vi.mocked(listCashflows).mockResolvedValue({ flows: [], holdingVersion: 1 });
    vi.mocked(addCashflow).mockResolvedValue({ flow: bought, holdingVersion: 2 });
    vi.mocked(deleteCashflow).mockResolvedValue(3);
    const user = renderPage();
    await chooseMenuAction(user, await row(), "Nifty Index Fund", "Purchases and payouts");
    const dialog = screen.getByRole("dialog", { name: "Purchases and payouts" });
    expect(await within(dialog).findByText(/No entries yet/)).toBeTruthy();
    await user.type(within(dialog).getByLabelText("Amount (₹)"), "1000");
    await user.type(within(dialog).getByLabelText("Units"), "10");
    await user.click(within(dialog).getByRole("button", { name: "Add entry" }));
    expect(addCashflow).toHaveBeenCalledWith("h1", expect.objectContaining({ kind: "BUY", amount_minor: 100_000, units_micro: 10_000_000 }), expect.any(String));
    await user.click(await within(dialog).findByRole("button", { name: "Delete Bought on 5 Jan 2026" }));
    await user.click(within(dialog).getByRole("button", { name: "Confirm delete" }));
    expect(deleteCashflow).toHaveBeenCalledWith("h1", "f1", 2);
    expect(await within(dialog).findByText(/No entries yet/)).toBeTruthy();
  });

  it("lists the newest entry first, below the form", async () => {
    const later = { ...bought, id: "f2", flow_date: "2026-03-05" };
    vi.mocked(listCashflows).mockResolvedValue({ flows: [bought, later], holdingVersion: 1 });
    const user = renderPage();
    await chooseMenuAction(user, await row(), "Nifty Index Fund", "Purchases and payouts");
    const dialog = screen.getByRole("dialog", { name: "Purchases and payouts" });

    const names = (await within(dialog).findAllByRole("button", { name: /^(Add entry|Delete Bought)/ })).map(
      (button) => button.getAttribute("aria-label") ?? button.textContent,
    );

    expect(names).toEqual(["Add entry", "Delete Bought on 5 Mar 2026", "Delete Bought on 5 Jan 2026"]);
  });

  it("reloads the figures after the holdings value is used", async () => {
    const differing = { account_id: "a1", name: "Zerodha", holdings_value_minor: 120_000, ledger_balance_minor: 100_000 };
    vi.mocked(getPortfolio)
      .mockResolvedValueOnce(portfolio({ accounts: [differing] }))
      .mockResolvedValue(portfolio({ accounts: [{ ...differing, ledger_balance_minor: 120_000 }] }));
    vi.mocked(matchBalance).mockResolvedValue(undefined as never);
    const user = renderPage();
    await user.click(await screen.findByRole("button", { name: "Use the holdings value" }));
    await user.click(screen.getByRole("button", { name: "Use ₹1,200.00" }));

    await waitFor(() => expect(screen.queryByRole("button", { name: "Use the holdings value" })).toBeNull());
    expect(screen.queryByRole("dialog")).toBeNull();
  });

  it("hides units for a payout", async () => {
    vi.mocked(listCashflows).mockResolvedValue({ flows: [], holdingVersion: 1 });
    const user = renderPage();
    await chooseMenuAction(user, await row(), "Nifty Index Fund", "Purchases and payouts");
    await user.selectOptions(await screen.findByLabelText("Kind"), "DIVIDEND_PAYOUT");
    expect(screen.queryByLabelText("Units")).toBeNull();
  });

  it("uses the holdings value only after a confirmation", async () => {
    vi.mocked(getPortfolio).mockResolvedValue(portfolio({ accounts: [{ account_id: "a1", name: "Zerodha", holdings_value_minor: 120_000, ledger_balance_minor: 100_000 }] }));
    vi.mocked(matchBalance).mockRejectedValue(new ApiError(409, "HOLDINGS_CHANGED", "changed"));
    const user = renderPage();
    expect(await screen.findByText("Your net worth uses ₹1,000.00 for this account. Your holdings add up to ₹1,200.00.")).toBeTruthy();
    await user.click(screen.getByRole("button", { name: "Use the holdings value" }));
    expect(matchBalance).not.toHaveBeenCalled();
    await user.click(screen.getByRole("button", { name: "Use ₹1,200.00" }));
    expect(matchBalance).toHaveBeenCalledWith("a1", 120_000, expect.any(String));
    expect(await screen.findByText(/holdings changed/i)).toBeTruthy();
    expect(getPortfolio).toHaveBeenCalledTimes(2);
  });
});

describe("sold or matured holdings", () => {
  const sold = (overrides: Parameters<typeof fund>[0]) =>
    fund({ is_closed: true, units_micro: 0, value_minor: 0, ...overrides });

  it("keeps them in a collapsed group with the profit or loss made and no units or price", async () => {
    const holdings = [
      fund(),
      sold({ id: "h2", instrument_name: "Old Fund", gain_minor: -5_000, gain_bps: -500 }),
      sold({ id: "h3", instrument_name: "Old Share", gain_minor: 7_000, gain_bps: 700 }),
      sold({ id: "h4", instrument_name: "Old ETF", gain_minor: null, gain_bps: null, xirr_bps: null, xirr_reason: "NO_HISTORY" }),
    ];
    vi.mocked(getPortfolio).mockResolvedValue(portfolio({ holdings }));
    renderPage();
    const summary = await screen.findByText("Sold or matured (3)");
    expect((summary.closest("details") as HTMLDetailsElement).open).toBe(false);
    const lost = await row("Old Fund");
    expect(within(lost).getByText("Loss made")).toBeTruthy();
    expect(within(lost).queryByText("Units")).toBeNull();
    expect(within(lost).queryByText("Price per unit")).toBeNull();
    expect(within(await row("Old Share")).getByText("Profit made")).toBeTruthy();
    expect(within(await row("Old ETF")).getByText("Add your purchases and sales to see the result.")).toBeTruthy();
  });

  it("explains an incomplete deposit history in money, not units", async () => {
    const deposit = fund({ asset_class: "FD", nav_micro: null, units_micro: 0, xirr_bps: null, xirr_reason: "HISTORY_INCOMPLETE" });
    vi.mocked(getPortfolio).mockResolvedValue(portfolio({ holdings: [deposit], xirr_bps: null, xirr_reason: "HISTORY_INCOMPLETE" }));
    renderPage();
    await row();
    expect(screen.getAllByText("Your entries do not match this holding's cost or value date.")).toHaveLength(1);
    expect(screen.getByText("No holding has a complete history yet.")).toBeTruthy();
  });
});
