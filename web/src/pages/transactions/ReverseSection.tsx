import { useRef, useState } from "react";
import { reverseTransaction } from "../../api/transactions";
import type { Transaction } from "../../api/types";
import { Button } from "../../components/Button";
import { useReportBusy } from "../../hooks/useReportBusy";
import { describeError } from "./transactionErrors";

interface ReverseSectionProps {
  transaction: Transaction;
  onReversed: () => void;
  onBusyChange?: (busy: boolean) => void;
}

// Reversal is irreversible, so it sits behind a confirmation step. The trigger is not prominent.
export function ReverseSection({ transaction, onReversed, onBusyChange }: ReverseSectionProps) {
  const [confirming, setConfirming] = useState(false);
  const [posting, setPosting] = useState(false);
  const [error, setError] = useState<string | null>(null);
  // Synchronous re-entry guard: a second click before the state update must not post a second reversal.
  const inFlight = useRef(false);
  const idempotencyKey = useRef(crypto.randomUUID());
  useReportBusy(posting, onBusyChange);

  // Busy until the section unmounts or the post fails: a success keeps the guard set, so a repeat click
  // cannot post again. The key is kept, so a repeat of the same request is de-duplicated by the server.
  async function handlePost() {
    if (inFlight.current || posting) {
      return;
    }
    inFlight.current = true;
    setPosting(true);
    setError(null);
    try {
      await reverseTransaction(transaction.id, idempotencyKey.current);
      onReversed();
    } catch (failure) {
      inFlight.current = false;
      setPosting(false);
      setError(describeError(failure));
    }
  }

  if (!confirming) {
    return (
      <div className="tx-action-row">
        <Button variant="plain" className="tx-destructive" onClick={() => setConfirming(true)}>
          Reverse Transaction
        </Button>
      </div>
    );
  }

  return (
    <div className="panel tx-notice" role="group" aria-label="Confirm reversal">
      <p>Reverse this transaction? This posts an opposite entry and cannot be undone.</p>
      {error ? (
        <p className="field-error" role="alert">
          {error}
        </p>
      ) : null}
      <div className="tx-action-row">
        <Button variant="secondary" className="tx-destructive" onClick={handlePost} aria-disabled={posting || undefined}>
          {posting ? "Posting…" : "Post Reversal"}
        </Button>
        <Button variant="plain" onClick={() => setConfirming(false)} disabled={posting}>
          Keep Transaction
        </Button>
      </div>
    </div>
  );
}
