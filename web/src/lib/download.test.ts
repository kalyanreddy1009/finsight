import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { saveBlob } from "./download";

const originalCreate = URL.createObjectURL;
const originalRevoke = URL.revokeObjectURL;

beforeEach(() => {
  vi.useFakeTimers();
  URL.createObjectURL = vi.fn(() => "blob:tax-summary");
  URL.revokeObjectURL = vi.fn();
});

afterEach(() => {
  vi.useRealTimers();
  vi.restoreAllMocks();
  URL.createObjectURL = originalCreate;
  URL.revokeObjectURL = originalRevoke;
});

describe("saveBlob", () => {
  it("clicks a temporary download link, removes it, and revokes the URL later", () => {
    const clicked: { href: string; download: string; connected: boolean }[] = [];
    vi.spyOn(HTMLAnchorElement.prototype, "click").mockImplementation(function (this: HTMLAnchorElement) {
      clicked.push({ href: this.href, download: this.download, connected: this.isConnected });
    });

    saveBlob(new Blob(["a,b\n"]), "finsight-tax-FY2026-27.csv");

    expect(clicked).toEqual([
      { href: "blob:tax-summary", download: "finsight-tax-FY2026-27.csv", connected: true },
    ]);
    expect(document.querySelectorAll("a[download]")).toHaveLength(0);
    expect(URL.revokeObjectURL).not.toHaveBeenCalled();

    vi.runOnlyPendingTimers();

    expect(URL.revokeObjectURL).toHaveBeenCalledWith("blob:tax-summary");
  });
});
