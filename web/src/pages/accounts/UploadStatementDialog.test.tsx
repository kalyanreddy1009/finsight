import { act, cleanup, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { MemoryRouter } from "react-router-dom";
import { afterEach, beforeAll, beforeEach, describe, expect, it, vi } from "vitest";
import { forgetPdfPassword, getPdfPasswordStatus } from "../../api/accounts";
import { ApiError } from "../../api/client";
import { uploadStatement } from "../../api/statements";
import type { Account } from "../../api/types";
import { clearLoaderCache } from "../../hooks/loaderCache";
import { UploadStatementDialog } from "./UploadStatementDialog";

vi.mock("../../api/statements", () => ({ uploadStatement: vi.fn() }));
vi.mock("../../api/accounts", () => ({ getPdfPasswordStatus: vi.fn(), forgetPdfPassword: vi.fn() }));

beforeAll(() => {
  if (typeof HTMLDialogElement.prototype.showModal !== "function") {
    HTMLDialogElement.prototype.showModal = function showModal(this: HTMLDialogElement) {
      this.setAttribute("open", "");
    };
  }
});

beforeEach(() => {
  vi.resetAllMocks();
  clearLoaderCache();
  vi.mocked(getPdfPasswordStatus).mockResolvedValue({ saved: false });
});

type UserEvent = ReturnType<typeof userEvent.setup>;

const LOCKED = "This PDF is locked. Enter its password, then upload again.";
const WRONG = "That password does not open this PDF. Check it and try again.";
const SAVED_WRONG = "The saved password does not open this PDF. Enter the right one.";
const HINT = "Banks often explain the password in the email that brought the statement.";
const REMEMBER_HINT = "It is stored encrypted on your FinSight server and used for later statements of this account.";

function account(id: string, name: string, isActive: boolean): Account {
  return {
    id,
    name,
    account_class: "ASSET",
    account_subtype: "BANK_SAVINGS",
    institution: null,
    currency: "INR",
    opening_balance_minor: 0,
    current_balance_minor: 0,
    credit_limit_minor: null,
    billing_day: null,
    due_day: null,
    is_liquid: true,
    is_active: isActive,
    version: 1,
    created_at: "2026-01-01T00:00:00.000Z",
    updated_at: "2026-01-01T00:00:00.000Z",
  } as Account;
}

function renderDialog(): HTMLElement {
  render(
    <MemoryRouter>
      <UploadStatementDialog
        open
        accounts={[account("open", "HDFC Savings", true), account("axis", "Axis Current", true)]}
        onClose={vi.fn()}
        onUploaded={vi.fn()}
      />
    </MemoryRouter>,
  );
  return screen.getByRole("dialog");
}

function pdfFile(name: string): File {
  return new File(["%PDF-1.7"], name, { type: "application/pdf" });
}

async function choosePdf(user: UserEvent, name = "may.pdf"): Promise<HTMLElement> {
  const dialog = renderDialog();
  await user.selectOptions(within(dialog).getByLabelText("Statement type"), "BANK_PDF");
  fireEvent.change(within(dialog).getByLabelText("Statement file (PDF)"), { target: { files: [pdfFile(name)] } });
  return dialog;
}

// Uploads, makes the API refuse with the code, and returns the password field that the refusal reveals.
async function uploadAndFail(user: UserEvent, dialog: HTMLElement, code: string): Promise<HTMLInputElement> {
  vi.mocked(uploadStatement).mockRejectedValueOnce(new ApiError(422, code, code));
  await user.click(within(dialog).getByRole("button", { name: "Upload" }));
  return (await within(dialog).findByLabelText("PDF password")) as HTMLInputElement;
}

function pending(): Promise<never> {
  return new Promise<never>(() => undefined);
}

function passwordBox(dialog: HTMLElement): HTMLInputElement | null {
  return within(dialog).queryByLabelText("PDF password") as HTMLInputElement | null;
}

describe("UploadStatementDialog account picker", () => {
  it("offers only active accounts", () => {
    const accounts = [account("open", "HDFC Savings", true), account("shut", "Old SBI", false)];
    render(
      <MemoryRouter>
        <UploadStatementDialog open accounts={accounts} onClose={vi.fn()} onUploaded={vi.fn()} />
      </MemoryRouter>,
    );
    const picker = screen.getByRole("combobox", { name: "Account" });
    expect(within(picker).getByRole("option", { name: "HDFC Savings" })).toBeTruthy();
    expect(within(picker).queryByRole("option", { name: "Old SBI" })).toBeNull();
  });
});

describe("UploadStatementDialog PDF password", () => {
  it("explains in the statement type hint that a locked PDF can take a password", () => {
    const dialog = renderDialog();
    expect(
      within(dialog).getByText(
        "PDF works for SBI, HDFC, ICICI and Axis account statements, also scanned ones. If the PDF is locked, you can enter its password.",
      ),
    ).toBeTruthy();
  });

  it("hides the password field until the upload says the PDF is locked", async () => {
    const user = userEvent.setup();
    const dialog = await choosePdf(user);
    expect(passwordBox(dialog)).toBeNull();

    vi.mocked(uploadStatement).mockReturnValue(pending());
    await user.click(within(dialog).getByRole("button", { name: "Upload" }));

    expect(passwordBox(dialog)).toBeNull();
  });

  it("asks for a locked PDF's password in the field, focuses it and keeps the notice card empty", async () => {
    const user = userEvent.setup();
    const dialog = await choosePdf(user);

    const field = await uploadAndFail(user, dialog, "PDF_PASSWORD_REQUIRED");

    expect(field.type).toBe("password");
    expect(field.getAttribute("autocomplete")).toBe("off");
    expect(field.getAttribute("autocapitalize")).toBe("none");
    expect(field.getAttribute("spellcheck")).toBe("false");
    expect(field.maxLength).toBe(128);
    expect(within(dialog).getByText(HINT)).toBeTruthy();
    expect(document.activeElement).toBe(field);
    expect(within(dialog).getAllByText(LOCKED)).toHaveLength(1);
    expect(dialog.querySelector(".notice")).toBeNull();
  });

  it("sends the same file again with the password exactly as typed, trailing space included", async () => {
    const user = userEvent.setup();
    const dialog = await choosePdf(user);
    const field = await uploadAndFail(user, dialog, "PDF_PASSWORD_REQUIRED");
    await user.type(field, "pass word ");
    vi.mocked(uploadStatement).mockReturnValueOnce(pending());

    await user.click(within(dialog).getByRole("button", { name: "Upload" }));

    const [sentFile] = vi.mocked(uploadStatement).mock.calls[1] ?? [];
    expect((sentFile as File).name).toBe("may.pdf");
    expect(uploadStatement).toHaveBeenLastCalledWith(expect.any(File), "open", "BANK_PDF", { password: "pass word " });
  });

  it("keeps the typed password on a wrong-password answer and selects it", async () => {
    const user = userEvent.setup();
    const dialog = await choosePdf(user);
    const field = await uploadAndFail(user, dialog, "PDF_PASSWORD_REQUIRED");
    await user.type(field, "old pass");
    vi.mocked(uploadStatement).mockRejectedValueOnce(new ApiError(422, "PDF_PASSWORD_WRONG", "wrong"));

    await user.click(within(dialog).getByRole("button", { name: "Upload" }));

    expect(await within(dialog).findByText(WRONG)).toBeTruthy();
    expect(field.value).toBe("old pass");
    expect(document.activeElement).toBe(field);
    expect(field.selectionStart).toBe(0);
    expect(field.selectionEnd).toBe("old pass".length);
    expect(dialog.querySelector(".notice")).toBeNull();
  });

  it("says the saved password is wrong when the server used the saved one", async () => {
    vi.mocked(getPdfPasswordStatus).mockResolvedValue({ saved: true });
    const user = userEvent.setup();
    const dialog = await choosePdf(user);

    await uploadAndFail(user, dialog, "PDF_SAVED_PASSWORD_WRONG");

    expect(await within(dialog).findByText(SAVED_WRONG)).toBeTruthy();
    expect(within(dialog).getAllByRole("alert").some((node) => node.textContent === SAVED_WRONG)).toBe(true);
  });

  it("asks for a password instead of sending an empty one", async () => {
    const user = userEvent.setup();
    const dialog = await choosePdf(user);
    await uploadAndFail(user, dialog, "PDF_PASSWORD_REQUIRED");

    await user.click(within(dialog).getByRole("button", { name: "Upload" }));

    expect(await within(dialog).findByText("Enter the PDF password.")).toBeTruthy();
    expect(uploadStatement).toHaveBeenCalledTimes(1);
  });

  it("does not send remember unless the box is ticked", async () => {
    const user = userEvent.setup();
    const dialog = await choosePdf(user);
    const field = await uploadAndFail(user, dialog, "PDF_PASSWORD_REQUIRED");
    await user.type(field, "pw");
    vi.mocked(uploadStatement).mockReturnValueOnce(pending());

    await user.click(within(dialog).getByRole("button", { name: "Upload" }));

    const options = vi.mocked(uploadStatement).mock.calls[1]?.[3];
    expect(options?.password).toBe("pw");
    expect(options?.remember).toBeFalsy();
  });

  it("sends remember with the password when the box is ticked", async () => {
    const user = userEvent.setup();
    const dialog = await choosePdf(user);
    const field = await uploadAndFail(user, dialog, "PDF_PASSWORD_REQUIRED");
    await user.type(field, "pw");
    await user.click(within(dialog).getByRole("switch", { name: "Remember this password for HDFC Savings" }));
    expect(within(dialog).getByText(REMEMBER_HINT)).toBeTruthy();
    vi.mocked(uploadStatement).mockReturnValueOnce(pending());

    await user.click(within(dialog).getByRole("button", { name: "Upload" }));

    expect(uploadStatement).toHaveBeenLastCalledWith(expect.any(File), "open", "BANK_PDF", {
      password: "pw",
      remember: true,
    });
  });

  it("toggles the password text with Show password", async () => {
    const user = userEvent.setup();
    const dialog = await choosePdf(user);
    const field = await uploadAndFail(user, dialog, "PDF_PASSWORD_REQUIRED");
    const show = within(dialog).getByRole("switch", { name: "Show password" });

    await user.click(show);
    expect(field.type).toBe("text");
    await user.click(show);
    expect(field.type).toBe("password");
  });

  it.each([
    ["account", async (user: UserEvent, dialog: HTMLElement) => user.selectOptions(within(dialog).getByLabelText("Account"), "axis")],
    [
      "statement type",
      async (user: UserEvent, dialog: HTMLElement) => {
        const kind = within(dialog).getByLabelText("Statement type");
        await user.selectOptions(kind, "CSV");
        await user.selectOptions(kind, "BANK_PDF");
      },
    ],
    [
      "file",
      async (_user: UserEvent, dialog: HTMLElement) =>
        fireEvent.change(within(dialog).getByLabelText("Statement file (PDF)"), {
          target: { files: [pdfFile("other.pdf")] },
        }),
    ],
  ])("forgets the password, ticks and errors when the %s changes", async (_label, change) => {
    const user = userEvent.setup();
    const dialog = await choosePdf(user);
    const field = await uploadAndFail(user, dialog, "PDF_PASSWORD_REQUIRED");
    await user.type(field, "pw");
    await user.click(within(dialog).getByRole("switch", { name: "Show password" }));
    await user.click(within(dialog).getByRole("switch", { name: /^Remember this password for/ }));
    await user.clear(field);
    await user.click(within(dialog).getByRole("button", { name: "Upload" }));
    expect(await within(dialog).findByText("Enter the PDF password.")).toBeTruthy();

    await change(user, dialog);

    expect(passwordBox(dialog)).toBeNull();
    expect(within(dialog).queryByText("Enter the PDF password.")).toBeNull();
    const again = await uploadAndFail(user, dialog, "PDF_PASSWORD_REQUIRED");
    expect(again.value).toBe("");
    expect(again.type).toBe("password");
    expect((within(dialog).getByRole("switch", { name: "Show password" }) as HTMLInputElement).checked).toBe(false);
    expect((within(dialog).getByRole("switch", { name: /^Remember this password for/ }) as HTMLInputElement).checked).toBe(
      false,
    );
  });
});

describe("UploadStatementDialog saved PDF password", () => {
  const FORGET = "Forget the saved PDF password for HDFC Savings";

  it("says a password is saved, with a Forget button", async () => {
    vi.mocked(getPdfPasswordStatus).mockResolvedValue({ saved: true });
    const user = userEvent.setup();
    const dialog = await choosePdf(user);

    expect(await within(dialog).findByText("A PDF password is saved for HDFC Savings. It opens locked statements for you.")).toBeTruthy();
    expect(within(dialog).getByRole("button", { name: FORGET })).toBeTruthy();
    expect(getPdfPasswordStatus).toHaveBeenCalledWith("open");
  });

  it("forgets the saved password and announces it in the status region", async () => {
    vi.mocked(getPdfPasswordStatus).mockResolvedValue({ saved: true });
    vi.mocked(forgetPdfPassword).mockResolvedValue({ saved: false });
    const user = userEvent.setup();
    const dialog = await choosePdf(user);
    await user.click(await within(dialog).findByRole("button", { name: FORGET }));

    await waitFor(() => expect(within(dialog).getByRole("status").textContent).toBe("Saved password forgotten."));
    expect(document.activeElement).toBe(within(dialog).getByRole("status"));
    expect(forgetPdfPassword).toHaveBeenCalledWith("open");
    expect(within(dialog).queryByText("A PDF password is saved for HDFC Savings. It opens locked statements for you.")).toBeNull();
  });

  it("ignores further presses while the forget request runs", async () => {
    vi.mocked(getPdfPasswordStatus).mockResolvedValue({ saved: true });
    vi.mocked(forgetPdfPassword).mockReturnValue(pending());
    const user = userEvent.setup();
    const dialog = await choosePdf(user);
    const button = await within(dialog).findByRole("button", { name: FORGET });

    await user.click(button);
    await user.click(button);

    expect(forgetPdfPassword).toHaveBeenCalledTimes(1);
    expect(button.getAttribute("aria-disabled")).toBe("true");
  });

  it("says so with an alert when forgetting fails", async () => {
    vi.mocked(getPdfPasswordStatus).mockResolvedValue({ saved: true });
    vi.mocked(forgetPdfPassword).mockRejectedValue(new ApiError(500, "INTERNAL", "boom"));
    const user = userEvent.setup();
    const dialog = await choosePdf(user);
    await user.click(await within(dialog).findByRole("button", { name: FORGET }));

    expect((await within(dialog).findByRole("alert")).textContent).toBe("Could not forget the password. Try again.");
    expect(within(dialog).getByRole("button", { name: FORGET })).toBeTruthy();
  });

  it("shows nothing when no password is saved", async () => {
    const user = userEvent.setup();
    const dialog = await choosePdf(user);
    await act(async () => undefined);

    expect(getPdfPasswordStatus).toHaveBeenCalledWith("open");
    expect(within(dialog).queryByText(/A PDF password is saved/)).toBeNull();
    expect(within(dialog).queryByRole("button", { name: FORGET })).toBeNull();
  });

  it("shows nothing and still uploads when the status fails to load", async () => {
    vi.mocked(getPdfPasswordStatus).mockRejectedValue(new ApiError(500, "INTERNAL", "boom"));
    const user = userEvent.setup();
    const dialog = await choosePdf(user);
    await act(async () => undefined);
    expect(within(dialog).queryByRole("alert")).toBeNull();
    expect(within(dialog).queryByText(/A PDF password is saved/)).toBeNull();

    vi.mocked(uploadStatement).mockReturnValueOnce(pending());
    await user.click(within(dialog).getByRole("button", { name: "Upload" }));

    expect(uploadStatement).toHaveBeenCalledTimes(1);
  });
});

describe("UploadStatementDialog reading a scanned PDF", () => {
  const SLOW_TEXT = "Still reading. A scanned statement can take up to 5 minutes. Keep this page open.";

  beforeEach(() => {
    vi.useFakeTimers({ toFake: ["setTimeout", "clearTimeout"] });
  });

  afterEach(() => {
    vi.useRealTimers();
  });

  // Synchronous steps only: user-event does not run under fake timers here.
  function chooseKind(dialog: HTMLElement, value: "CSV" | "BANK_PDF", fileName: string, type: string) {
    fireEvent.change(within(dialog).getByLabelText("Statement type"), { target: { value } });
    const label = value === "CSV" ? "Statement file (CSV)" : "Statement file (PDF)";
    fireEvent.change(within(dialog).getByLabelText(label), { target: { files: [new File(["x"], fileName, { type })] } });
  }

  // The reading status is the caption paragraph; other live regions in the dialog are not this one.
  function slowStatus(dialog: HTMLElement): HTMLElement | null {
    return dialog.querySelector<HTMLElement>('p.caption[role="status"]');
  }

  function submit(dialog: HTMLElement) {
    fireEvent.click(within(dialog).getByRole("button", { name: "Upload" }));
  }

  it("keeps an empty status region during a PDF upload, then says it is still reading after 8 seconds", () => {
    const dialog = renderDialog();
    chooseKind(dialog, "BANK_PDF", "may.pdf", "application/pdf");
    vi.mocked(uploadStatement).mockReturnValueOnce(pending());

    submit(dialog);

    expect(slowStatus(dialog)?.textContent).toBe("");
    act(() => vi.advanceTimersByTime(7_999));
    expect(slowStatus(dialog)?.textContent).toBe("");
    act(() => vi.advanceTimersByTime(1));
    expect(slowStatus(dialog)?.textContent).toBe(SLOW_TEXT);
  });

  it("removes the status once the upload fails, so the slow-read text never appears", async () => {
    const dialog = renderDialog();
    chooseKind(dialog, "BANK_PDF", "may.pdf", "application/pdf");
    vi.mocked(uploadStatement).mockRejectedValueOnce(new ApiError(422, "PDF_READER_FAILED", "PDF_READER_FAILED: unreadable"));

    submit(dialog);
    await act(async () => undefined);

    expect(slowStatus(dialog)).toBeNull();
    act(() => vi.advanceTimersByTime(10_000));
    expect(within(dialog).queryByText(SLOW_TEXT)).toBeNull();
    expect(within(dialog).getByRole("alert").textContent).toContain("nothing was imported");
  });

  it("never shows the status for a CSV upload", () => {
    const dialog = renderDialog();
    chooseKind(dialog, "CSV", "may.csv", "text/csv");
    vi.mocked(uploadStatement).mockReturnValueOnce(pending());

    submit(dialog);
    act(() => vi.advanceTimersByTime(20_000));

    expect(slowStatus(dialog)).toBeNull();
    expect(within(dialog).queryByText(SLOW_TEXT)).toBeNull();
  });

  it("clears its timer when the dialog unmounts during an upload", () => {
    const dialog = renderDialog();
    chooseKind(dialog, "BANK_PDF", "may.pdf", "application/pdf");
    vi.mocked(uploadStatement).mockReturnValueOnce(pending());
    submit(dialog);
    const timersWhileUploading = vi.getTimerCount();

    cleanup();

    expect(vi.getTimerCount()).toBe(timersWhileUploading - 1);
  });
});

describe("UploadStatementDialog statement-first onboarding", () => {
  const NEW_ACCOUNT_HINT = "FinSight uses the matching account, or adds it from the PDF with its opening balance.";

  function renderWithAccounts(accounts: Account[]): HTMLElement {
    render(
      <MemoryRouter>
        <UploadStatementDialog open accounts={accounts} onClose={vi.fn()} onUploaded={vi.fn()} />
      </MemoryRouter>,
    );
    return screen.getByRole("dialog");
  }

  it("preselects the new account and bank PDF when there are no accounts", () => {
    const dialog = renderWithAccounts([]);

    expect((within(dialog).getByLabelText("Account") as HTMLSelectElement).value).toBe("new");
    expect((within(dialog).getByLabelText("Statement type") as HTMLSelectElement).value).toBe("BANK_PDF");
    expect(within(dialog).queryByText("Add an account first.")).toBeNull();
    expect((within(dialog).getByRole("button", { name: "Upload" }) as HTMLButtonElement).disabled).toBe(false);
  });

  it("switches to bank PDF and disables CSV when the new account is chosen", async () => {
    const user = userEvent.setup();
    const dialog = renderDialog();

    await user.selectOptions(within(dialog).getByLabelText("Account"), "new");

    expect((within(dialog).getByLabelText("Statement type") as HTMLSelectElement).value).toBe("BANK_PDF");
    expect((within(dialog).getByRole("option", { name: "CSV file" }) as HTMLOptionElement).disabled).toBe(true);
    expect(within(dialog).getByText(NEW_ACCOUNT_HINT)).toBeTruthy();
  });

  it("does not show the saved password status for the new account", async () => {
    vi.mocked(getPdfPasswordStatus).mockResolvedValue({ saved: true });
    const user = userEvent.setup();
    const dialog = renderWithAccounts([]);

    fireEvent.change(within(dialog).getByLabelText("Statement file (PDF)"), { target: { files: [pdfFile("may.pdf")] } });
    await user.click(within(dialog).getByRole("button", { name: "Upload" }));
    await act(async () => undefined);

    expect(getPdfPasswordStatus).not.toHaveBeenCalled();
    expect(within(dialog).queryByText(/A PDF password is saved/)).toBeNull();
  });

  it("sends no account id and BANK_PDF for a statement that creates the account", async () => {
    const user = userEvent.setup();
    const dialog = renderWithAccounts([]);
    fireEvent.change(within(dialog).getByLabelText("Statement file (PDF)"), { target: { files: [pdfFile("may.pdf")] } });
    vi.mocked(uploadStatement).mockReturnValueOnce(pending());

    await user.click(within(dialog).getByRole("button", { name: "Upload" }));

    expect(uploadStatement).toHaveBeenCalledWith(expect.any(File), null, "BANK_PDF");
  });

  it("still refuses a file that does not end in .pdf for the new account", async () => {
    const user = userEvent.setup();
    const dialog = renderWithAccounts([]);
    fireEvent.change(within(dialog).getByLabelText("Statement file (PDF)"), { target: { files: [pdfFile("may.csv")] } });

    await user.click(within(dialog).getByRole("button", { name: "Upload" }));

    expect(within(dialog).getByText("Choose a file that ends in .pdf.")).toBeTruthy();
    expect(uploadStatement).not.toHaveBeenCalled();
  });

  it("names the account as this account in the password fields for the new account", async () => {
    const user = userEvent.setup();
    const dialog = renderWithAccounts([]);
    fireEvent.change(within(dialog).getByLabelText("Statement file (PDF)"), { target: { files: [pdfFile("may.pdf")] } });
    vi.mocked(uploadStatement).mockRejectedValueOnce(new ApiError(422, "PDF_PASSWORD_REQUIRED", "locked"));
    await user.click(within(dialog).getByRole("button", { name: "Upload" }));

    expect(await within(dialog).findByRole("switch", { name: "Remember this password for this account" })).toBeTruthy();
  });

  it("re-enables CSV when a real account is chosen again", async () => {
    const user = userEvent.setup();
    const dialog = renderDialog();
    await user.selectOptions(within(dialog).getByLabelText("Account"), "new");

    await user.selectOptions(within(dialog).getByLabelText("Account"), "axis");

    expect((within(dialog).getByRole("option", { name: "CSV file" }) as HTMLOptionElement).disabled).toBe(false);
    expect(within(dialog).queryByText(NEW_ACCOUNT_HINT)).toBeNull();
  });
});

describe("UploadStatementDialog choosing the account after ACCOUNT_CHOOSE", () => {
  const CHOOSE = "This statement may belong to an account you already have. Choose that account, or reopen it first if it is closed. If it is a different one, add it first, then choose it.";

  it("keeps the file and bank PDF, clears the message on a pick, and uploads to the picked account", async () => {
    const user = userEvent.setup();
    const dialog = renderDialog();
    await user.selectOptions(within(dialog).getByLabelText("Account"), "new");
    const statement = pdfFile("may.pdf");
    fireEvent.change(within(dialog).getByLabelText("Statement file (PDF)"), { target: { files: [statement] } });
    vi.mocked(uploadStatement).mockRejectedValueOnce(new ApiError(422, "ACCOUNT_CHOOSE", "ACCOUNT_CHOOSE: detail"));
    await user.click(within(dialog).getByRole("button", { name: "Upload" }));
    expect(await within(dialog).findByText(CHOOSE)).toBeTruthy();

    await user.selectOptions(within(dialog).getByLabelText("Account"), "axis");

    expect(within(dialog).queryByText(CHOOSE)).toBeNull();
    expect((within(dialog).getByLabelText("Statement type") as HTMLSelectElement).value).toBe("BANK_PDF");
    vi.mocked(uploadStatement).mockReturnValueOnce(pending());
    await user.click(within(dialog).getByRole("button", { name: "Upload" }));

    expect(uploadStatement).toHaveBeenLastCalledWith(statement, "axis", "BANK_PDF");
  });
});
