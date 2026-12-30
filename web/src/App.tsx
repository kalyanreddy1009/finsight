import { lazy, Suspense, type ReactNode } from "react";
import { Navigate, Route, Routes, useLocation } from "react-router-dom";
import { AuthGate } from "./auth/AuthGate";
import { AuthProvider } from "./auth/AuthProvider";
import { RouteErrorBoundary } from "./components/RouteErrorBoundary";
import { AppShell } from "./layout/AppShell";
import { HomePage } from "./pages/HomePage";
import {
  loadAccountsPage,
  loadAssistantPage,
  loadInvestmentsPage,
  loadPlanPage,
  loadPrivacyPage,
  loadTransactionsPage,
} from "./routePreload";

// Home and the auth screens stay in the main bundle. The other pages load when first opened.
const TransactionsPage = lazy(() => loadTransactionsPage().then((m) => ({ default: m.TransactionsPage })));
const AccountsPage = lazy(() => loadAccountsPage().then((m) => ({ default: m.AccountsPage })));
const InvestmentsPage = lazy(() => loadInvestmentsPage().then((m) => ({ default: m.InvestmentsPage })));
const PlanPage = lazy(() => loadPlanPage().then((m) => ({ default: m.PlanPage })));
const AssistantPage = lazy(() => loadAssistantPage().then((m) => ({ default: m.AssistantPage })));
const PrivacyPage = lazy(() => loadPrivacyPage().then((m) => ({ default: m.PrivacyPage })));
const WelcomePage = lazy(() => import("./pages/welcome/WelcomePage").then((m) => ({ default: m.WelcomePage })));

function PageSkeleton() {
  return (
    <div className="skeleton-stack" aria-busy="true">
      <p className="visually-hidden" role="status">
        Loading page
      </p>
      <div className="card skeleton-card" aria-hidden="true">
        <div className="skeleton skeleton-subhead" />
        <div className="skeleton skeleton-line" />
        <div className="skeleton skeleton-line" />
      </div>
    </div>
  );
}

// Keyed by path, so a failed page gets a fresh attempt when the user moves to another route.
function Lazy({ children }: { children: ReactNode }) {
  const { pathname } = useLocation();
  return (
    <RouteErrorBoundary key={pathname}>
      <Suspense fallback={<PageSkeleton />}>{children}</Suspense>
    </RouteErrorBoundary>
  );
}

// Signed-in people never need this page, so it stays out of the main bundle.
function Welcome() {
  return (
    <RouteErrorBoundary>
      <Suspense fallback={<main className="auth-page" aria-busy="true" />}>
        <WelcomePage />
      </Suspense>
    </RouteErrorBoundary>
  );
}

function SignedInApp() {
  const { pathname } = useLocation();
  return (
    <AuthGate landing={pathname === "/" ? <Welcome /> : undefined}>
      <Routes>
        <Route element={<AppShell />}>
          <Route index element={<HomePage />} />
          <Route
            path="transactions"
            element={
              <Lazy>
                <TransactionsPage />
              </Lazy>
            }
          />
          <Route
            path="accounts"
            element={
              <Lazy>
                <AccountsPage />
              </Lazy>
            }
          />
          <Route
            path="accounts/investments"
            element={
              <Lazy>
                <InvestmentsPage />
              </Lazy>
            }
          />
          <Route
            path="plan"
            element={
              <Lazy>
                <PlanPage />
              </Lazy>
            }
          />
          <Route
            path="assistant"
            element={
              <Lazy>
                <AssistantPage />
              </Lazy>
            }
          />
          <Route
            path="privacy"
            element={
              <Lazy>
                <PrivacyPage />
              </Lazy>
            }
          />
        </Route>
        <Route path="*" element={<Navigate to="/" replace />} />
      </Routes>
    </AuthGate>
  );
}

export function App() {
  return (
    <AuthProvider>
      <Routes>
        <Route path="welcome" element={<Welcome />} />
        <Route path="*" element={<SignedInApp />} />
      </Routes>
    </AuthProvider>
  );
}
