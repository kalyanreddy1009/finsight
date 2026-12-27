import { useRef, useState } from "react";
import {
  commitStatement,
  type CommitResult,
  type ReviewStatement,
  type StatementRow,
} from "../../api/statements";
import { Button } from "../../components/Button";
import { hasErrorCode } from "../transactions/transactionErrors";
import { messageFor } from "./format";

const MISMATCH_MESSAGE =
  "This statement belongs to a different account number. Discard it, then upload it to the right account.";

interface CommitPanelProps {
  statement: ReviewStatement;
  rows: readonly StatementRow[];
  // True while a scan under review has not been confirmed against the original.
  scanUnconfirmed: boolean;
  onCommitted: () => void;
}

// Returns why the statement cannot be committed yet, or null when it can.
export function commitBlocker(pending: number, difference: number | null, scanUnconfirmed: boolean): string | null {
  if (pending > 0) {
    const noun = pending === 1 ? "row still needs" : "rows still need";
    return `${pending} ${noun} a decision. Approve or reject every pending row to commit.`;
  }
  if (difference === null) {
    return "This statement has not been reconciled yet, so it cannot be committed.";
  }
  if (difference !== 0) {
    return "The statement does not reconcile with its closing balance, so it cannot be committed yet.";
  }
  if (scanUnconfirmed) {
    return "Confirm above that the scan matches the original.";
  }
  return null;
}

export function CommitPanel({ statement, rows, scanUnconfirmed, onCommitted }: CommitPanelProps) {
  const [committing, setCommitting] = useState(false);
  // Synchronous re-entry guard: a second click before the state update must not send a second commit.
  const inFlight = useRef(false);
  const [result, setResult] = useState<CommitResult | null>(null);
  const [error, setError] = useState<string | null>(null);
  const pending = rows.filter((row) => row.row_status === "PENDING_REVIEW").length;
  const readOnly = statement.processing_status !== "REVIEW_REQUIRED";
  const blocker = commitBlocker(pending, statement.reconciliation_diff_minor, scanUnconfirmed);

  // Busy until the commit fails: a success keeps the guard set and hides the button (see below), so a
  // repeat click cannot commit again.
  async function handleCommit() {
    if (inFlight.current || committing) {
      return;
    }
    inFlight.current = true;
    setCommitting(true);
    setError(null);
    try {
      const outcome = await commitStatement(statement.id);
      setResult(outcome);
      onCommitted();
    } catch (failure) {
      inFlight.current = false;
      setCommitting(false);
      setError(hasErrorCode(failure, "ACCOUNT_NUMBER_MISMATCH") ? MISMATCH_MESSAGE : messageFor(failure));
    }
  }

  return (
    <section className="accounts-block" aria-labelledby="commit-heading">
      <div className="accounts-block-head">
        <h2 id="commit-heading" className="section-title">
          Commit
        </h2>
      </div>
      <div className="panel">
        {result ? (
          <CommitOutcomeText outcome={result} unverified={statement.balance_source === "UNVERIFIED"} />
        ) : null}
        {!result && readOnly ? <p className="caption">This statement is already committed.</p> : null}
        {readOnly || result !== null ? null : (
          <>
            {blocker ? <p className="caption">{blocker}</p> : null}
            <div>
              <Button
                variant="primary"
                disabled={blocker !== null}
                aria-disabled={committing || undefined}
                onClick={() => void handleCommit()}
              >
                {committing ? "Committing…" : "Commit statement"}
              </Button>
            </div>
          </>
        )}
        {error ? (
          <p className="field-error" role="alert">
            {error}
          </p>
        ) : null}
      </div>
    </section>
  );
}

function CommitOutcomeText({ outcome, unverified }: { outcome: CommitResult; unverified: boolean }) {
  if (outcome.already_committed) {
    return (
      <p className="row-title" role="status">
        This statement was already committed.
      </p>
    );
  }
  const noun = outcome.committed_count === 1 ? "transaction" : "transactions";
  return (
    <div role="status">
      <p className="row-title">{`Committed ${outcome.committed_count} ${noun}`}</p>
      {outcome.snapshot_written ? null : (
        <p className="accounts-warning">
          {unverified
            ? "The closing balance was not checked, because the file does not state one."
            : "The ledger balance does not match this statement's closing balance."}
        </p>
      )}
    </div>
  );
}
