import { useState } from "react";
import { Outlet } from "react-router-dom";
import { useAuth } from "../auth/useAuth";
import { BrandLockup } from "../components/BrandMark";
import { Button } from "../components/Button";
import { SignOutIcon } from "../components/icons";
import { PrimaryNav } from "./PrimaryNav";

export function AppShell() {
  const { signOut } = useAuth();
  const [signingOut, setSigningOut] = useState(false);

  async function handleSignOut() {
    setSigningOut(true);
    try {
      await signOut();
    } catch {
      // AuthProvider reports a failed sign-out through its notice; here only the button is re-enabled.
      setSigningOut(false);
    }
  }

  return (
    <div className="app-shell">
      <a className="skip-link" href="#main">
        Skip to content
      </a>
      <header className="app-header">
        <BrandLockup />
        <PrimaryNav />
        <Button variant="plain" className="sign-out-button" onClick={() => void handleSignOut()} disabled={signingOut}>
          <SignOutIcon className="sign-out-icon" />
          <span className="sign-out-label">{signingOut ? "Signing Out…" : "Sign Out"}</span>
        </Button>
        <span className="sign-out-tooltip" aria-hidden="true">
          Sign Out
        </span>
      </header>
      <main id="main" className="app-main" tabIndex={-1}>
        <div className="page">
          <Outlet />
        </div>
      </main>
    </div>
  );
}
