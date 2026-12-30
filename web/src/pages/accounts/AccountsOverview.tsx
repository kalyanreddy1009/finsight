import { useEffect, useRef, useState } from "react";
import { Link, useLocation, useNavigate } from "react-router-dom";
import { listAccounts } from "../../api/accounts";
import { preloadRoute } from "../../routePreload";
import { Button } from "../../components/Button";
import { useDocumentTitle } from "../../hooks/useDocumentTitle";
import { AccountsSection } from "./AccountsSection";
import { AddAccountDialog } from "./AddAccountDialog";
import { CloseAccountDialog } from "./CloseAccountDialog";
import { EditAccountDialog } from "./EditAccountDialog";
import { LoadError } from "../../components/LoadError";
import { PageHeader } from "../../components/PageHeader";
import { SplitsSection } from "./SplitsSection";
import { StatementsSection } from "./StatementsSection";
import { useAccountActions } from "./useAccountActions";
import { useLoader } from "../../hooks/useLoader";
import { NetWorthSection } from "./NetWorthSection";

// DiscardStatement returns here with this router state once a statement is discarded.
const INVESTMENTS_PATH = "/accounts/investments";
const preloadInvestments = () => preloadRoute(INVESTMENTS_PATH);

function wasStatementDiscarded(routerState: unknown): boolean {
  return typeof routerState === "object" && routerState !== null && (routerState as { statementDiscarded?: unknown }).statementDiscarded === true;
}

export function AccountsOverview() {
  useDocumentTitle("Accounts");
  const accounts = useLoader(listAccounts, "accounts");
  const [addOpen, setAddOpen] = useState(false);
  const actions = useAccountActions(accounts);
  const location = useLocation();
  const navigate = useNavigate();
  const discarded = wasStatementDiscarded(location.state);
  // The visit that brought a discard confirmation; the notice shows, and takes focus, once for each discard.
  const [discardVisit, setDiscardVisit] = useState<string | null>(null);
  const noticeRef = useRef<HTMLDivElement>(null);
  const state = accounts.state;

  // Record the visit during render, which React allows, rather than from an effect.
  if (discarded && discardVisit !== location.key) {
    setDiscardVisit(location.key);
  }

  useEffect(() => {
    if (!discarded) {
      return;
    }
    // Clear the state so a reload or Back does not confirm the discard again. The notice stays until the user leaves.
    navigate({ pathname: location.pathname, search: location.search }, { replace: true, state: null });
  }, [discarded, location.pathname, location.search, navigate]);

  useEffect(() => {
    if (discardVisit !== null) {
      noticeRef.current?.focus();
    }
  }, [discardVisit]);
  return (
    <div className="accounts-page" data-enter>
      <PageHeader
        title="Accounts"
        actions={
          <>
            <Link
              className="btn btn-secondary"
              to={INVESTMENTS_PATH}
              onPointerEnter={preloadInvestments}
              onFocus={preloadInvestments}
              onPointerDown={preloadInvestments}
            >
              Investments
            </Link>
            <Button variant="primary" onClick={() => setAddOpen(true)}>
              Add account
            </Button>
          </>
        }
      />
      {discardVisit !== null ? (
        <div className="card notice" role="status" tabIndex={-1} ref={noticeRef}>
          Statement discarded. Your balances did not change.
        </div>
      ) : null}
      <p className="visually-hidden" role="status">
        {actions.status}
      </p>
      {state.status === "loading" ? <OverviewSkeleton /> : null}
      {state.status === "error" ? (
        <LoadError message="Could not load your accounts. Check your connection and try again." onRetry={accounts.reload} />
      ) : null}
      {state.status === "ready" ? (
        <>
          {state.data.length > 0 ? <NetWorthSection accounts={state.data} /> : null}
          <AccountsSection
            accounts={state.data}
            onAdd={() => setAddOpen(true)}
            actions={actions.rowActions}
            busyIds={actions.busyIds}
            actionError={actions.actionError}
          />
          <SplitsSection accounts={state.data} />
          <StatementsSection accounts={state.data} />
        </>
      ) : null}
      <AddAccountDialog
        open={addOpen}
        onClose={() => setAddOpen(false)}
        onRefresh={accounts.reload}
        onCreated={() => {
          setAddOpen(false);
          accounts.reload();
        }}
      />
      <EditAccountDialog
        account={actions.editing}
        onClose={actions.stopEditing}
        onSaved={actions.saved}
        onRefresh={accounts.reload}
      />
      <CloseAccountDialog
        account={actions.closing}
        onClose={actions.stopClosing}
        onClosed={actions.closed}
        onRefresh={accounts.reload}
      />
    </div>
  );
}

function OverviewSkeleton() {
  return (
    <div className="skeleton-stack" aria-busy="true">
      <p className="visually-hidden" role="status">
        Loading your accounts
      </p>
      <div className="panel skeleton-card" aria-hidden="true">
        <div className="skeleton skeleton-line" />
        <div className="skeleton skeleton-line" />
      </div>
    </div>
  );
}
