import { beforeEach, describe, expect, it, vi } from "vitest";
import { request } from "../../api/client";
import {
  createTransaction,
  getRefundSummary,
  getTransactionStatement,
  listTransactions,
  patchTransaction,
  reverseTransaction,
} from "../../api/transactions";
import { makeTransaction } from "./testFixtures";

vi.mock("../../api/client", () => ({ request: vi.fn() }));

const requestMock = vi.mocked(request);

describe("transactions api wrappers", () => {
  beforeEach(() => {
    requestMock.mockReset();
  });

  it("reads the statement a transaction came from, or null", async () => {
    const statement = {
      id: "st-1",
      original_filename: "may.pdf",
      statement_start_date: "2026-05-01",
      statement_end_date: "2026-05-31",
    };
    requestMock.mockResolvedValueOnce({ data: { statement }, meta: null });
    requestMock.mockResolvedValueOnce({ data: { statement: null }, meta: null });

    expect(await getTransactionStatement("tx 1")).toEqual(statement);
    expect(await getTransactionStatement("tx-2")).toBeNull();
    expect(requestMock).toHaveBeenNthCalledWith(1, "GET", "/transactions/tx%201/statement");
  });

  it("builds the list query and reads next_cursor from meta", async () => {
    requestMock.mockResolvedValue({ data: [makeTransaction()], meta: { next_cursor: "c2" } });

    const page = await listTransactions({ q: "swi", accountId: "acc-1", needsReview: true, cursor: "c1" });

    expect(requestMock).toHaveBeenCalledWith(
      "GET",
      "/transactions?q=swi&account_id=acc-1&review_status=PENDING_REVIEW&cursor=c1",
    );
    expect(page.nextCursor).toBe("c2");
    expect(page.items).toHaveLength(1);
  });

  it("sends If-Match with the row version on PATCH", async () => {
    requestMock.mockResolvedValue({ data: makeTransaction({ version: 4 }), meta: null });

    await patchTransaction("tx-1", 3, { notes: "Team lunch" });

    expect(requestMock).toHaveBeenCalledWith("PATCH", "/transactions/tx-1", {
      body: { notes: "Team lunch" },
      headers: { "If-Match": "3" },
    });
  });

  it("posts creates with the caller-supplied idempotency key", async () => {
    requestMock.mockResolvedValue({ data: makeTransaction(), meta: null });
    const body = { kind: "income" as const, amount_minor: 100, transaction_date: "2026-11-12", account_id: "a", category_id: "c" };

    await createTransaction(body, "key-1");

    expect(requestMock).toHaveBeenCalledWith("POST", "/transactions", { body, idempotencyKey: "key-1" });
  });

  it("posts reversals with the caller-supplied idempotency key", async () => {
    requestMock.mockResolvedValue({ data: makeTransaction(), meta: null });

    await reverseTransaction("tx-1", "key-2");

    expect(requestMock).toHaveBeenCalledWith("POST", "/transactions/tx-1/reverse", { idempotencyKey: "key-2" });
  });

  it("reads what has been refunded and what can still be refunded", async () => {
    requestMock.mockResolvedValue({ data: { refunded_minor: 10000, refundable_minor: 35000 }, meta: null });

    expect(await getRefundSummary("tx 1")).toEqual({ refunded_minor: 10000, refundable_minor: 35000 });
    expect(requestMock).toHaveBeenCalledWith("GET", "/transactions/tx%201/refunds");
  });

  it("posts a refund with the caller-supplied idempotency key", async () => {
    requestMock.mockResolvedValue({ data: makeTransaction(), meta: null });
    const body = {
      kind: "refund" as const,
      amount_minor: 45000,
      transaction_date: "2026-11-13",
      account_id: "acc-1",
      original_transaction_id: "tx-1",
      is_provisional: false,
    };

    await createTransaction(body, "key-3");

    expect(requestMock).toHaveBeenCalledWith("POST", "/transactions", { body, idempotencyKey: "key-3" });
  });
});
