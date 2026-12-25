import { useRef, useState } from "react";
import { useNavigate } from "react-router-dom";
import { ApiError } from "../../api/client";
import { discardStatement, type Statement } from "../../api/statements";
import { Button } from "../../components/Button";
import { Dialog } from "../../components/Dialog";
import { hasErrorCode } from "../transactions/transactionErrors";

const COMMITTED_MESSAGE = "This statement was already committed, so it cannot be discarded.";
const FAILED_MESSAGE = "Could not discard the statement. Check your connection and try again.";

interface DiscardStatementProps {
  statement: Statement;
  rowCount: number;
  // Reloads the review, used when the statement was committed meanwhile.
  onChanged: () => void;
}

// Undoes an upload before it is committed. Shown only while the statement is still open for review.
export function DiscardStatement({ statement, rowCount, onChanged }: DiscardStatementProps) {
  const [open, setOpen] = useState(false);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  // Synchronous re-entry guard: a second press before the state update must not send a second discard.
  const inFlight = useRef(false);
  const navigate = useNavigate();

  if (statement.processing_status !== "REVIEW_REQUIRED") {
    return null;
  }

  async function handleDiscard() {
    if (inFlight.current) {
      return;
    }
    inFlight.current = true;
    setBusy(true);
    setError(null);
    try {
      await discardStatement(statement.id);
    } catch (failure) {
      inFlight.current = false;
      setBusy(false);
      if (hasErrorCode(failure, "STATEMENT_COMMITTED")) {
        setError(COMMITTED_MESSAGE);
        onChanged();
        return;
      }
      if (failure instanceof ApiError && failure.status === 404) {
        setOpen(false);
        navigate(".");
        return;
      }
      setError(FAILED_MESSAGE);
      return;
    }
    navigate(".");
  }

  return (
    <div className="accounts-block">
      <Button variant="destructive" onClick={() => setOpen(true)}>
        Discard statement
      </Button>
      <Dialog open={open} title="Discard this statement?" onClose={() => setOpen(false)} busy={busy}>
        <p>{`FinSight removes the uploaded file and its ${rowCount} ${rowCount === 1 ? "row" : "rows"}. Your balances do not change, and you can upload the file again.`}</p>
        {error ? (
          <p className="field-error" role="alert">
            {error}
          </p>
        ) : null}
        <div className="dialog-actions">
          <Button variant="plain" onClick={() => setOpen(false)} disabled={busy}>
            Cancel
          </Button>
          <Button
            variant="destructive-primary"
            aria-disabled={busy || undefined}
            onClick={() => void handleDiscard()}
          >
            {busy ? "Discarding…" : "Discard statement"}
          </Button>
        </div>
      </Dialog>
    </div>
  );
}
