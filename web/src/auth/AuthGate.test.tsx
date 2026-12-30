import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { MemoryRouter } from "react-router-dom";
import { describe, expect, it, vi } from "vitest";
import { AuthContext, type AuthContextValue, type AuthStatus } from "./AuthProvider";
import { AuthGate } from "./AuthGate";

function renderGate(status: AuthStatus, retry = vi.fn(), landing?: string, signOutNotice: string | null = null) {
  const value: AuthContextValue = {
    status,
    signOutNotice,
    setUp: vi.fn(),
    signIn: vi.fn(),
    signOut: vi.fn(),
    retry,
  };
  return render(
    <AuthContext.Provider value={value}>
      <MemoryRouter>
        <AuthGate landing={landing}>
          <p>Signed-in content</p>
        </AuthGate>
      </MemoryRouter>
    </AuthContext.Provider>,
  );
}

describe("AuthGate", () => {
  it("renders the app only when signed in", () => {
    renderGate("signedIn");

    expect(screen.getByText("Signed-in content")).toBeTruthy();
  });

  it("renders the setup screen when no owner account exists yet", () => {
    renderGate("setup");

    expect(screen.getByText("Set up FinSight")).toBeTruthy();
    expect(screen.queryByText("Signed-in content")).toBeNull();
  });

  it("renders the sign-in screen when signed out", () => {
    renderGate("signedOut");

    expect(screen.getByText("Sign in to FinSight")).toBeTruthy();
    expect(screen.queryByText("Signed-in content")).toBeNull();
  });

  it.each(["setup", "signedOut"] as const)("shows the home page first when it is given one (%s)", (status) => {
    renderGate(status, vi.fn(), "Home page");

    expect(screen.getByText("Home page")).toBeTruthy();
    expect(screen.queryByLabelText("Password")).toBeNull();
  });

  it("goes straight to sign-in when a sign-out did not finish, so its warning is seen", () => {
    renderGate("signedOut", vi.fn(), "Home page", "The server could not be reached.");

    expect(screen.getByText("The server could not be reached.")).toBeTruthy();
    expect(screen.queryByText("Home page")).toBeNull();
  });

  it("never shows the home page in place of the app", () => {
    renderGate("signedIn", vi.fn(), "Home page");

    expect(screen.getByText("Signed-in content")).toBeTruthy();
    expect(screen.queryByText("Home page")).toBeNull();
  });

  it("shows a loading status while the session is being checked", () => {
    renderGate("loading");

    expect(screen.getByRole("status").textContent).toBe("Loading FinSight");
    expect(screen.queryByText("Signed-in content")).toBeNull();
  });

  it("explains that the server is unreachable and offers Try again, which retries", async () => {
    const user = userEvent.setup();
    const retry = vi.fn();
    renderGate("unavailable", retry);

    expect(screen.getByText("FinSight is not reachable")).toBeTruthy();
    await user.click(screen.getByRole("button", { name: "Try again" }));

    expect(retry).toHaveBeenCalledTimes(1);
    expect(screen.queryByText("Signed-in content")).toBeNull();
  });
});
