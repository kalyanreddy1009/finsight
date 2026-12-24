import { useState } from "react";
import { listAccounts } from "../../api/accounts";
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

export function AccountsOverview() {
  useDocumentTitle("Accounts");
  const accounts = useLoader(listAccounts, "accounts");
  const [addOpen, setAddOpen] = useState(false);
  const actions = useAccountActions(accounts);
  const state = accounts.state;
  return (
    <div className="accounts-page" data-enter>
      <PageHeader
        title="Accounts"
        actions={
          <Button variant="primary" onClick={() => setAddOpen(true)}>
            Add account
          </Button>
        }
      />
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
          {actions.actionError ? (
            <p className="field-error" role="alert">
              {actions.actionError}
            </p>
          ) : null}
          <AccountsSection
            accounts={state.data}
            onAdd={() => setAddOpen(true)}
            actions={actions.rowActions}
            busyId={actions.busyId}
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
