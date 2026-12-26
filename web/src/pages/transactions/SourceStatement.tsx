import { useEffect, useState } from "react";
import { Link } from "react-router-dom";
import { getTransactionStatement, type SourceStatementRef } from "../../api/transactions";

interface SourceStatementProps {
  transactionId: string;
  // Called when the link is selected, so the dialog holding it can close.
  onSelect: () => void;
  // A change is being saved: leaving now would hide a failure.
  busy?: boolean;
}

interface Loaded {
  transactionId: string;
  statement: SourceStatementRef | null;
}

// The "Statement" row of the transaction details: a link to the review of the statement it was imported from.
export function SourceStatement({ transactionId, onSelect, busy = false }: SourceStatementProps) {
  const [loaded, setLoaded] = useState<Loaded | null>(null);

  useEffect(() => {
    // Set on cleanup, so a late answer for a transaction opened earlier is dropped.
    let stale = false;
    async function load() {
      try {
        const statement = await getTransactionStatement(transactionId);
        if (!stale) {
          setLoaded({ transactionId, statement });
        }
      } catch {
        // Deliberately silent: the link is a convenience, and the details are complete without it.
      }
    }
    void load();
    return () => {
      stale = true;
    };
  }, [transactionId]);

  const statement = loaded?.transactionId === transactionId ? loaded.statement : null;
  if (statement === null) {
    return null;
  }
  return (
    <div>
      <dt className="caption">Statement</dt>
      <dd>
        <Link
          className="btn btn-plain"
          to={`/accounts?statement=${encodeURIComponent(statement.id)}`}
          aria-disabled={busy || undefined}
          onClick={(event) => {
            if (busy) {
              event.preventDefault();
              return;
            }
            onSelect();
          }}
        >
          {`From ${statement.original_filename}`}
        </Link>
      </dd>
    </div>
  );
}
