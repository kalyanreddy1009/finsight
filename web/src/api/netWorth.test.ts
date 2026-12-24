import { beforeEach, describe, expect, it, vi } from "vitest";
import { request } from "./client";
import { getNetWorthHistory } from "./netWorth";

vi.mock("./client", () => ({ request: vi.fn() }));

const requestMock = vi.mocked(request);

const history = {
  as_of: "2026-11-12",
  points: [{ month: "2026-10", date: "2026-10-31", assets_minor: 1000000, liabilities_minor: -200000, net_worth_minor: 800000 }],
};

describe("net worth API", () => {
  beforeEach(() => {
    requestMock.mockReset();
  });

  it("requests the last 12 months by default with a GET to /net-worth/history", async () => {
    requestMock.mockResolvedValue({ data: history, meta: null });

    const result = await getNetWorthHistory();

    expect(requestMock).toHaveBeenCalledWith("GET", "/net-worth/history?months=12");
    expect(result).toBe(history);
  });

  it("passes a requested month count through", async () => {
    requestMock.mockResolvedValue({ data: history, meta: null });

    await getNetWorthHistory(6);

    expect(requestMock).toHaveBeenCalledWith("GET", "/net-worth/history?months=6");
  });
});
