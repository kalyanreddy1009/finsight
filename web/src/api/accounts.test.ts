import { beforeEach, describe, expect, it, vi } from "vitest";
import { request } from "./client";
import {
  createAccount,
  forgetPdfPassword,
  getOpeningBalance,
  getPdfPasswordStatus,
  listAccounts,
  putOpeningBalance,
  updateAccount,
  type AccountCreateBody,
  type AccountPatch,
  type OpeningBalanceBody,
} from "./accounts";

vi.mock("./client", () => ({ request: vi.fn() }));

const requestMock = vi.mocked(request);

describe("accounts API", () => {
  beforeEach(() => {
    requestMock.mockReset();
  });

  it("lists accounts with a GET to /accounts and returns the data", async () => {
    const accounts = [{ id: "a1", name: "HDFC Savings" }];
    requestMock.mockResolvedValue({ data: accounts, meta: null });

    const result = await listAccounts();

    expect(requestMock).toHaveBeenCalledWith("GET", "/accounts");
    expect(result).toBe(accounts);
  });

  it("creates an account with a POST to /accounts and sends the body unchanged", async () => {
    const body: AccountCreateBody = { name: "Card", account_subtype: "CREDIT_CARD", credit_limit_minor: 5000000 };
    requestMock.mockResolvedValue({ data: { id: "a2", ...body }, meta: null });

    const created = await createAccount(body, "key-1");

    expect(requestMock).toHaveBeenCalledWith("POST", "/accounts", { body, idempotencyKey: "key-1" });
    expect(created).toEqual({ id: "a2", ...body });
  });

  it("updates an account with a PATCH that carries the version in If-Match", async () => {
    const patch: AccountPatch = { name: "Main Savings", institution: null };
    requestMock.mockResolvedValue({ data: { id: "a 1", name: "Main Savings" }, meta: null });

    const updated = await updateAccount("a 1", 4, patch);

    expect(requestMock).toHaveBeenCalledWith("PATCH", "/accounts/a%201", {
      body: patch,
      headers: { "If-Match": "4" },
    });
    expect(updated).toEqual({ id: "a 1", name: "Main Savings" });
  });

  it("reads and forgets the saved PDF password of an encoded account id", async () => {
    requestMock.mockResolvedValueOnce({ data: { saved: true }, meta: null });
    requestMock.mockResolvedValueOnce({ data: { saved: false }, meta: null });

    expect(await getPdfPasswordStatus("a 1")).toEqual({ saved: true });
    expect(await forgetPdfPassword("a 1")).toEqual({ saved: false });
    expect(requestMock.mock.calls).toEqual([
      ["GET", "/accounts/a%201/pdf-password"],
      ["DELETE", "/accounts/a%201/pdf-password"],
    ]);
  });

  it("sends the account type and last four digits in the PATCH body", async () => {
    const patch: AccountPatch = { account_subtype: "BANK_CURRENT", account_last4: "1234" };
    requestMock.mockResolvedValue({ data: { id: "a1" }, meta: null });

    await updateAccount("a1", 2, patch);

    expect(requestMock).toHaveBeenCalledWith("PATCH", "/accounts/a1", {
      body: { account_subtype: "BANK_CURRENT", account_last4: "1234" },
      headers: { "If-Match": "2" },
    });
  });

  it("reads the opening balance with a GET to the opening-balance path", async () => {
    const reply = { opening_balance_minor: 150000, opening_date: "2026-04-01", editable: true };
    requestMock.mockResolvedValue({ data: reply, meta: null });

    const result = await getOpeningBalance("a 1");

    expect(requestMock).toHaveBeenCalledWith("GET", "/accounts/a%201/opening-balance");
    expect(result).toEqual(reply);
  });

  it("puts the opening balance with If-Match and the idempotency key", async () => {
    const body: OpeningBalanceBody = { opening_balance_minor: 0, opening_date: null };
    const account = { id: "a1", version: 5 };
    requestMock.mockResolvedValue({ data: account, meta: null });

    const updated = await putOpeningBalance("a 1", 4, body, "key-2");

    expect(requestMock).toHaveBeenCalledWith("PUT", "/accounts/a%201/opening-balance", {
      body,
      headers: { "If-Match": "4" },
      idempotencyKey: "key-2",
    });
    expect(updated).toBe(account);
  });
});
