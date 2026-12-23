import { render, screen, within } from "@testing-library/react";
import { MemoryRouter } from "react-router-dom";
import { beforeAll, describe, expect, it, vi } from "vitest";
import type { Account } from "../../api/types";
import { UploadStatementDialog } from "./UploadStatementDialog";

vi.mock("../../api/statements", () => ({ uploadStatement: vi.fn() }));

beforeAll(() => {
  if (typeof HTMLDialogElement.prototype.showModal !== "function") {
    HTMLDialogElement.prototype.showModal = function showModal(this: HTMLDialogElement) {
      this.setAttribute("open", "");
    };
  }
});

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
