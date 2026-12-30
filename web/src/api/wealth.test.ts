import { beforeEach, describe, expect, it, vi } from "vitest";
import { request } from "./client";
import {
  addCashflow,
  createHolding,
  deleteCashflow,
  deleteHolding,
  getPortfolio,
  listCashflows,
  matchBalance,
  updateHolding,
  type CashflowBody,
  type HoldingBody,
} from "./wealth";

vi.mock("./client", async (importOriginal) => ({
  ...(await importOriginal<typeof import("./client")>()),
  request: vi.fn(),
}));

const requestMock = vi.mocked(request);

const body: HoldingBody = { account_id: "a1", instrument_name: "Deposit", asset_class: "FD", cost_basis_minor: 100, valuation_date: "2026-12-01", current_value_minor: 100 };
const flow: CashflowBody = { flow_date: "2026-01-01", kind: "BUY", amount_minor: 100, units_micro: 0 };

describe("wealth API", () => {
  beforeEach(() => {
    requestMock.mockReset();
    requestMock.mockResolvedValue({ data: {}, meta: null });
  });

  it("reads the portfolio", async () => {
    requestMock.mockResolvedValue({ data: { total_value_minor: 5 }, meta: null });
    await expect(getPortfolio()).resolves.toEqual({ total_value_minor: 5 });
    expect(requestMock).toHaveBeenCalledWith("GET", "/wealth/portfolio");
  });

  it("refuses figures too large to hold exactly", async () => {
    requestMock.mockResolvedValue({ data: { holdings: [{ units_micro: 2 ** 53 }] }, meta: null });
    await expect(getPortfolio()).rejects.toMatchObject({ code: "UNSAFE_NUMBER" });
  });

  it("creates a holding with the caller's idempotency key", async () => {
    await createHolding(body, "key-1");
    expect(requestMock).toHaveBeenCalledWith("POST", "/wealth/holdings", { body, idempotencyKey: "key-1" });
  });

  it("updates and deletes a holding with If-Match", async () => {
    await updateHolding("h 1", 3, { folio_number: null });
    await deleteHolding("h 1", 4);
    expect(requestMock).toHaveBeenNthCalledWith(1, "PATCH", "/wealth/holdings/h%201", { body: { folio_number: null }, headers: { "If-Match": "3" } });
    expect(requestMock).toHaveBeenNthCalledWith(2, "DELETE", "/wealth/holdings/h%201", { headers: { "If-Match": "4" } });
  });

  it("reads the holding version beside the cash flows", async () => {
    requestMock.mockResolvedValue({ data: [], meta: { holding_version: 7 } });
    await expect(listCashflows("h1")).resolves.toEqual({ flows: [], holdingVersion: 7 });
  });

  it("refuses a cash flow reply without a holding version", async () => {
    requestMock.mockResolvedValue({ data: [], meta: null });
    await expect(listCashflows("h1")).rejects.toMatchObject({ code: "INVALID_RESPONSE" });
  });

  it("adds and deletes a flow and returns the new version", async () => {
    requestMock.mockResolvedValueOnce({ data: { id: "f1" }, meta: { holding_version: 2 } });
    await expect(addCashflow("h1", flow, "key-2")).resolves.toEqual({ flow: { id: "f1" }, holdingVersion: 2 });
    requestMock.mockResolvedValueOnce({ data: { deleted: true, holding_version: 3 }, meta: null });
    await expect(deleteCashflow("h1", "f1", 2)).resolves.toBe(3);
    expect(requestMock).toHaveBeenNthCalledWith(1, "POST", "/wealth/holdings/h1/cashflows", { body: flow, idempotencyKey: "key-2" });
    expect(requestMock).toHaveBeenNthCalledWith(2, "DELETE", "/wealth/holdings/h1/cashflows/f1", { headers: { "If-Match": "2" } });
  });

  it("matches the balance with the expected value", async () => {
    await matchBalance("a1", 900, "key-3");
    expect(requestMock).toHaveBeenCalledWith("POST", "/wealth/accounts/a1/match-balance", { body: { expected_value_minor: 900 }, idempotencyKey: "key-3" });
  });
});
