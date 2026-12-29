import { beforeEach, describe, expect, it, vi } from "vitest";
import { importCas, previewCas } from "./cas";
import { request } from "./client";

vi.mock("./client", async (importOriginal) => ({
  ...(await importOriginal<typeof import("./client")>()),
  request: vi.fn(),
}));

const requestMock = vi.mocked(request);
const file = new File(["%PDF-"], "cas.pdf", { type: "application/pdf" });

function sentForm(call = 0): Record<string, unknown> {
  const body = requestMock.mock.calls[call]?.[2]?.body as FormData;
  return Object.fromEntries(body.entries());
}

describe("CAS API", () => {
  beforeEach(() => {
    requestMock.mockReset();
    requestMock.mockResolvedValue({ data: { schemes: [] }, meta: null });
  });

  it("previews with the file and account, leaving a blank password out", async () => {
    await previewCas("a1", file, "");
    expect(requestMock).toHaveBeenCalledWith("POST", "/wealth/cas/preview", { body: expect.any(FormData) });
    expect(Object.keys(sentForm()).sort()).toEqual(["account_id", "file"]);
    expect(sentForm().account_id).toBe("a1");
  });

  it("imports with the file hash, password and idempotency key", async () => {
    await importCas({ accountId: "a1", file, password: "ABCDE1234F" }, "hash-1", "key-1");
    expect(requestMock).toHaveBeenCalledWith("POST", "/wealth/cas/import", { body: expect.any(FormData), idempotencyKey: "key-1" });
    expect(sentForm()).toMatchObject({ account_id: "a1", file_hash: "hash-1", password: "ABCDE1234F" });
  });

  it("refuses figures too large to hold exactly", async () => {
    requestMock.mockResolvedValue({ data: { schemes: [{ units_micro: 2 ** 53 }] }, meta: null });
    await expect(previewCas("a1", file, "")).rejects.toMatchObject({ code: "UNSAFE_NUMBER" });
  });
});
