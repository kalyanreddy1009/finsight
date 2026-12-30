import { render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { beforeEach, describe, expect, it, vi } from "vitest";
import { ApiError } from "../../api/client";
import { fetchPrintedRow, type StatementImportError } from "../../api/statements";
import { ReconciliationWarning } from "./ReconciliationWarning";
import { PrintedRow } from "./PrintedRow";

vi.mock("../../api/statements", () => ({ fetchPrintedRow: vi.fn() }));

const fetchPicture = vi.mocked(fetchPrintedRow);
const LOCATION = "Page 2, statement row 38";
const ACCESSIBLE_NAME = `Show the row in the PDF: ${LOCATION}`;
const LOCKED = "This PDF is locked and its password is not saved, so the row cannot be shown. Download the original to check it.";
const WRONG_PASSWORD =
  "The saved password does not open this PDF, so the row cannot be shown. Download the original to check it.";
const BUSY = "Other statements are being read. Try again in a minute.";
const NOT_FOUND = "The row could not be found in the PDF. Download the original to check it.";
const GENERIC = "Could not load the picture. Check your connection and try again.";

function importErrorFixture(overrides: Partial<StatementImportError> = {}): StatementImportError {
  return {
    id: "e1",
    page_number: 2,
    row_index: 37,
    raw_row_text: null,
    error_code: "BALANCE_MISMATCH",
    error_message: "Balance mismatch",
    expected_running_balance_minor: 100000,
    actual_running_balance_minor: 101500,
    ...overrides,
  };
}

function renderRow(errorId = "e1") {
  return render(<PrintedRow statementId="st-1" error={importErrorFixture({ id: errorId })} location={LOCATION} />);
}

function warningFor(
  statementKind: "BANK_PDF" | "CSV",
  importErrors: StatementImportError[],
) {
  return (
    <ReconciliationWarning
      statement={{ id: "st-1", statement_kind: statementKind }}
      difference={null}
      importErrors={importErrors}
    />
  );
}

// A fetch the test resolves or rejects by hand, to hold the picture in its loading state.
function deferredPicture() {
  let resolve: (blob: Blob) => void = () => {};
  let reject: (error: unknown) => void = () => {};
  fetchPicture.mockReturnValueOnce(
    new Promise<Blob>((res, rej) => {
      resolve = res;
      reject = rej;
    }),
  );
  return { resolve, reject };
}

describe("PrintedRow", () => {
  let createObjectURL: ReturnType<typeof vi.fn>;
  let revokeObjectURL: ReturnType<typeof vi.fn>;

  beforeEach(() => {
    fetchPicture.mockReset();
    createObjectURL = vi.fn(() => "blob:picture-1");
    revokeObjectURL = vi.fn();
    Object.defineProperty(URL, "createObjectURL", { value: createObjectURL, configurable: true, writable: true });
    Object.defineProperty(URL, "revokeObjectURL", { value: revokeObjectURL, configurable: true, writable: true });
  });

  it("does not fetch the picture until the button is pressed", () => {
    renderRow();

    expect(fetchPicture).not.toHaveBeenCalled();
  });

  it("loads the row once on press and shows the picture with its alt text", async () => {
    const user = userEvent.setup();
    fetchPicture.mockResolvedValue(new Blob(["png"], { type: "image/png" }));
    renderRow();

    await user.click(screen.getByRole("button", { name: ACCESSIBLE_NAME }));

    await waitFor(() => expect(screen.getByRole("img", { name: `${LOCATION}, as printed in the PDF` })).not.toBeNull());
    expect(fetchPicture).toHaveBeenCalledTimes(1);
    expect(fetchPicture).toHaveBeenCalledWith("st-1", "e1");
    expect(screen.getByRole("img").getAttribute("src")).toBe("blob:picture-1");
    expect(screen.getByRole("region", { name: `Printed row: ${LOCATION}` })).not.toBeNull();
  });

  it("hides the picture and shows it again without a second fetch", async () => {
    const user = userEvent.setup();
    fetchPicture.mockResolvedValue(new Blob(["png"], { type: "image/png" }));
    renderRow();

    await user.click(screen.getByRole("button", { name: ACCESSIBLE_NAME }));
    await screen.findByRole("img");
    await user.click(screen.getByRole("button", { name: `Hide the picture: ${LOCATION}` }));

    expect(screen.queryByRole("img")).toBeNull();
    expect(screen.getByRole("button").getAttribute("aria-expanded")).toBe("false");

    await user.click(screen.getByRole("button", { name: ACCESSIBLE_NAME }));

    expect(screen.getByRole("img")).not.toBeNull();
    expect(fetchPicture).toHaveBeenCalledTimes(1);
  });

  it("keeps focus on the same button when the picture is hidden and shown", async () => {
    const user = userEvent.setup();
    fetchPicture.mockResolvedValue(new Blob(["png"], { type: "image/png" }));
    renderRow();

    await user.click(screen.getByRole("button", { name: ACCESSIBLE_NAME }));
    await screen.findByRole("img");
    const button = screen.getByRole("button", { name: `Hide the picture: ${LOCATION}` });
    expect(document.activeElement).toBe(button);
    expect(button.getAttribute("aria-expanded")).toBe("true");

    await user.click(button);

    expect(document.activeElement).toBe(button);
  });

  it("ignores a second press while the picture is loading", async () => {
    const user = userEvent.setup();
    const pending = deferredPicture();
    renderRow();

    await user.click(screen.getByRole("button", { name: ACCESSIBLE_NAME }));
    await user.click(screen.getByRole("button", { name: `Loading…: ${LOCATION}` }));
    pending.resolve(new Blob(["png"], { type: "image/png" }));

    await screen.findByRole("img");
    expect(fetchPicture).toHaveBeenCalledTimes(1);
  });

  it("announces loading and marks the button busy", async () => {
    const user = userEvent.setup();
    deferredPicture();
    renderRow();

    await user.click(screen.getByRole("button", { name: ACCESSIBLE_NAME }));

    const button = screen.getByRole("button", { name: `Loading…: ${LOCATION}` });
    expect(button.textContent).toBe("Loading…");
    expect(button.getAttribute("aria-disabled")).toBe("true");
    expect(screen.getByRole("status").textContent).toBe("Loading the row from the PDF");
  });

  it.each([
    ["PDF_PASSWORD_REQUIRED", LOCKED],
    ["PDF_SAVED_PASSWORD_WRONG", WRONG_PASSWORD],
    ["PDF_READER_BUSY", BUSY],
    ["PDF_ROW_NOT_FOUND", NOT_FOUND],
    ["PICTURE_UNAVAILABLE", NOT_FOUND],
    ["PDF_UNREADABLE", NOT_FOUND],
    ["PDF_READ_TIMEOUT", NOT_FOUND],
    ["NO_PARSER", NOT_FOUND],
    ["NOT_FOUND", GENERIC],
  ])("shows the message for %s", async (code, message) => {
    const user = userEvent.setup();
    fetchPicture.mockRejectedValue(new ApiError(409, code, "server text"));
    renderRow();

    await user.click(screen.getByRole("button", { name: ACCESSIBLE_NAME }));

    expect(await screen.findByRole("alert")).toBeTruthy();
    expect(screen.getByRole("alert").textContent).toBe(message);
    expect(screen.queryByRole("img")).toBeNull();
  });

  it("shows the server message for DOCUMENT_UNAVAILABLE", async () => {
    const user = userEvent.setup();
    fetchPicture.mockRejectedValue(new ApiError(404, "DOCUMENT_UNAVAILABLE", "The original file is no longer available."));
    renderRow();

    await user.click(screen.getByRole("button", { name: ACCESSIBLE_NAME }));

    expect(await screen.findByRole("alert")).toBeTruthy();
    expect(screen.getByRole("alert").textContent).toBe("The original file is no longer available.");
  });

  it("shows the general message when the picture cannot be displayed", async () => {
    const user = userEvent.setup();
    fetchPicture.mockResolvedValue(new Blob(["bad"], { type: "image/png" }));
    renderRow();

    await user.click(screen.getByRole("button", { name: ACCESSIBLE_NAME }));
    const image = await screen.findByRole("img");
    image.dispatchEvent(new Event("error"));

    expect(await screen.findByRole("alert")).toBeTruthy();
    expect(screen.getByRole("alert").textContent).toBe(GENERIC);
    expect(screen.queryByRole("img")).toBeNull();
    expect(revokeObjectURL).toHaveBeenCalledWith("blob:picture-1");
  });

  it("keeps the button usable after a failure and loads again on retry", async () => {
    const user = userEvent.setup();
    fetchPicture.mockRejectedValueOnce(new ApiError(503, "PDF_READER_BUSY", "busy"));
    fetchPicture.mockResolvedValueOnce(new Blob(["png"], { type: "image/png" }));
    renderRow();

    await user.click(screen.getByRole("button", { name: ACCESSIBLE_NAME }));
    await screen.findByRole("alert");
    await user.click(screen.getByRole("button", { name: ACCESSIBLE_NAME }));

    await screen.findByRole("img");
    expect(screen.queryByRole("alert")).toBeNull();
    expect(fetchPicture).toHaveBeenCalledTimes(2);
  });

  it("revokes the picture URL on unmount", async () => {
    const user = userEvent.setup();
    fetchPicture.mockResolvedValue(new Blob(["png"], { type: "image/png" }));
    const { unmount } = renderRow();

    await user.click(screen.getByRole("button", { name: ACCESSIBLE_NAME }));
    await screen.findByRole("img");
    unmount();

    expect(revokeObjectURL).toHaveBeenCalledWith("blob:picture-1");
  });

  it("never creates a picture URL when unmounted during loading", async () => {
    const user = userEvent.setup();
    const pending = deferredPicture();
    const { unmount } = renderRow();

    await user.click(screen.getByRole("button", { name: ACCESSIBLE_NAME }));
    unmount();
    pending.resolve(new Blob(["png"], { type: "image/png" }));
    await Promise.resolve();

    expect(createObjectURL).not.toHaveBeenCalled();
    expect(revokeObjectURL).not.toHaveBeenCalled();
  });
});

describe("ReconciliationWarning printed row buttons", () => {
  beforeEach(() => {
    fetchPicture.mockReset();
    Object.defineProperty(URL, "createObjectURL", { value: vi.fn(() => "blob:x"), configurable: true, writable: true });
  });

  it("offers the button for a bank PDF error with page, row and balance", () => {
    render(warningFor("BANK_PDF", [importErrorFixture()]));

    expect(screen.getByRole("button", { name: ACCESSIBLE_NAME })).not.toBeNull();
  });

  it.each([
    ["page is missing", { page_number: null }],
    ["row is missing", { row_index: null }],
    ["actual balance is missing", { actual_running_balance_minor: null }],
  ])("does not offer the button when the %s", (_label, overrides) => {
    render(warningFor("BANK_PDF", [importErrorFixture(overrides)]));

    expect(screen.queryByRole("button", { name: /Show the row in the PDF/ })).toBeNull();
  });

  it("does not offer the button for a CSV statement", () => {
    render(warningFor("CSV", [importErrorFixture()]));

    expect(screen.queryByRole("button", { name: /Show the row in the PDF/ })).toBeNull();
  });

  it("gives two errors distinct accessible names", () => {
    render(
      warningFor("BANK_PDF", [
        importErrorFixture({ id: "e1", row_index: 37 }),
        importErrorFixture({ id: "e2", row_index: 38 }),
      ]),
    );

    expect(screen.getByRole("button", { name: "Show the row in the PDF: Page 2, statement row 38" })).not.toBeNull();
    expect(screen.getByRole("button", { name: "Show the row in the PDF: Page 2, statement row 39" })).not.toBeNull();
  });
});
