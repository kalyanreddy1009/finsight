import { useState } from "react";
import { updateAccount } from "../../api/accounts";
import type { Account } from "../../api/types";
import { Button } from "../../components/Button";
import { Dialog } from "../../components/Dialog";
import { formatMinor } from "../../lib/money";
import { hasErrorCode } from "../transactions/transactionErrors";
import { isOwed } from "./accountOptions";
import { CHANGED_ELSEWHERE_MESSAGE } from "./EditAccountDialog";
import { messageFor } from "./format";
import { useReportBusy } from "../../hooks/useReportBusy";

interface CloseAccountDialogProps {
  account: Account | null;
  onClose: () => void;
  onClosed: (account: Account) => void;
  onRefresh: () => void;
}

export function CloseAccountDialog({ account, onClose, onClosed, onRefresh }: CloseAccountDialogProps) {
  const [busy, setBusy] = useState(false);
  return (
    <Dialog open={account !== null} title="Close account" onClose={onClose} busy={busy}>
      {account !== null ? (
        <CloseAccountBody
          key={account.id}
          account={account}
          onDismiss={onClose}
          onClosed={onClosed}
          onRefresh={onRefresh}
          onBusyChange={setBusy}
        />
      ) : null}
    </Dialog>
  );
}

interface CloseAccountBodyProps {
  account: Account;
  onDismiss: () => void;
  onClosed: (account: Account) => void;
  onRefresh: () => void;
  onBusyChange: (busy: boolean) => void;
}

// Mounted only while the dialog is open. It keeps the account it opened with, as the edit form does.
function CloseAccountBody({ account, onDismiss, onClosed, onRefresh, onBusyChange }: CloseAccountBodyProps) {
  const [snapshot] = useState(account);
  const [saving, setSaving] = useState(false);
  const [serverError, setServerError] = useState<string | null>(null);
  useReportBusy(saving, onBusyChange);

  if (snapshot.current_balance_minor !== 0) {
    return (
      <>
        <p>{blockedText(snapshot)}</p>
        <div className="dialog-actions">
          <Button variant="primary" onClick={onDismiss}>
            Done
          </Button>
        </div>
      </>
    );
  }

  async function handleSubmit() {
    setSaving(true);
    setServerError(null);
    let closed: Account;
    try {
      closed = await updateAccount(snapshot.id, snapshot.version, { is_active: false });
    } catch (error) {
      const changed = hasErrorCode(error, "VERSION_CONFLICT");
      if (changed || hasErrorCode(error, "ACCOUNT_NOT_EMPTY")) {
        onRefresh();
      }
      setServerError(changed ? CHANGED_ELSEWHERE_MESSAGE : messageFor(error));
      setSaving(false);
      return;
    }
    onClosed(closed);
  }

  return (
    <form
      className="form-stack"
      onSubmit={(event) => {
        event.preventDefault();
        void handleSubmit();
      }}
      noValidate
    >
      <p>
        {`${snapshot.name} will move to Closed, and you will not be able to add transactions or statements to it. Its history stays, and you can reopen it at any time.`}
      </p>
      {serverError ? (
        <p className="field-error" role="alert">
          {serverError}
        </p>
      ) : null}
      <div className="dialog-actions">
        <Button variant="plain" onClick={onDismiss} disabled={saving}>
          Cancel
        </Button>
        <Button type="submit" variant="primary" disabled={saving}>
          {saving ? "Closing…" : "Close account"}
        </Button>
      </div>
    </form>
  );
}

// Why an account with a balance cannot close yet. A liability is read as the amount owed, unless it is overpaid.
function blockedText(account: Account): string {
  const balance = account.current_balance_minor;
  if (isOwed(account) && balance < 0) {
    return `${account.name} still has ${formatMinor(Math.abs(balance))} owed. Bring it to ₹0.00 before closing the account.`;
  }
  return `${account.name} still has a balance of ${formatMinor(balance)}. Bring it to ₹0.00 before closing the account.`;
}
