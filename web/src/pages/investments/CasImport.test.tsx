import { screen, waitFor, within } from "@testing-library/react";
import { beforeAll, beforeEach, describe, expect, it, vi } from "vitest";
import { listAccounts } from "../../api/accounts";
import { importCas, previewCas, type CasPreview, type CasScheme } from "../../api/cas";
import { ApiError } from "../../api/client";
import { getPortfolio, matchBalance } from "../../api/wealth";
import { clearLoaderCache } from "../../hooks/loaderCache";
import { demat, portfolio } from "./testData";
import { pageTitle, renderPage, row, stubDialog } from "./testPage";

vi.mock("../../api/accounts", () => ({ listAccounts: vi.fn() }));
vi.mock("../../api/cas", () => ({ previewCas: vi.fn(), importCas: vi.fn() }));
vi.mock("../../api/wealth", () => ({ getPortfolio: vi.fn(), matchBalance: vi.fn() }));

function scheme(overrides: Partial<CasScheme> = {}): CasScheme {
  return {
    instrument_name: "Parag Flexi Cap",
    isin: "INF879O01027",
    folio_last4: "4321",
    asset_class: "EQUITY_MF",
    units_micro: 12_500_000,
    nav_micro: 80_000_000,
    cost_basis_minor: 90_000,
    value_minor: 100_000,
    valuation_date: "2026-11-30",
    new_cashflows: 3,
    known_cashflows: 0,
    status: "NEW",
    history_starts_after_purchase: false,
    ...overrides,
  };
}

function preview(overrides: Partial<CasPreview> = {}): CasPreview {
  return {
    file_hash: "hash-1",
    period_start: "2025-04-01",
    period_end: "2026-11-30",
    schemes: [
      scheme(),
      scheme({ instrument_name: "Liquid Fund", status: "UPDATE", new_cashflows: 1, history_starts_after_purchase: true }),
      scheme({ instrument_name: "Same Fund", status: "NO_CHANGE", new_cashflows: 0 }),
      scheme({ instrument_name: "Stale Fund", status: "OLDER_THAN_SAVED", new_cashflows: 0 }),
    ],
    skipped: [{ instrument_name: "Odd Scheme", reason: "The statement gives no valid ISIN for this scheme." }],
    ...overrides,
  };
}

const result = { holdings_added: 1, holdings_updated: 1, holdings_unchanged: 2, cashflows_added: 4 };

beforeAll(stubDialog);
beforeEach(() => {
  vi.resetAllMocks();
  clearLoaderCache();
  vi.mocked(getPortfolio).mockResolvedValue(portfolio());
  vi.mocked(listAccounts).mockResolvedValue([demat()]);
  vi.mocked(previewCas).mockResolvedValue(preview());
  vi.mocked(importCas).mockResolvedValue(result);
});

async function openImport(user: ReturnType<typeof renderPage>) {
  await user.click(await screen.findByRole("button", { name: "Import a statement" }));
  return screen.getByRole("dialog", { name: "Import a statement" });
}

async function check(user: ReturnType<typeof renderPage>, dialog: HTMLElement, password = "ABCDE1234F") {
  await user.upload(within(dialog).getByLabelText("PDF file"), new File(["%PDF-"], "cas.pdf", { type: "application/pdf" }));
  if (password !== "") {
    await user.type(within(dialog).getByLabelText("Password (optional)"), password);
  }
  await user.click(within(dialog).getByRole("button", { name: "Check statement" }));
}

