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
});
