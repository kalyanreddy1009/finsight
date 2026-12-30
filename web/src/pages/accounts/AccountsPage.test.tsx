import { act, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { StrictMode } from "react";
import { MemoryRouter, useLocation } from "react-router-dom";
import { beforeAll, beforeEach, describe, expect, it, vi } from "vitest";
import { createAccount, getPdfPasswordStatus, listAccounts, updateAccount } from "../../api/accounts";
import { ApiError } from "../../api/client";
import { listSplits, settleSplit, type Split } from "../../api/splits";
import { getNetWorthHistory } from "../../api/netWorth";
import { listStatements, uploadStatement } from "../../api/statements";
import type { Account, NetWorthHistory } from "../../api/types";
import { clearLoaderCache } from "../../hooks/loaderCache";
import { moneyText } from "../plan/testMoney";
import { AccountsPage } from "./AccountsPage";

vi.mock("../../api/accounts", () => ({
  listAccounts: vi.fn(),
  createAccount: vi.fn(),
  updateAccount: vi.fn(),
  getOpeningBalance: vi.fn(() => Promise.resolve({ opening_balance_minor: 0, opening_date: null, editable: true })),
  getPdfPasswordStatus: vi.fn(),
  forgetPdfPassword: vi.fn(),
}));
vi.mock("../../api/splits", () => ({ listSplits: vi.fn(), settleSplit: vi.fn() }));
vi.mock("../../api/statements", () => ({
  listStatements: vi.fn(),
  uploadStatement: vi.fn(),
  listCategories: vi.fn(),
  getStatementReview: vi.fn(),
  patchStatementRow: vi.fn(),
  commitStatement: vi.fn(),
}));

vi.mock("../../api/netWorth", () => ({ getNetWorthHistory: vi.fn() }));

// jsdom may not implement the native dialog methods; these stand-ins toggle the open attribute.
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

function account(
  overrides: Partial<Account> &
    Pick<Account, "id" | "name" | "account_subtype" | "account_class" | "current_balance_minor">,
): Account {
  return {
    institution: null,
    account_last4: null,
    currency: "INR",
    opening_balance_minor: null,
    credit_limit_minor: null,
    billing_day: null,
    due_day: null,
    is_liquid: false,
    is_active: true,
    version: 1,
    created_at: "2026-01-01T00:00:00Z",
    updated_at: "2026-01-01T00:00:00Z",
    ...overrides,
  };
}

const bankAccount = account({
  id: "a1",
  name: "HDFC Savings",
  account_subtype: "BANK_SAVINGS",
  account_class: "ASSET",
  current_balance_minor: 2500005,
  institution: "HDFC Bank",
});
const cardAccount = account({
  id: "c1",
  name: "Amex Gold",
  account_subtype: "CREDIT_CARD",
  account_class: "LIABILITY",
  current_balance_minor: -1600000,
  credit_limit_minor: 5000000,
});
const loanAccount = account({
  id: "l1",
  name: "Home Loan",
  account_subtype: "LOAN_HOME",
  account_class: "LIABILITY",
  current_balance_minor: -1200000,
});

function splitFixture(overrides: Partial<Split> = {}): Split {
  return {
    id: "s1",
    transaction_id: "t1",
    counterparty_name: "Ravi",
    counterparty_vpa: null,
    owed_amount_minor: 50000,
    settled_amount_minor: 0,
    outstanding_minor: 50000,
    status: "OPEN",
    settlement_transaction_id: null,
    created_at: "2026-11-01T00:00:00Z",
    transaction_date: "2026-11-01",
    description: "Dinner",
    ...overrides,
  };
}

function renderPage() {
  return render(
    <MemoryRouter initialEntries={["/accounts"]}>
      <AccountsPage />
    </MemoryRouter>,
  );
}

// Shows the router state, so the test can check that the discard notice was cleared from it.
function RouterStateProbe() {
  const location = useLocation();
  return <p data-testid="router-state">{JSON.stringify(location.state)}</p>;
}

function renderAfterDiscard() {
  return render(
    <StrictMode>
      <MemoryRouter initialEntries={[{ pathname: "/accounts", state: { statementDiscarded: true } }]}>
        <AccountsPage />
        <RouterStateProbe />
      </MemoryRouter>
    </StrictMode>,
  );
}

const netWorthHistory: NetWorthHistory = {
  as_of: "2026-11-12",
  points: [
    { month: "2026-10", date: "2026-10-31", assets_minor: 1000000, liabilities_minor: -200000, net_worth_minor: 800000 },
    { month: "2026-11", date: "2026-11-12", assets_minor: 2500000, liabilities_minor: -500000, net_worth_minor: 2000000 },
  ],
};

beforeEach(() => {
  vi.resetAllMocks();
  clearLoaderCache();
  vi.mocked(listAccounts).mockResolvedValue([bankAccount, cardAccount, loanAccount]);
  vi.mocked(listSplits).mockResolvedValue([]);
  vi.mocked(getPdfPasswordStatus).mockResolvedValue({ saved: false });
  vi.mocked(listStatements).mockResolvedValue([]);
  vi.mocked(getNetWorthHistory).mockResolvedValue(netWorthHistory);
});

// Matches an account balance cell by its full text, e.g. "₹12,000.00 owed" (Money splits the paise into a child span).
function balanceOf(text: string): (content: string, element: Element | null) => boolean {
  return (_content, element) => element !== null && element.classList.contains("account-balance") && element.textContent === text;
}

describe("discard notice", () => {
  const NOTICE = "Statement discarded. Your balances did not change.";

  it("confirms the discard, focuses the confirmation once, and keeps it visible", async () => {
    renderAfterDiscard();

    const notice = screen.getByText(NOTICE);
    expect(notice.getAttribute("role")).toBe("status");
    await waitFor(() => expect(document.activeElement).toBe(notice));
    expect(await screen.findByRole("heading", { name: "Cards" })).toBeTruthy();
    expect(screen.getByText(NOTICE)).toBeTruthy();
  });

  it("clears the router state, so a reload or Back does not confirm it again", async () => {
    renderAfterDiscard();

    await waitFor(() => expect(screen.getByTestId("router-state").textContent).toBe("null"));
    expect(screen.getByText(NOTICE)).toBeTruthy();
  });

  it("does not show the notice on a normal visit", async () => {
    renderPage();

    expect(await screen.findByRole("heading", { name: "Cards" })).toBeTruthy();
    expect(screen.queryByText(NOTICE)).toBeNull();
  });
});

describe("account list", () => {
  it("groups accounts by subtype and shows liabilities as owed", async () => {
    renderPage();

    expect(await screen.findByRole("heading", { name: "Bank & cash" })).toBeTruthy();
    expect(screen.getByRole("heading", { name: "Cards" })).toBeTruthy();
    expect(screen.getByRole("heading", { name: "Loans" })).toBeTruthy();
    expect(screen.getByText(balanceOf("₹12,000.00 owed"))).toBeTruthy();
    expect(screen.getByText(balanceOf("₹16,000.00 owed"))).toBeTruthy();
    expect(screen.getByText("32% of ₹50,000 limit")).toBeTruthy();
    // 32% of the limit is past the 30% mark, so the bar warns; the words carry the number too.
    expect(document.querySelector(".util-track.is-warning")).not.toBeNull();
    expect(screen.queryByText(/−/)).toBeNull();
  });

  it("shows the empty state with an Add account button", async () => {
    vi.mocked(listAccounts).mockResolvedValue([]);
    renderPage();

    expect(await screen.findByText("No accounts yet")).toBeTruthy();
    expect(screen.getAllByRole("button", { name: "Add account" }).length).toBe(2);
    expect(screen.getByText(/upload a bank statement below and FinSight adds its account/)).toBeTruthy();
    expect(screen.getByRole("button", { name: "Upload statement" })).toBeTruthy();
  });
});

describe("group totals", () => {
  it("shows the total of each group next to its title, as owed for liabilities", async () => {
    renderPage();

    const cards = (await screen.findByRole("heading", { name: "Cards" })).closest("section") as HTMLElement;
    expect(within(cards).getByText(moneyText("₹16,000"))).toBeTruthy();
    expect(cards.querySelector(".accounts-total")?.textContent).toBe("₹16,000 owed");
    const bank = screen.getByRole("heading", { name: "Bank & cash" }).closest("section") as HTMLElement;
    expect(bank.querySelector(".accounts-total")?.textContent).toBe("₹25,000");
  });
});

describe("add account", () => {
  it("posts integer paise and requires an opening date when a balance is entered", async () => {
    vi.mocked(createAccount).mockResolvedValue(bankAccount);
    const user = userEvent.setup();
    renderPage();

    await screen.findByRole("heading", { name: "Bank & cash" });
    await user.click(screen.getByRole("button", { name: "Add account" }));
    const dialog = screen.getByRole("dialog");
    await user.type(within(dialog).getByLabelText("Account name"), "Goa Trip Cash");
    await user.selectOptions(within(dialog).getByLabelText("Account type"), "CASH");
    await user.type(within(dialog).getByLabelText("Opening balance"), "5000.50");
    await user.click(within(dialog).getByRole("button", { name: "Add account" }));

    expect(within(dialog).getByText("Enter the date this balance is as of.")).toBeTruthy();
    expect(createAccount).not.toHaveBeenCalled();

    fireEvent.change(within(dialog).getByLabelText("Opening date"), { target: { value: "2026-04-01" } });
    await user.click(within(dialog).getByRole("button", { name: "Add account" }));

    await waitFor(() => expect(createAccount).toHaveBeenCalledTimes(1));
    expect(createAccount).toHaveBeenCalledWith({
      name: "Goa Trip Cash",
      account_subtype: "CASH",
      opening_balance_minor: 500050,
      opening_date: "2026-04-01",
    }, expect.any(String));
  });
});

describe("owed to you", () => {
  it("lists open splits and shows the empty state when there are none", async () => {
    vi.mocked(listSplits).mockResolvedValue([]);
    renderPage();

    expect(await screen.findByText("Nobody owes you anything.")).toBeTruthy();
    expect(listSplits).toHaveBeenCalledWith("OPEN");
    expect(listSplits).toHaveBeenCalledWith("PARTIAL");
  });

  it("cannot take more than the outstanding amount and posts the right body", async () => {
    vi.mocked(listSplits).mockImplementation(async (status) => (status === "OPEN" ? [splitFixture()] : []));
    vi.mocked(settleSplit).mockResolvedValue({ transaction: {} as never, split: splitFixture() });
    const user = userEvent.setup();
    renderPage();

    await user.click(await screen.findByRole("button", { name: "Record repayment" }));
    const dialog = screen.getByRole("dialog");
    const amount = within(dialog).getByLabelText("Amount (₹)") as HTMLInputElement;
    expect(amount.value).toBe("500.00");
    expect(within(dialog).queryByRole("option", { name: "Amex Gold" })).toBeNull();

    await user.clear(amount);
    await user.type(amount, "600");
    await user.click(within(dialog).getByRole("button", { name: "Record repayment" }));
    expect(within(dialog).getByText("The amount cannot be more than ₹500.00.")).toBeTruthy();
    expect(settleSplit).not.toHaveBeenCalled();

    await user.clear(amount);
    await user.type(amount, "200");
    await user.click(within(dialog).getByRole("button", { name: "Record repayment" }));

    await waitFor(() => expect(settleSplit).toHaveBeenCalledTimes(1));
    expect(settleSplit).toHaveBeenCalledWith(
      "s1",
      expect.objectContaining({ bank_account_id: "a1", amount_minor: 20000 }),
      expect.any(String),
    );
  });
});

describe("statements", () => {
  it("lists each statement with its period, a status chip and a review link", async () => {
    vi.mocked(listStatements).mockResolvedValue([
      {
        id: "st-1",
        account_id: "a1",
        statement_kind: "CSV",
        original_filename: "may.csv",
        statement_start_date: "2026-05-01",
        statement_end_date: "2026-05-31",
        opening_balance_minor: 0,
        closing_balance_minor: 0,
        reconciliation_diff_minor: 0,
        processing_status: "REVIEW_REQUIRED",
        uploaded_at: "2026-06-01T00:00:00Z",
        approved_at: null,
      },
    ]);
    renderPage();

    const row = (await screen.findByText("may.csv")).closest("li") as HTMLElement;
    expect(within(row).getByText("1 May 2026 to 31 May 2026")).toBeTruthy();
    expect(within(row).getByText("Ready to review").classList.contains("status-text")).toBe(true);
    expect(within(row).getByRole("link", { name: "Review may.csv" }).getAttribute("href")).toContain("statement=st-1");
  });
});

describe("statement upload", () => {
  async function chooseFile(user: ReturnType<typeof userEvent.setup>, name: string) {
    await user.click(await screen.findByRole("button", { name: "Upload statement" }));
    const dialog = screen.getByRole("dialog");
    const input = within(dialog).getByLabelText(/Statement file/);
    await user.upload(input, new File(["date,amount"], name, { type: "text/csv" }));
    return dialog;
  }

  it("maps DUPLICATE_STATEMENT to a message with a link to the existing review", async () => {
    vi.mocked(uploadStatement).mockRejectedValue(
      new ApiError(409, "DUPLICATE_STATEMENT", "This statement was already imported.", { statement_id: "st-9" }),
    );
    const user = userEvent.setup();
    renderPage();
    const dialog = await chooseFile(user, "may.csv");

    await user.click(within(dialog).getByRole("button", { name: "Upload" }));

    expect(await within(dialog).findByText("This file was already uploaded.")).toBeTruthy();
    const link = within(dialog).getByRole("link", { name: "View its review" });
    expect(link.getAttribute("href") ?? "").toContain("statement=st-9");
  });

  it("maps LAYOUT_DRIFT to the layout message", async () => {
    vi.mocked(uploadStatement).mockRejectedValue(new ApiError(422, "LAYOUT_DRIFT", "drift"));
    const user = userEvent.setup();
    renderPage();
    const dialog = await chooseFile(user, "may.csv");

    await user.click(within(dialog).getByRole("button", { name: "Upload" }));

    expect(
      await within(dialog).findByText(
        "This statement's layout differs from the last one for this account, so it was not imported.",
      ),
    ).toBeTruthy();
  });

  async function choosePdf(user: ReturnType<typeof userEvent.setup>, name: string): Promise<HTMLElement> {
    renderPage();
    await user.click(await screen.findByRole("button", { name: "Upload statement" }));
    const dialog = screen.getByRole("dialog");
    await user.selectOptions(within(dialog).getByLabelText("Statement type"), "BANK_PDF");
    const input = within(dialog).getByLabelText("Statement file (PDF)") as HTMLInputElement;
    expect(input.accept).toBe(".pdf,application/pdf");
    fireEvent.change(input, { target: { files: [new File(["%PDF-1.7"], name, { type: "application/pdf" })] } });
    return dialog;
  }

  it("uploads a bank statement PDF as BANK_PDF", async () => {
    const user = userEvent.setup();
    vi.mocked(uploadStatement).mockReturnValue(new Promise(() => undefined));
    const dialog = await choosePdf(user, "may.PDF");
    await user.click(within(dialog).getByRole("button", { name: "Upload" }));

    expect(uploadStatement).toHaveBeenCalledTimes(1);
    expect(vi.mocked(uploadStatement).mock.calls[0]?.[2]).toBe("BANK_PDF");
  });

  it("asks for a PDF when another file is chosen for a bank statement PDF", async () => {
    const user = userEvent.setup();
    const dialog = await choosePdf(user, "may.csv");
    await user.click(within(dialog).getByRole("button", { name: "Upload" }));

    expect(within(dialog).getByText("Choose a file that ends in .pdf.")).toBeTruthy();
    expect(uploadStatement).not.toHaveBeenCalled();
  });

  it.each([
    ["PDF_PASSWORD_REQUIRED", "PDF_PASSWORD_REQUIRED: the file needs a password to open", "This PDF is locked. Enter its password, then upload again."],
    [
      "PDF_BAD_ROW",
      "PDF_BAD_ROW: page 2 row 5 is followed by a line that cannot be placed",
      "This PDF could not be read with certainty, so nothing was imported (page 2 row 5 is followed by a line that cannot be placed). Upload the CSV from your bank instead.",
    ],
  ])("explains %s in plain words", async (code, message, shown) => {
    const user = userEvent.setup();
    vi.mocked(uploadStatement).mockRejectedValue(new ApiError(422, code, message));
    const dialog = await choosePdf(user, "may.pdf");
    await user.click(within(dialog).getByRole("button", { name: "Upload" }));

    expect(await within(dialog).findByText(shown)).toBeTruthy();
  });

  it("offers CSV and bank PDFs, and marks card and CAS PDFs as disabled", async () => {
    const user = userEvent.setup();
    renderPage();
    await user.click(await screen.findByRole("button", { name: "Upload statement" }));
    const dialog = screen.getByRole("dialog");
    const kind = within(dialog).getByLabelText("Statement type") as HTMLSelectElement;
    const isDisabled = (name: string) => (within(kind).getByRole("option", { name }) as HTMLOptionElement).disabled;
    expect(kind.value).toBe("CSV");
    expect(isDisabled("Bank statement (PDF)")).toBe(false);
    expect(isDisabled("Card statement (PDF)")).toBe(true);
    expect(isDisabled("CAS statement (PDF)")).toBe(true);
  });
});

describe("net worth section", () => {
  it("shows net worth above the account list", async () => {
    renderPage();

    const heading = await screen.findByRole("heading", { name: "Net worth" });
    const bank = await screen.findByRole("heading", { name: "Bank & cash" });
    expect(heading.compareDocumentPosition(bank) & Node.DOCUMENT_POSITION_FOLLOWING).toBeTruthy();
    expect(await screen.findByText("Up ₹12,000 since the end of October")).toBeTruthy();
  });

  it("keeps the account list working when the history request fails", async () => {
    vi.mocked(getNetWorthHistory).mockRejectedValue(new ApiError(500, "INTERNAL", "boom"));
    renderPage();

    expect(await screen.findByText("Could not load your net worth history.")).toBeTruthy();
    expect(await screen.findByRole("heading", { name: "Bank & cash" })).toBeTruthy();
    expect(screen.getByRole("heading", { name: "Cards" })).toBeTruthy();
  });

  it("updates when an account is added without leaving the page", async () => {
    const user = userEvent.setup();
    const added = account({
      id: "acc-new",
      name: "Goa Trip Cash",
      account_class: "ASSET",
      account_subtype: "CASH",
      current_balance_minor: 5_000_000,
    });
    const updated = netWorthHistory.points.map((point) => ({ ...point, net_worth_minor: 98_765_400 }));
    renderPage();
    expect(await screen.findByText("Up ₹12,000 since the end of October")).toBeTruthy();

    vi.mocked(createAccount).mockResolvedValue(added);
    vi.mocked(listAccounts).mockResolvedValue([bankAccount, cardAccount, loanAccount, added]);
    vi.mocked(getNetWorthHistory).mockResolvedValue({ ...netWorthHistory, points: updated });
    await user.click(screen.getByRole("button", { name: "Add account" }));
    const dialog = screen.getByRole("dialog");
    await user.type(within(dialog).getByLabelText("Account name"), "Goa Trip Cash");
    await user.selectOptions(within(dialog).getByLabelText("Account type"), "CASH");
    await user.click(within(dialog).getByRole("button", { name: "Add account" }));

    expect(await screen.findByText("₹9,87,654")).toBeTruthy();
    expect(getNetWorthHistory).toHaveBeenCalledTimes(2);
  });

  it("is not shown, and not requested, without accounts", async () => {
    vi.mocked(listAccounts).mockResolvedValue([]);
    renderPage();

    expect(await screen.findByText("No accounts yet")).toBeTruthy();
    expect(screen.queryByRole("heading", { name: "Net worth" })).toBeNull();
    expect(getNetWorthHistory).not.toHaveBeenCalled();
  });
});

describe("edit, close and reopen", () => {
  const walletAccount = account({
    id: "w1",
    name: "Old Wallet",
    account_subtype: "WALLET",
    account_class: "ASSET",
    current_balance_minor: 0,
  });
  const dormantAccount = account({
    id: "d1",
    name: "Dormant Savings",
    account_subtype: "BANK_SAVINGS",
    account_class: "ASSET",
    current_balance_minor: 0,
    is_active: false,
  });

  function sectionOf(heading: string): HTMLElement {
    return screen.getByRole("heading", { name: heading }).closest("section") as HTMLElement;
  }

  it("edits an account and shows the saved name in its row", async () => {
    vi.mocked(updateAccount).mockResolvedValue({ ...bankAccount, name: "Main Savings", version: 2 });
    const user = userEvent.setup();
    renderPage();

    await user.click(await screen.findByRole("button", { name: "More actions for HDFC Savings" }));
    await user.click(screen.getByRole("menuitem", { name: "Edit" }));
    const dialog = screen.getByRole("dialog");
    await user.clear(within(dialog).getByLabelText("Account name"));
    await user.type(within(dialog).getByLabelText("Account name"), "Main Savings");
    await user.click(within(dialog).getByRole("button", { name: "Save changes" }));

    await waitFor(() => expect(updateAccount).toHaveBeenCalledWith("a1", 1, { name: "Main Savings" }));
    expect(await screen.findByText("Main Savings")).toBeTruthy();
  });

  it("closes an account, moves it to Closed, focuses its menu and announces it", async () => {
    vi.mocked(listAccounts).mockResolvedValue([bankAccount, cardAccount, loanAccount, walletAccount]);
    vi.mocked(updateAccount).mockResolvedValue({ ...walletAccount, is_active: false, version: 2 });
    const user = userEvent.setup();
    renderPage();

    await user.click(await screen.findByRole("button", { name: "More actions for Old Wallet" }));
    await user.click(screen.getByRole("menuitem", { name: "Close account" }));
    const dialog = screen.getByRole("dialog");
    await user.click(within(dialog).getByRole("button", { name: "Close account" }));

    await waitFor(() => expect(sectionOf("Closed").textContent).toContain("Old Wallet"));
    expect(updateAccount).toHaveBeenCalledWith("w1", 1, { is_active: false });
    await waitFor(() =>
      expect(document.activeElement).toBe(screen.getByRole("button", { name: "More actions for Old Wallet" })),
    );
    expect(screen.getByText("Old Wallet closed.").closest('[role="status"]')).not.toBeNull();
  });

  it("reopens an account, moves it back to its group and focuses its menu", async () => {
    vi.mocked(listAccounts).mockResolvedValue([bankAccount, cardAccount, loanAccount, dormantAccount]);
    vi.mocked(updateAccount).mockResolvedValue({ ...dormantAccount, is_active: true, version: 2 });
    const user = userEvent.setup();
    renderPage();

    await user.click(await screen.findByRole("button", { name: "More actions for Dormant Savings" }));
    await user.click(screen.getByRole("menuitem", { name: "Reopen account" }));

    await waitFor(() => expect(sectionOf("Bank & cash").textContent).toContain("Dormant Savings"));
    expect(updateAccount).toHaveBeenCalledWith("d1", 1, { is_active: true });
    await waitFor(() =>
      expect(document.activeElement).toBe(screen.getByRole("button", { name: "More actions for Dormant Savings" })),
    );
    expect(screen.getByText("Dormant Savings reopened.")).toBeTruthy();
    expect(screen.queryByRole("heading", { name: "Closed" })).toBeNull();
  });

  it("shows the failure in the account's own row and gives its menu focus back", async () => {
    vi.mocked(listAccounts).mockResolvedValue([bankAccount, dormantAccount]);
    let fail: (reason: Error) => void = () => undefined;
    vi.mocked(updateAccount).mockReturnValue(
      new Promise((_, reject) => {
        fail = reject;
      }),
    );
    const user = userEvent.setup();
    renderPage();

    await user.click(await screen.findByRole("button", { name: "More actions for Dormant Savings" }));
    await user.click(screen.getByRole("menuitem", { name: "Reopen account" }));
    const menuButton = screen.getByRole("button", { name: "More actions for Dormant Savings" });
    expect(menuButton.hasAttribute("disabled")).toBe(true);
    // Browsers drop focus from a button that becomes disabled; jsdom keeps it.
    act(() => menuButton.blur());
    await act(async () => fail(new ApiError(500, "INTERNAL", "Could not reopen the account.")));

    const alert = await screen.findByRole("alert");
    expect(alert.textContent).toBe("Could not reopen the account.");
    expect(alert.closest("li")?.textContent).toContain("Dormant Savings");
    expect(sectionOf("Closed").contains(alert)).toBe(true);
    expect(document.activeElement).toBe(menuButton);
  });

  it("reloads the accounts when the reopened account was changed somewhere else", async () => {
    vi.mocked(listAccounts).mockResolvedValue([bankAccount, dormantAccount]);
    vi.mocked(updateAccount).mockRejectedValue(new ApiError(409, "VERSION_CONFLICT", "Changed."));
    const user = userEvent.setup();
    renderPage();
    const menuButton = await screen.findByRole("button", { name: "More actions for Dormant Savings" });
    const loads = vi.mocked(listAccounts).mock.calls.length;

    await user.click(menuButton);
    await user.click(screen.getByRole("menuitem", { name: "Reopen account" }));

    expect((await screen.findByRole("alert")).textContent).toBe(
      "This account was changed somewhere else. Check it and try again.",
    );
    await waitFor(() => expect(vi.mocked(listAccounts).mock.calls.length).toBe(loads + 1));
  });

  it("keeps a row disabled until its own reopen finishes", async () => {
    const second = { ...dormantAccount, id: "d2", name: "Spare Savings" };
    vi.mocked(listAccounts).mockResolvedValue([dormantAccount, second]);
    const finish = new Map<string, (saved: Account) => void>();
    vi.mocked(updateAccount).mockImplementation((id) => new Promise((resolve) => void finish.set(id, resolve)));
    const user = userEvent.setup();
    renderPage();
    for (const name of ["Dormant Savings", "Spare Savings"]) {
      await user.click(await screen.findByRole("button", { name: `More actions for ${name}` }));
      await user.click(screen.getByRole("menuitem", { name: "Reopen account" }));
    }
    const isDisabled = (name: string) =>
      screen.getByRole("button", { name: `More actions for ${name}` }).hasAttribute("disabled");
    expect([isDisabled("Dormant Savings"), isDisabled("Spare Savings")]).toEqual([true, true]);

    await act(async () => finish.get("d2")?.({ ...second, is_active: true, version: 2 }));

    expect([isDisabled("Dormant Savings"), isDisabled("Spare Savings")]).toEqual([true, false]);
  });
});

describe("investments link", () => {
  it("leads from the accounts page to the investments screen", async () => {
    vi.mocked(listAccounts).mockResolvedValue([]);
    render(
      <MemoryRouter>
        <AccountsPage />
      </MemoryRouter>,
    );
    expect(screen.getByRole("link", { name: "Investments" }).getAttribute("href")).toBe("/accounts/investments");
    await screen.findByText("No accounts yet");
  });
});
