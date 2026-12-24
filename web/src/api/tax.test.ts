import { describe, expect, it, vi } from "vitest";
import { requestFile } from "./client";
import { downloadTaxSummary } from "./tax";

vi.mock("./client", () => ({ requestFile: vi.fn() }));

describe("tax export api", () => {
  it("downloads the summary of the given year with the server filename", async () => {
    const blob = new Blob(["a,b\n"]);
    vi.mocked(requestFile).mockResolvedValue({ blob, filename: "finsight-tax-FY2025-26.csv" });

    const file = await downloadTaxSummary(2025);

    expect(requestFile).toHaveBeenCalledWith("/tax/summary/2025/export");
    expect(file).toEqual({ blob, filename: "finsight-tax-FY2025-26.csv" });
  });

  it("falls back to a filename built from the year when the server sends none", async () => {
    const blob = new Blob(["a,b\n"]);
    vi.mocked(requestFile).mockResolvedValue({ blob, filename: null });

    const file = await downloadTaxSummary(2026);

    expect(file.filename).toBe("finsight-tax-2026.csv");
  });
});
