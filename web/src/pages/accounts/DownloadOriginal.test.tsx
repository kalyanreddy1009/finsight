import { render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { beforeEach, describe, expect, it, vi } from "vitest";
import { ApiError } from "../../api/client";
import { downloadStatementOriginal } from "../../api/statements";
import { saveBlob } from "../../lib/download";
import { DownloadOriginal } from "./DownloadOriginal";

vi.mock("../../api/statements", () => ({ downloadStatementOriginal: vi.fn() }));
vi.mock("../../lib/download", () => ({ saveBlob: vi.fn() }));

const download = vi.mocked(downloadStatementOriginal);
const save = vi.mocked(saveBlob);
const statement = { id: "st-1", statement_kind: "CSV" as const };
const file = { blob: new Blob(["x"]), filename: "statement-2026-05-01-2026-05-31.csv" };
const GONE = "The original file is no longer available.";

const button = () => screen.getByRole("button");

describe("DownloadOriginal", () => {
  beforeEach(() => {
    download.mockReset();
    save.mockReset();
  });

  it("saves the file the server sends", async () => {
    const user = userEvent.setup();
    download.mockResolvedValue(file);
    render(<DownloadOriginal statement={statement} />);

    await user.click(screen.getByRole("button", { name: "Download original" }));

    await waitFor(() => expect(save).toHaveBeenCalledWith(file.blob, file.filename));
    expect(download).toHaveBeenCalledWith(statement);
    expect(screen.queryByRole("alert")).toBeNull();
  });

  it("is busy while preparing and ignores repeated presses", async () => {
    const user = userEvent.setup();
    download.mockReturnValue(new Promise(() => {}));
    render(<DownloadOriginal statement={statement} />);

    await user.click(button());
    await user.click(button());

    expect(button().textContent).toBe("Preparing…");
    expect(button().getAttribute("aria-disabled")).toBe("true");
    expect(download).toHaveBeenCalledTimes(1);
  });

  it.each([
    [404, "DOCUMENT_UNAVAILABLE"],
    [503, "STORAGE_NOT_CONFIGURED"],
  ])("shows the server message for %i %s", async (status, code) => {
    const user = userEvent.setup();
    download.mockRejectedValue(new ApiError(status, code, GONE));
    render(<DownloadOriginal statement={statement} />);

    await user.click(button());

    expect((await screen.findByRole("alert")).textContent).toBe(GONE);
    expect(save).not.toHaveBeenCalled();
  });

  it("shows its own message for any other failure and can be tried again", async () => {
    const user = userEvent.setup();
    download.mockRejectedValueOnce(new ApiError(500, "INTERNAL_ERROR", "An unexpected error occurred."));
    download.mockResolvedValue(file);
    render(<DownloadOriginal statement={statement} />);

    await user.click(button());
    expect((await screen.findByRole("alert")).textContent).toBe(
      "Could not download the file. Check your connection and try again.",
    );

    await user.click(button());

    await waitFor(() => expect(save).toHaveBeenCalledTimes(1));
    expect(screen.queryByRole("alert")).toBeNull();
  });

  it("saves nothing when the page is left before the file arrives", async () => {
    const user = userEvent.setup();
    let finish: (value: typeof file) => void = () => {};
    download.mockReturnValue(
      new Promise((resolve) => {
        finish = resolve;
      }),
    );
    const view = render(<DownloadOriginal statement={statement} />);

    await user.click(button());
    view.unmount();
    finish(file);
    await Promise.resolve();

    expect(save).not.toHaveBeenCalled();
  });
});
