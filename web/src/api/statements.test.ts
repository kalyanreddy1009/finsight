import { beforeEach, describe, expect, it, vi } from "vitest";
import { request, requestFile } from "./client";
import {
  commitStatement,
  discardStatement,
  downloadStatementOriginal,
  fetchPrintedRow,
  getStatementReview,
  listStatements,
  patchStatementRow,
  uploadStatement,
} from "./statements";

vi.mock("./client", () => ({ request: vi.fn(), requestFile: vi.fn() }));

const requestMock = vi.mocked(request);
const requestFileMock = vi.mocked(requestFile);

describe("statements API", () => {
  beforeEach(() => {
    requestMock.mockReset();
    requestMock.mockResolvedValue({ data: {}, meta: null });
  });

  it("downloads the original file under the server's name, or a fixed name by kind", async () => {
    const blob = new Blob(["x"]);
    requestFileMock.mockResolvedValueOnce({ blob, filename: "statement-2026-05-01-2026-05-31.pdf" });
    requestFileMock.mockResolvedValue({ blob, filename: null });

    const named = await downloadStatementOriginal({ id: "st 1", statement_kind: "BANK_PDF" });
    const csv = await downloadStatementOriginal({ id: "st-2", statement_kind: "CSV" });
    const pdf = await downloadStatementOriginal({ id: "st-3", statement_kind: "CARD_PDF" });

    expect(requestFileMock).toHaveBeenNthCalledWith(1, "/statements/st%201/document");
    expect(named).toEqual({ blob, filename: "statement-2026-05-01-2026-05-31.pdf" });
    expect(csv.filename).toBe("statement.csv");
    expect(pdf.filename).toBe("statement.pdf");
  });

  it("lists all statements, or only one account's when an account id is given", async () => {
    await listStatements();
    await listStatements("acc 1");

    expect(requestMock).toHaveBeenNthCalledWith(1, "GET", "/statements");
    expect(requestMock).toHaveBeenNthCalledWith(2, "GET", "/statements?account_id=acc%201");
  });

  it("uploads a CSV as multipart form data with the account and kind fields", async () => {
    const file = new File(["date,amount"], "may.csv", { type: "text/csv" });

    await uploadStatement(file, "acc-1", "CSV");

    const [method, path, options] = requestMock.mock.calls[0] ?? [];
    expect(method).toBe("POST");
    expect(path).toBe("/statements/upload");
    const form = options?.body as FormData;
    expect(form).toBeInstanceOf(FormData);
    expect(form.get("account_id")).toBe("acc-1");
    expect(form.get("statement_kind")).toBe("CSV");
    expect((form.get("file") as File).name).toBe("may.csv");
  });

  it("sends the PDF password exactly as typed, and remember only when chosen", async () => {
    const file = new File(["%PDF-1.7"], "may.pdf", { type: "application/pdf" });

    await uploadStatement(file, "acc-1", "BANK_PDF", { password: " päss " });
    await uploadStatement(file, "acc-1", "BANK_PDF", { password: "x", remember: true });

    const [typed, remembered] = requestMock.mock.calls.map((call) => call[2]?.body as FormData);
    expect(typed?.get("pdf_password")).toBe(" päss ");
    expect(typed?.has("remember_pdf_password")).toBe(false);
    expect(remembered?.get("remember_pdf_password")).toBe("true");
    expect(requestMock.mock.calls.every((call) => call[1] === "/statements/upload")).toBe(true);
  });

  it("sends no password fields when none was typed", async () => {
    const file = new File(["%PDF-1.7"], "may.pdf", { type: "application/pdf" });

    await uploadStatement(file, "acc-1", "BANK_PDF");

    const form = requestMock.mock.calls[0]?.[2]?.body as FormData;
    expect(form.has("pdf_password")).toBe(false);
    expect(form.has("remember_pdf_password")).toBe(false);
  });

  it("gets the review for an encoded statement id", async () => {
    await getStatementReview("st/1");

    expect(requestMock).toHaveBeenCalledWith("GET", "/statements/st%2F1/review");
  });

  it("patches a row with the given body", async () => {
    await patchStatementRow("row-3", { suggested_category_id: "cat-food" });

    expect(requestMock).toHaveBeenCalledWith("PATCH", "/statements/rows/row-3", {
      body: { suggested_category_id: "cat-food" },
    });
  });

  it("commits a statement as an idempotent POST", async () => {
    await commitStatement("st-1");

    expect(requestMock).toHaveBeenCalledWith("POST", "/statements/st-1/commit", { idempotent: true });
  });
});

describe("discardStatement", () => {
  beforeEach(() => {
    requestMock.mockReset();
    requestMock.mockResolvedValue({ data: {}, meta: null });
  });

  it("deletes the statement by its encoded id", async () => {
    await discardStatement("st 1");

    expect(requestMock).toHaveBeenCalledWith("DELETE", "/statements/st%201");
  });

  it("fetches the printed row picture for one import error as a file", async () => {
    const blob = new Blob(["png"], { type: "image/png" });
    requestFileMock.mockResolvedValueOnce({ blob, filename: null });

    const picture = await fetchPrintedRow("st 1", "err/1");

    expect(requestFileMock).toHaveBeenCalledWith("/statements/st%201/import-errors/err%2F1/picture");
    expect(picture).toBe(blob);
  });
});
