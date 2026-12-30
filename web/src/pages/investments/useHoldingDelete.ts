import { useState } from "react";
import { deleteHolding, type Holding } from "../../api/wealth";
import { hasErrorCode } from "../transactions/transactionErrors";
import { mayHaveChanged, writeFailureMessage } from "./writeFailure";

const CHANGED_MESSAGE = "This holding was changed somewhere else. Check it and try again.";

// Delete with a confirmation in the row. onDeleted runs after the server has removed the holding.
export function useHoldingDelete(onDeleted: (holding: Holding) => void, onRefresh: () => void, onGone: () => void) {
  const [busyId, setBusyId] = useState<string | null>(null);
  const [confirmId, setConfirmId] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);

  async function remove(holding: Holding) {
    setBusyId(holding.id);
    setError(null);
    try {
      await deleteHolding(holding.id, holding.version);
      setConfirmId(null);
      onDeleted(holding);
    } catch (failure) {
      const changed = hasErrorCode(failure, "VERSION_CONFLICT");
      setError(changed ? CHANGED_MESSAGE : writeFailureMessage(failure));
      if (mayHaveChanged(failure)) {
        onRefresh();
      }
      if (hasErrorCode(failure, "NOT_FOUND")) {
        onGone();
      }
    } finally {
      setBusyId(null);
    }
  }

  function ask(holding: Holding) {
    setError(null);
    setConfirmId(holding.id);
  }

  return { busyId, confirmId, error, ask, cancel: () => setConfirmId(null), remove };
}
