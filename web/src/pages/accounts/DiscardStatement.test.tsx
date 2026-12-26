import { fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { MemoryRouter, Route, Routes, useLocation } from "react-router-dom";
import { beforeAll, beforeEach, describe, expect, it, vi } from "vitest";
import { ApiError } from "../../api/client";
import { discardStatement, type Statement } from "../../api/statements";
import { DiscardStatement } from "./DiscardStatement";

vi.mock("../../api/statements", () => ({ discardStatement: vi.fn() }));

beforeAll(() => {
  if (typeof HTMLDialogElement.prototype.close !== "function") {
    HTMLDialogElement.prototype.close = function close(this: HTMLDialogElement) {
      this.removeAttribute("open");
    };
  }
  if (typeof HTMLDialogElement.prototype.showModal !== "function") {
    HTMLDialogElement.prototype.showModal = function showModal(this: HTMLDialogElement) {
      this.setAttribute("open", "");
    };
  }
});

beforeEach(() => {
  vi.resetAllMocks();
});

const STATEMENT: Statement = {
  id: "st-1",
  account_id: "a1",
  statement_kind: "CSV",
  original_filename: "may.csv",
  statement_start_date: "2026-05-01",
  statement_end_date: "2026-05-31",
  opening_balance_minor: 0,
  closing_balance_minor: 0,
  reconciliation_diff_minor: 0,
  processing_status: "REVIEW_REQUIRED",
  uploaded_at: "2026-06-01T00:00:00Z",
  approved_at: null,
};

const DISCARD_TEXT =
  "FinSight removes the uploaded file and its 3 rows. Your balances do not change, and you can upload the file again.";
const FAILED_TEXT = "Could not discard the statement. Check your connection and try again.";

// Shows where the app has navigated, so the tests can check the return to Accounts.
function Location() {
  const location = useLocation();
  return (
    <>
      <p data-testid="location">{`${location.pathname}${location.search}`}</p>
      <p data-testid="state">{JSON.stringify(location.state)}</p>
    </>
  );
}

function renderDiscard(statement: Statement = STATEMENT, onCommittedMeanwhile = vi.fn()) {
  render(
    <MemoryRouter initialEntries={["/accounts?statement=st-1"]}>
      <Routes>
        <Route
          path="/accounts"
          element={<DiscardStatement statement={statement} rowCount={3} onCommittedMeanwhile={onCommittedMeanwhile} />}
        />
      </Routes>
      <Location />
    </MemoryRouter>,
  );
  return { onCommittedMeanwhile };
}

async function openDialog(user: ReturnType<typeof userEvent.setup>) {
  await user.click(screen.getByRole("button", { name: "Discard statement" }));
  return screen.getByRole("dialog");
}

describe("DiscardStatement", () => {
  it("is hidden once the statement is committed", () => {
    renderDiscard({ ...STATEMENT, processing_status: "APPROVED" });

    expect(screen.queryByRole("button", { name: "Discard statement" })).toBeNull();
  });

  it("explains what is removed and sends nothing when cancelled", async () => {
    const user = userEvent.setup();
    renderDiscard();

    const dialog = await openDialog(user);
    expect(within(dialog).getByText("Discard this statement?")).toBeTruthy();
    expect(within(dialog).getByText(DISCARD_TEXT)).toBeTruthy();
    await user.click(within(dialog).getByRole("button", { name: "Cancel" }));

    expect(discardStatement).not.toHaveBeenCalled();
  });

  it("returns to Accounts after the statement is discarded", async () => {
    vi.mocked(discardStatement).mockResolvedValue(undefined);
    const user = userEvent.setup();
    renderDiscard();

    const dialog = await openDialog(user);
    await user.click(within(dialog).getByRole("button", { name: "Discard statement" }));

    await waitFor(() => expect(screen.getByTestId("location").textContent).toBe("/accounts"));
    expect(discardStatement).toHaveBeenCalledWith("st-1");
  });

  it("tells Accounts that the statement was discarded", async () => {
    vi.mocked(discardStatement).mockResolvedValue(undefined);
    const user = userEvent.setup();
    renderDiscard();

    const dialog = await openDialog(user);
    await user.click(within(dialog).getByRole("button", { name: "Discard statement" }));

    await waitFor(() => expect(screen.getByTestId("state").textContent).toBe('{"statementDiscarded":true}'));
  });

  it("returns to Accounts when the statement is already gone", async () => {
    vi.mocked(discardStatement).mockRejectedValue(new ApiError(404, "NOT_FOUND", "gone"));
    const user = userEvent.setup();
    renderDiscard();

    const dialog = await openDialog(user);
    await user.click(within(dialog).getByRole("button", { name: "Discard statement" }));

    await waitFor(() => expect(screen.getByTestId("location").textContent).toBe("/accounts"));
  });

  it("closes and reports the commit meanwhile, without navigating away", async () => {
    vi.mocked(discardStatement).mockRejectedValue(new ApiError(409, "STATEMENT_COMMITTED", "committed"));
    const user = userEvent.setup();
    const { onCommittedMeanwhile } = renderDiscard();

    const dialog = await openDialog(user);
    await user.click(within(dialog).getByRole("button", { name: "Discard statement" }));

    await waitFor(() => expect(dialog.hasAttribute("open")).toBe(false));
    expect(onCommittedMeanwhile).toHaveBeenCalledTimes(1);
    expect(screen.getByTestId("location").textContent).toBe("/accounts?statement=st-1");
  });

  it("shows the connection message on a network failure and stays", async () => {
    vi.mocked(discardStatement).mockRejectedValue(new TypeError("Failed to fetch"));
    const user = userEvent.setup();
    renderDiscard();

    const dialog = await openDialog(user);
    await user.click(within(dialog).getByRole("button", { name: "Discard statement" }));

    expect((await within(dialog).findByRole("alert")).textContent).toBe(FAILED_TEXT);
    expect(screen.getByTestId("location").textContent).toBe("/accounts?statement=st-1");
  });

  it("sends the discard once when the button is pressed twice", async () => {
    vi.mocked(discardStatement).mockReturnValue(new Promise(() => undefined));
    const user = userEvent.setup();
    renderDiscard();

    const dialog = await openDialog(user);
    const confirm = within(dialog).getByRole("button", { name: "Discard statement" });
    await user.click(confirm);
    fireEvent.click(confirm);

    expect(discardStatement).toHaveBeenCalledTimes(1);
    expect(confirm.getAttribute("aria-disabled")).toBe("true");
  });
});
