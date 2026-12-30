import type { ReactNode } from "react";
import { Button } from "../components/Button";
import { SetupScreen } from "./SetupScreen";
import { SignInScreen } from "./SignInScreen";
import { useAuth } from "./useAuth";

// Shows the app only when signed in. Everything else is a full-page auth or status screen.
// `landing` stands in for the password screens at the front door, unless there is a sign-out problem to report.
export function AuthGate({ children, landing }: { children: ReactNode; landing?: ReactNode }) {
  const { status, retry, signOutNotice } = useAuth();
  if (landing !== undefined && signOutNotice === null && (status === "setup" || status === "signedOut")) {
    return <>{landing}</>;
  }
  switch (status) {
    case "signedIn":
      return <>{children}</>;
    case "setup":
      return <SetupScreen />;
    case "signedOut":
      return <SignInScreen />;
    case "unavailable":
      return (
        <main className="auth-page">
          <div className="auth-card">
            <h1 className="page-title">FinSight is not reachable</h1>
            <p className="caption">Check that the FinSight server is running, then try again.</p>
            <Button variant="primary" onClick={retry}>
              Try again
            </Button>
          </div>
        </main>
      );
    case "loading":
      return (
        <main className="auth-page" aria-busy="true">
          <p className="caption" role="status">
            Loading FinSight
          </p>
        </main>
      );
  }
}
