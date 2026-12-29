import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { MemoryRouter } from "react-router-dom";
import { InvestmentsPage } from "./InvestmentsPage";

// Shared page helpers for the investments tests. Each test file mocks the API modules itself.

// jsdom may not implement the native dialog methods; these stand-ins toggle the open attribute.
export function stubDialog(): void {
  if (typeof HTMLDialogElement.prototype.showModal !== "function") {
    HTMLDialogElement.prototype.showModal = function showModal(this: HTMLDialogElement) {
      this.setAttribute("open", "");
    };
  }
  if (typeof HTMLDialogElement.prototype.close !== "function") {
    HTMLDialogElement.prototype.close = function close(this: HTMLDialogElement) {
      this.removeAttribute("open");
      this.dispatchEvent(new Event("close"));
    };
  }
}

export function renderPage() {
  render(
    <MemoryRouter>
      <InvestmentsPage />
    </MemoryRouter>,
  );
  return userEvent.setup();
}

export async function row(name = "Nifty Index Fund") {
  return (await screen.findByText(name)).closest("li") as HTMLElement;
}

export const pageTitle = () => screen.getByRole("heading", { level: 1 });
