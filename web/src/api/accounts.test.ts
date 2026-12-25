import { beforeEach, describe, expect, it, vi } from "vitest";
import { request } from "./client";
import {
  createAccount,
  forgetPdfPassword,
  getPdfPasswordStatus,
  listAccounts,
  updateAccount,
  type AccountCreateBody,
  type AccountPatch,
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
});
