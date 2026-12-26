import { useState } from "react";
import { NavLink, Outlet } from "react-router-dom";
import { useAuth } from "../auth/useAuth";
import { BrandLockup } from "../components/BrandMark";
import { Button } from "../components/Button";
import { ShieldIcon, SignOutIcon } from "../components/icons";
import { preloadRoute } from "../routePreload";
import { PrimaryNav } from "./PrimaryNav";

const PRIVACY_PATH = "/privacy";
const preloadPrivacy = () => preloadRoute(PRIVACY_PATH);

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

  const signOutLabel = signingOut ? "Signing out…" : "Sign out";

  return (
    <div className="app-shell">
      <a className="skip-link" href="#main">
        Skip to content
      </a>
      <header className="app-header">
        <BrandLockup />
        <PrimaryNav />
        <div className="header-foot">
          {/* Privacy is not a sixth tab: it sits with Sign out, outside the primary navigation. */}
          <div className="privacy-slot">
            <NavLink
              to={PRIVACY_PATH}
              className="privacy-link"
              onPointerEnter={preloadPrivacy}
              onFocus={preloadPrivacy}
              onPointerDown={preloadPrivacy}
            >
              <ShieldIcon className="privacy-link-icon" />
              <span className="privacy-link-label">Privacy</span>
            </NavLink>
            <span className="privacy-link-tooltip" aria-hidden="true">
              Privacy
            </span>
          </div>
          <div className="sign-out-slot">
            <Button variant="plain" className="sign-out-button" onClick={() => void handleSignOut()} disabled={signingOut}>
              <SignOutIcon className="sign-out-icon" />
              <span className="sign-out-label">{signOutLabel}</span>
            </Button>
            <span className="sign-out-tooltip" aria-hidden="true">
              {signOutLabel}
            </span>
          </div>
        </div>
      </header>
      <main id="main" className="app-main" tabIndex={-1}>
        <div className="page">
          <Outlet />
        </div>
      </main>
    </div>
  );
}
