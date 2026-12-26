import { render, screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { MemoryRouter, Route, Routes } from "react-router-dom";
import { describe, expect, it, vi } from "vitest";
import { AuthContext, type AuthContextValue } from "../auth/AuthProvider";
import { AppShell } from "./AppShell";

function renderShell(path: string, signOut: AuthContextValue["signOut"] = vi.fn()) {
  const value: AuthContextValue = {
    status: "signedIn",
    signOutNotice: null,
    setUp: vi.fn(),
    signIn: vi.fn(),
    signOut,
    retry: vi.fn(),
  };
  return render(
    <AuthContext.Provider value={value}>
      <MemoryRouter initialEntries={[path]}>
        <Routes>
          <Route element={<AppShell />}>
            <Route index element={<p>home body</p>} />
            <Route path="transactions" element={<p>transactions body</p>} />
            <Route path="accounts" element={<p>accounts body</p>} />
            <Route path="plan" element={<p>plan body</p>} />
            <Route path="assistant" element={<p>assistant body</p>} />
            <Route path="privacy" element={<p>privacy body</p>} />
          </Route>
        </Routes>
      </MemoryRouter>
    </AuthContext.Provider>,
  );
}

describe("AppShell", () => {
  it("renders the five primary links inside the Primary navigation", () => {
    renderShell("/");

    const nav = screen.getByRole("navigation", { name: "Primary" });
    const links = within(nav).getAllByRole("link");

    expect(links.map((link) => link.textContent)).toEqual([
      "Home",
      "Transactions",
      "Accounts",
      "Plan",
      "Assistant",
    ]);
  });

  it("renders the rail with all five destinations, the active one marked, and Sign out in the same rail", () => {
    const { container } = renderShell("/accounts");

    const rail = screen.getByRole("banner");
    const nav = within(rail).getByRole("navigation", { name: "Primary" });
    const links = within(nav).getAllByRole("link");
    const current = links.filter((link) => link.getAttribute("aria-current") === "page");

    expect(links.map((link) => link.textContent)).toEqual(["Home", "Transactions", "Accounts", "Plan", "Assistant"]);
    expect(current.map((link) => link.textContent)).toEqual(["Accounts"]);
    expect(within(rail).getByRole("button", { name: "Sign out" })).toBeTruthy();
    expect(container.querySelectorAll(".brand-word")).toHaveLength(1);
  });

  it("marks only the active route with aria-current=page", () => {
    renderShell("/transactions");

    const nav = screen.getByRole("navigation", { name: "Primary" });
    const current = within(nav)
      .getAllByRole("link")
      .filter((link) => link.getAttribute("aria-current") === "page");

    expect(current.map((link) => link.textContent)).toEqual(["Transactions"]);
  });

  it("keeps Home inactive on other routes", () => {
    renderShell("/plan");

    const home = within(screen.getByRole("navigation", { name: "Primary" })).getByRole("link", {
      name: "Home",
    });

    expect(home.getAttribute("aria-current")).toBeNull();
  });

  it("offers a skip link to the main content", () => {
    renderShell("/");

    const skip = screen.getByRole("link", { name: "Skip to content" });
    const main = screen.getByRole("main");

    expect(skip.getAttribute("href")).toBe("#main");
    expect(main.id).toBe("main");
    expect(screen.getByText("home body")).toBeTruthy();
  });

  it("puts a Sign out button in the header, outside the navigation", () => {
    renderShell("/");

    const header = screen.getByRole("banner");
    const button = within(header).getByRole("button", { name: "Sign out" });

    expect(button).toBeTruthy();
    expect(within(screen.getByRole("navigation", { name: "Primary" })).queryByRole("button")).toBeNull();
  });

  it("signs out once and disables the button while signing out", async () => {
    const user = userEvent.setup();
    const signOut = vi.fn(() => new Promise<void>(() => undefined));
    renderShell("/", signOut);

    await user.click(screen.getByRole("button", { name: "Sign out" }));

    expect(signOut).toHaveBeenCalledTimes(1);
    const pending = await screen.findByRole("button", { name: "Signing out…" });
    expect((pending as HTMLButtonElement).disabled).toBe(true);
  });

  it("re-enables the Sign out button when signing out is rejected", async () => {
    const user = userEvent.setup();
    const signOut = vi.fn(() => Promise.reject(new Error("offline")));
    renderShell("/", signOut);

    await user.click(screen.getByRole("button", { name: "Sign out" }));

    expect(signOut).toHaveBeenCalledTimes(1);
    const button = (await screen.findByRole("button", { name: "Sign out" })) as HTMLButtonElement;
    expect(button.disabled).toBe(false);
  });

  it("links to Privacy above Sign out, outside the five primary tabs", () => {
    renderShell("/");

    const header = screen.getByRole("banner");
    const link = within(header).getByRole("link", { name: "Privacy" });
    const signOut = within(header).getByRole("button", { name: "Sign out" });
    const nav = screen.getByRole("navigation", { name: "Primary" });

    expect(link.getAttribute("href")).toBe("/privacy");
    expect(link.getAttribute("aria-current")).toBeNull();
    expect(nav.contains(link)).toBe(false);
    expect(within(nav).getAllByRole("link")).toHaveLength(5);
    expect(link.compareDocumentPosition(signOut) & Node.DOCUMENT_POSITION_FOLLOWING).toBeTruthy();
  });

  it("marks the Privacy link as the current page when open, and no primary tab", async () => {
    const user = userEvent.setup();
    renderShell("/");

    await user.click(screen.getByRole("link", { name: "Privacy" }));

    expect(screen.getByText("privacy body")).toBeTruthy();
    expect(screen.getByRole("link", { name: "Privacy" }).getAttribute("aria-current")).toBe("page");
    const tabs = within(screen.getByRole("navigation", { name: "Primary" })).getAllByRole("link");
    expect(tabs.filter((tab) => tab.hasAttribute("aria-current"))).toEqual([]);
  });
});
