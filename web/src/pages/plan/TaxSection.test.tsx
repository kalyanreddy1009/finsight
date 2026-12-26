import { StrictMode } from "react";
import { act, fireEvent, render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { downloadTaxSummary, getTaxSummary, type TaxSummary } from "../../api/tax";
import { saveBlob } from "../../lib/download";
import { clearLoaderCache } from "../../hooks/loaderCache";
import { TaxSection } from "./TaxSection";
import { moneyText } from "./testMoney";

vi.mock("../../api/tax", () => ({ getTaxSummary: vi.fn(), downloadTaxSummary: vi.fn() }));
vi.mock("../../lib/download", () => ({ saveBlob: vi.fn() }));

const summary: TaxSummary = {
  fy: 2026,
  start_date: "2026-04-01",
  end_date: "2027-03-31",
  total_minor: 4000000,
  sections: [
    { tax_section: "80C", total_minor: 1500000, transaction_count: 3, limit_minor: 1500000 },
    { tax_section: "80D", total_minor: 2500000, transaction_count: 1, limit_minor: null },
    { tax_section: "NONE", total_minor: 0, transaction_count: 0, limit_minor: null },
  ],
};

beforeEach(() => {
  clearLoaderCache();
  vi.resetAllMocks();
  // 13 November 2026 is in FY 2026. Only Date is faked, so user events still run on real timers.
  vi.useFakeTimers({ toFake: ["Date"] });
  vi.setSystemTime(new Date(2026, 10, 13));
});

afterEach(() => {
  vi.useRealTimers();
});

describe("TaxSection", () => {
  it("lists tagged sections with totals, counts and the old regime limit", async () => {
    vi.mocked(getTaxSummary).mockResolvedValue(summary);
    render(<TaxSection />);

    expect(await screen.findByText("80C")).toBeTruthy();
    expect(screen.getByText("1 Apr 2026 to 31 Mar 2027")).toBeTruthy();
    expect(screen.getByText("Total")).toBeTruthy();
    expect(screen.getByText(moneyText("₹40,000.00"))).toBeTruthy();
    expect(screen.getByText("₹15,000.00 of ₹15,000.00")).toBeTruthy();
    expect(screen.getByText("3 transactions · Old regime limit")).toBeTruthy();
    expect(screen.getByRole("progressbar", { name: "80C used" }).getAttribute("aria-valuenow")).toBe("100");
    expect(screen.getByText(moneyText("₹25,000.00"))).toBeTruthy();
    expect(screen.getByText("1 transaction")).toBeTruthy();
    expect(screen.queryByRole("progressbar", { name: "80D used" })).toBeNull();
    expect(screen.queryByText("None")).toBeNull();
    expect(getTaxSummary).toHaveBeenCalledWith(2026);
  });

  it("explains the empty state when nothing is tagged", async () => {
    vi.mocked(getTaxSummary).mockResolvedValue({ ...summary, sections: [], total_minor: 0 });
    render(<TaxSection />);

    expect(await screen.findByText("No tax-tagged transactions in this year. Set a tax section on a transaction to see it here.")).toBeTruthy();
  });

  it("shows an error with a retry", async () => {
    const user = userEvent.setup();
    vi.mocked(getTaxSummary).mockRejectedValueOnce(new Error("offline")).mockResolvedValueOnce(summary);
    render(<TaxSection />);

    expect(await screen.findByText("Could not load your tax summary. Check your connection and try again.")).toBeTruthy();
    await user.click(screen.getByRole("button", { name: "Try again" }));
    expect(await screen.findByText("80C")).toBeTruthy();
  });

  it("refetches with the chosen financial year when the selector changes", async () => {
    const user = userEvent.setup();
    vi.mocked(getTaxSummary).mockResolvedValue(summary);
    render(<TaxSection />);
    await screen.findByText("80C");

    const selector = screen.getByLabelText("Financial year");
    expect(screen.getByRole("option", { name: "FY 2026–27" })).toBeTruthy();
    expect(screen.getByRole("option", { name: "FY 2024–25" })).toBeTruthy();
    await user.selectOptions(selector, "2025");

    expect(getTaxSummary).toHaveBeenLastCalledWith(2025);
  });
});

describe("TaxSection CSV download", () => {
  const file = { blob: new Blob(["a,b\n"]), filename: "finsight-tax-FY2026-27.csv" };

  function deferred<T>() {
    let resolve!: (value: T) => void;
    let reject!: (reason: unknown) => void;
    const promise = new Promise<T>((resolvePromise, rejectPromise) => {
      resolve = resolvePromise;
      reject = rejectPromise;
    });
    return { promise, resolve, reject };
  }

  it("hides the download button for a year with no tagged sections", async () => {
    vi.mocked(getTaxSummary).mockResolvedValue({ ...summary, sections: [], total_minor: 0 });
    render(<TaxSection />);

    await screen.findByText("No tax-tagged transactions in this year. Set a tax section on a transaction to see it here.");

    expect(screen.queryByRole("button", { name: "Download CSV" })).toBeNull();
  });

  it("downloads the selected financial year, not the current one", async () => {
    const user = userEvent.setup();
    vi.mocked(getTaxSummary).mockResolvedValue(summary);
    vi.mocked(downloadTaxSummary).mockResolvedValue(file);
    render(<TaxSection />);
    await user.selectOptions(screen.getByLabelText("Financial year"), "2025");

    await user.click(await screen.findByRole("button", { name: "Download CSV" }));

    expect(downloadTaxSummary).toHaveBeenCalledWith(2025);
    await waitFor(() => expect(saveBlob).toHaveBeenCalledWith(file.blob, file.filename));
  });

  it("sends one request for a double click and shows the busy state", async () => {
    const user = userEvent.setup();
    const pending = deferred<typeof file>();
    vi.mocked(getTaxSummary).mockResolvedValue(summary);
    vi.mocked(downloadTaxSummary).mockReturnValue(pending.promise);
    render(<TaxSection />);
    const button = await screen.findByRole("button", { name: "Download CSV" });

    act(() => {
      fireEvent.click(button);
      fireEvent.click(button);
    });
    await user.click(button);

    expect(downloadTaxSummary).toHaveBeenCalledTimes(1);
    expect(screen.getByRole("status").textContent).toBe("Preparing your tax summary");
    const busy = screen.getByRole("button", { name: "Preparing…" });
    expect(busy.getAttribute("aria-disabled")).toBe("true");
    pending.resolve(file);
    await waitFor(() => expect(saveBlob).toHaveBeenCalledTimes(1));
  });

  it("shows one message when the download fails and clears it on the next attempt", async () => {
    const user = userEvent.setup();
    vi.mocked(getTaxSummary).mockResolvedValue(summary);
    vi.mocked(downloadTaxSummary).mockRejectedValueOnce(new Error("offline")).mockResolvedValueOnce(file);
    render(<TaxSection />);
    await user.click(await screen.findByRole("button", { name: "Download CSV" }));

    const alert = await screen.findByRole("alert");
    expect(alert.textContent).toBe("Could not download your tax summary. Check your connection and try again.");
    await user.click(screen.getByRole("button", { name: "Download CSV" }));

    await waitFor(() => expect(saveBlob).toHaveBeenCalledWith(file.blob, file.filename));
    expect(screen.queryByRole("alert")).toBeNull();
  });

  it("saves nothing when the file arrives after the year changed", async () => {
    const user = userEvent.setup();
    const pending = deferred<typeof file>();
    vi.mocked(getTaxSummary).mockResolvedValue(summary);
    vi.mocked(downloadTaxSummary).mockReturnValue(pending.promise);
    render(<TaxSection />);
    await user.click(await screen.findByRole("button", { name: "Download CSV" }));

    await user.selectOptions(screen.getByLabelText("Financial year"), "2025");
    await act(async () => {
      pending.resolve(file);
    });

    expect(saveBlob).not.toHaveBeenCalled();
  });

  it("saves the file under StrictMode, which runs effects twice", async () => {
    const user = userEvent.setup();
    vi.mocked(getTaxSummary).mockResolvedValue(summary);
    vi.mocked(downloadTaxSummary).mockResolvedValue(file);
    render(
      <StrictMode>
        <TaxSection />
      </StrictMode>,
    );

    await user.click(await screen.findByRole("button", { name: "Download CSV" }));

    await waitFor(() => expect(saveBlob).toHaveBeenCalledTimes(1));
  });

  it("drops a download for the old year when the year changes, with no error shown", async () => {
    const user = userEvent.setup();
    const pending = deferred<typeof file>();
    vi.mocked(getTaxSummary).mockResolvedValue(summary);
    vi.mocked(downloadTaxSummary).mockReturnValue(pending.promise);
    render(<TaxSection />);
    await user.click(await screen.findByRole("button", { name: "Download CSV" }));

    await user.selectOptions(screen.getByLabelText("Financial year"), "2025");
    await act(async () => {
      pending.reject(new Error("offline"));
    });

    expect(screen.queryByRole("alert")).toBeNull();
    expect(saveBlob).not.toHaveBeenCalled();
    expect(await screen.findByRole("button", { name: "Download CSV" })).toBeTruthy();
  });
});
