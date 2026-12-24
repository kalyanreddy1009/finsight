import { useEffect, useRef, useState } from "react";
import { updateAccount } from "../../api/accounts";
import type { Account } from "../../api/types";
import type { Loader } from "../../hooks/useLoader";
import { hasErrorCode } from "../transactions/transactionErrors";
import type { AccountRowActions } from "./AccountRow";
import { messageFor } from "./format";

const REOPEN_CHANGED_MESSAGE = "This account was changed somewhere else. Check it and try again.";

// Edit, close and reopen for the Accounts page. The list is replaced in place as each change saves.
export function useAccountActions(accounts: Loader<Account[]>) {
  const { state, reload, update } = accounts;
  const [editing, setEditing] = useState<Account | null>(null);
  const [closing, setClosing] = useState<Account | null>(null);
  const [busyId, setBusyId] = useState<string | null>(null);
  const [actionError, setActionError] = useState<string | null>(null);
  const [status, setStatus] = useState("");
  // The account whose row has just moved: its menu takes focus once the list shows it.
  const focusIdRef = useRef<string | null>(null);

  useEffect(() => {
    const id = focusIdRef.current;
    if (id === null) {
      return;
    }
    focusIdRef.current = null;
    document.getElementById(`account-${id}`)?.querySelector<HTMLButtonElement>("button")?.focus();
  }, [state]);

  function replaceAccount(updated: Account) {
    update((list) => list.map((item) => (item.id === updated.id ? updated : item)));
  }

  function startAction() {
    setActionError(null);
    setStatus("");
  }

  async function reopen(account: Account) {
    startAction();
    setBusyId(account.id);
    try {
      const updated = await updateAccount(account.id, account.version, { is_active: true });
      focusIdRef.current = updated.id;
      replaceAccount(updated);
      setStatus(`${updated.name} reopened.`);
    } catch (error) {
      const changed = hasErrorCode(error, "VERSION_CONFLICT");
      setActionError(changed ? REOPEN_CHANGED_MESSAGE : messageFor(error));
      if (changed) {
        reload();
      }
    } finally {
      setBusyId(null);
    }
  }

  const rowActions: AccountRowActions = {
    onEdit(account) {
      startAction();
      setEditing(account);
    },
    onClose(account) {
      startAction();
      setClosing(account);
    },
    onReopen(account) {
      void reopen(account);
    },
  };

  return {
    rowActions,
    busyId,
    actionError,
    status,
    editing,
    closing,
    stopEditing: () => setEditing(null),
    saved(updated: Account) {
      replaceAccount(updated);
      setEditing(null);
    },
    stopClosing: () => setClosing(null),
    closed(updated: Account) {
      focusIdRef.current = updated.id;
      replaceAccount(updated);
      setClosing(null);
      setStatus(`${updated.name} closed.`);
    },
  };
}