describe("CAS import", () => {
  it("is offered only with a mutual fund or demat account", async () => {
    vi.mocked(listAccounts).mockResolvedValue([demat({ account_subtype: "FIXED_DEPOSIT" })]);
    renderPage();
    await row();
    expect(screen.queryByRole("button", { name: "Import a statement" })).toBeNull();
  });

  it("asks for a file and clears the password when closed", async () => {
    const user = renderPage();
    const dialog = await openImport(user);
    expect((within(dialog).getByLabelText("Account") as HTMLSelectElement).value).toBe("a1");
    const password = within(dialog).getByLabelText("Password (optional)") as HTMLInputElement;
    expect(password.type).toBe("password");
    expect(password.autocomplete).toBe("off");
    await user.type(password, "secret");
    await user.click(within(dialog).getByRole("button", { name: "Check statement" }));
    expect(within(dialog).getByText("Choose a PDF file to upload.")).toBeTruthy();
    expect(previewCas).not.toHaveBeenCalled();
    await user.click(within(dialog).getByRole("button", { name: "Close" }));
    expect((within(await openImport(user)).getByLabelText("Password (optional)") as HTMLInputElement).value).toBe("");
  });

  it("shows what would change and imports it", async () => {
    const user = renderPage();
    const dialog = await openImport(user);
    await check(user, dialog);
    expect(previewCas).toHaveBeenCalledWith("a1", expect.any(File), "ABCDE1234F");
    expect(await within(dialog).findByText("1 Apr 2025 to 30 Nov 2026", { exact: false })).toBeTruthy();
    for (const words of ["New", "Will be updated", "No change", "Older than what you have"]) {
      expect(within(dialog).getByText(words)).toBeTruthy();
    }
    expect(within(dialog).getByText("Earlier purchases are missing, so there is no yearly return yet.")).toBeTruthy();
    expect(within(dialog).getByText("The statement gives no valid ISIN for this scheme.")).toBeTruthy();
    await user.click(within(dialog).getByRole("button", { name: "Import 2 holdings" }));
    expect(importCas).toHaveBeenCalledWith({ accountId: "a1", file: expect.any(File), password: "ABCDE1234F" }, "hash-1", expect.any(String));
    expect(await screen.findByText("Import finished: 1 holding added, 1 updated, 4 entries added.")).toBeTruthy();
    expect(screen.queryByRole("dialog")).toBeNull();
    expect(getPortfolio).toHaveBeenCalledTimes(2);
    expect(matchBalance).not.toHaveBeenCalled();
  });

  it("offers no import when nothing changes", async () => {
    vi.mocked(previewCas).mockResolvedValue(preview({ schemes: [scheme({ status: "NO_CHANGE", new_cashflows: 0 })] }));
    const user = renderPage();
    const dialog = await openImport(user);
    await check(user, dialog, "");
    expect(await within(dialog).findByText("Nothing in this statement would change your holdings.")).toBeTruthy();
    expect(within(dialog).queryByRole("button", { name: /^Import/ })).toBeNull();
  });

  it.each([
    ["PDF_PASSWORD_REQUIRED", "This PDF is locked. Enter its password, then upload again."],
    ["PDF_PASSWORD_WRONG", "That password does not open this PDF. Check it and try again."],
  ])("puts %s beside the password field", async (code, message) => {
    vi.mocked(previewCas).mockRejectedValue(new ApiError(422, code, "server text"));
    const user = renderPage();
    const dialog = await openImport(user);
    await check(user, dialog, "");
    const password = within(dialog).getByLabelText("Password (optional)");
    await waitFor(() => expect(password.getAttribute("aria-invalid")).toBe("true"));
    expect(within(dialog).getByText(message)).toBeTruthy();
    expect(document.activeElement).toBe(password);
  });

  it("shows the server message for other refusals", async () => {
    vi.mocked(previewCas).mockRejectedValue(new ApiError(422, "CAS_NOT_A_CAS", "This is not a statement."));
    const user = renderPage();
    const dialog = await openImport(user);
    await check(user, dialog);
    expect((await within(dialog).findByRole("alert")).textContent).toBe("This is not a statement.");
  });

  it("goes back to the first step on a conflict, and uses a new key after a new preview", async () => {
    vi.mocked(importCas).mockRejectedValueOnce(new ApiError(409, "CAS_FILE_CHANGED", "This is not the file that was previewed."));
    const user = renderPage();
    const dialog = await openImport(user);
    await check(user, dialog);
    await user.click(await within(dialog).findByRole("button", { name: "Import 2 holdings" }));
    expect((await within(dialog).findByRole("alert")).textContent).toBe("This is not the file that was previewed.");
    await user.click(within(dialog).getByRole("button", { name: "Check statement" }));
    await user.click(await within(dialog).findByRole("button", { name: "Import 2 holdings" }));
    const keys = vi.mocked(importCas).mock.calls.map((call) => call[2]);
    expect(keys[1]).not.toBe(keys[0]);
  });

  it("retries a lost import with the same key, and can go back", async () => {
    vi.mocked(importCas).mockRejectedValueOnce(new ApiError(0, "NETWORK_ERROR", "offline"));
    const user = renderPage();
    const dialog = await openImport(user);
    await check(user, dialog);
    await user.click(await within(dialog).findByRole("button", { name: "Import 2 holdings" }));
    expect((await within(dialog).findByRole("alert")).textContent).toMatch(/Importing again is safe/);
    await user.click(within(dialog).getByRole("button", { name: "Import 2 holdings" }));
    const keys = vi.mocked(importCas).mock.calls.map((call) => call[2]);
    expect(keys[1]).toBe(keys[0]);
  });

  it("goes back from the review without losing the choices", async () => {
    const user = renderPage();
    const dialog = await openImport(user);
    await check(user, dialog);
    await user.click(await within(dialog).findByRole("button", { name: "Back" }));
    expect((within(dialog).getByLabelText("Password (optional)") as HTMLInputElement).value).toBe("ABCDE1234F");
    await user.click(within(dialog).getByRole("button", { name: "Check statement" }));
    expect(previewCas).toHaveBeenCalledTimes(2);
  });

  it("can start from the empty state and then focuses the title", async () => {
    const empty = portfolio({ holdings: [], accounts: [], allocation: [], total_value_minor: 0 });
    vi.mocked(getPortfolio).mockResolvedValueOnce(empty).mockResolvedValue(portfolio());
    const user = renderPage();
    await screen.findByText("No holdings yet");
    const buttons = screen.getAllByRole("button", { name: "Import a statement" });
    await user.click(buttons[buttons.length - 1]!);
    const dialog = screen.getByRole("dialog", { name: "Import a statement" });
    await check(user, dialog);
    await user.click(await within(dialog).findByRole("button", { name: "Import 2 holdings" }));
    await row();
    expect(document.activeElement).toBe(pageTitle());
  });
});
