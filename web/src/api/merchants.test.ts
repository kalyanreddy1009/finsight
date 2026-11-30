import { beforeEach, describe, expect, it, vi } from "vitest";
import { request } from "./client";
import { linkMerchantAlias, listMerchantReview, listMerchants } from "./merchants";

vi.mock("./client", () => ({ request: vi.fn() }));

const requestMock = vi.mocked(request);

describe("merchants api", () => {
  beforeEach(() => {
    requestMock.mockReset();
  });

  it("lists merchants for the name picker", async () => {
    const merchants = [{ id: "m1", name: "Swiggy", alias_count: 2, transaction_count: 14 }];
    requestMock.mockResolvedValue({ data: merchants, meta: null });

    const result = await listMerchants();

    expect(requestMock).toHaveBeenCalledWith("GET", "/merchants");
    expect(result).toEqual(merchants);
  });

  it("requests the review list with the limit parameter only", async () => {
    requestMock.mockResolvedValue({ data: [], meta: null });

    await listMerchantReview(50);

    expect(requestMock).toHaveBeenCalledWith("GET", "/merchants/review?limit=50");
  });

  it("returns the review rows from the envelope data", async () => {
    const rows = [
      {
        descriptor_key: "BUNDL TECHNOLOGIES",
        sample_description: "BUNDL TECHNOLOGIES PVT",
        transaction_count: 3,
        total_minor: 45700,
        last_seen: "2026-11-02",
        suggestion: { merchant_id: "m1", merchant_name: "Swiggy", confidence_pct: 82 },
      },
    ];
    requestMock.mockResolvedValue({ data: rows, meta: null });

    expect(await listMerchantReview(50)).toEqual(rows);
  });

  it("posts the descriptor and merchant name to link an alias", async () => {
    const link = { merchant_id: "m1", merchant_name: "Swiggy", updated_transactions: 3 };
    requestMock.mockResolvedValue({ data: link, meta: null });
    const body = { descriptor_key: "BUNDL TECHNOLOGIES", merchant_name: "Swiggy" };

    const result = await linkMerchantAlias(body);

    expect(requestMock).toHaveBeenCalledWith("POST", "/merchants/aliases", { body });
    expect(result).toEqual(link);
  });
});
