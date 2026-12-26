import { describe, expect, it } from "vitest";
import { ApiError } from "../../api/client";
import { uploadFailure } from "./uploadErrors";

function refused(status: number, code: string, message: string): string {
  return uploadFailure(new ApiError(status, code, message)).message;
}

describe("uploadFailure for the PDF reader", () => {
  it("asks to try again when the reader is busy, without blaming the file", () => {
    const message = refused(503, "PDF_READER_BUSY", "PDF_READER_BUSY: too many files are being read");

    expect(message).toBe("FinSight is still reading other statements. Wait a minute, then upload this one again.");
  });

  it("offers another try or the CSV when reading takes too long", () => {
    const message = refused(422, "PDF_READ_TIMEOUT", "PDF_READ_TIMEOUT: the file took too long to read");

    expect(message).toBe(
      "This PDF took too long to read, so nothing was imported. Try once more, or upload the CSV from your bank instead.",
    );
  });

  it("explains a file that could not be read safely", () => {
    const message = refused(422, "PDF_READER_FAILED", "PDF_READER_FAILED: the file could not be read safely");

    expect(message).toContain("nothing was imported (the file could not be read safely)");
  });

  it("says a scan could not be read and offers a sharper scan or the CSV", () => {
    const message = refused(422, "PDF_SCAN_UNREADABLE", "PDF_SCAN_UNREADABLE: no readable rows");

    expect(message).toBe(
      "This scan could not be read. Check that it is a sharp, upright SBI, HDFC, ICICI or Axis account statement, or upload the CSV from your bank instead.",
    );
  });

  it("says a scan's amounts do not add up and that nothing was imported", () => {
    const message = refused(422, "PDF_SCAN_MISMATCH", "PDF_SCAN_MISMATCH: balance check failed");

    expect(message).toBe(
      "Some amounts in this scan do not add up with the running balance, so nothing was imported. Scan it again more sharply, or upload the CSV from your bank instead.",
    );
  });

  it("says a scan can have at most 10 pages", () => {
    const message = refused(422, "PDF_SCAN_TOO_LONG", "PDF_SCAN_TOO_LONG: 14 pages");

    expect(message).toBe(
      "A scanned statement can have at most 10 pages. Split it into shorter files, or upload the CSV from your bank instead.",
    );
  });
});

describe("uploadFailure for the statement's account", () => {
  it.each([
    ["ACCOUNT_REQUIRED", "Choose the account this statement belongs to."],
    [
      "ACCOUNT_NOT_RECOGNISED",
      "The account number in this statement could not be read. Add the account yourself, then upload the statement to it.",
    ],
    [
      "ACCOUNT_NUMBER_MISMATCH",
      "This statement belongs to a different account number than the account you chose. Choose the right account, or New account from this statement. If another account got this number by mistake, close it first.",
    ],
    [
      "ACCOUNT_CHOOSE",
      "This statement may belong to an account you already have. Choose that account, or reopen it first if it is closed. If it is a different one, add it first, then choose it.",
    ],
    ["ACCOUNT_INACTIVE","This statement belongs to an account you closed. Reopen the account, then upload it again."],
  ])("shows the known message for %s", (code, message) => {
    expect(refused(422, code, `${code}: detail`)).toBe(message);
  });
});
