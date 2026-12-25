import { useState } from "react";
import { Link, useNavigate } from "react-router-dom";
import { listStatements, type Statement, type StatementProcessingStatus } from "../../api/statements";
import type { Account } from "../../api/types";
import { Button } from "../../components/Button";
import { LoadError } from "../../components/LoadError";
import { periodText } from "./format";
import { UploadStatementDialog } from "./UploadStatementDialog";
import { useLoader, type LoadState } from "../../hooks/useLoader";

const STATUS_LABELS: Record<StatementProcessingStatus, string> = {
  UPLOADED: "Uploaded",
  PARSING: "Reading file",
  REVIEW_REQUIRED: "Ready to review",
  APPROVED: "Committed",
  FAILED: "Failed",
};

interface StatementsSectionProps {
  accounts: readonly Account[];
}

export function StatementsSection({ accounts }: StatementsSectionProps) {
  const navigate = useNavigate();
  const [uploadOpen, setUploadOpen] = useState(false);
  const statements = useLoader(() => listStatements(), "statements");
  return (
    <section className="accounts-block" aria-labelledby="statements-heading">
      <div className="accounts-block-head">
        <h2 id="statements-heading" className="section-title">
          Statements
        </h2>
        <Button className="accounts-btn-sm" onClick={() => setUploadOpen(true)}>
          Upload statement
        </Button>
      </div>
      <div className="panel">
        <StatementList state={statements.state} onRetry={statements.reload} />
      </div>
      <UploadStatementDialog
        open={uploadOpen}
        accounts={accounts}
        onClose={() => setUploadOpen(false)}
        onUploaded={(statementId) => navigate(`?statement=${encodeURIComponent(statementId)}`)}
      />
    </section>
  );
}

interface StatementListProps {
  state: LoadState<Statement[]>;
  onRetry: () => void;
}

function StatementList({ state, onRetry }: StatementListProps) {
  if (state.status === "loading") {
    return (
      <p className="empty-state" role="status">
        Loading statements…
      </p>
    );
  }
  if (state.status === "error") {
    return <LoadError message="Could not load statements. Check your connection and try again." onRetry={onRetry} />;
  }
  if (state.data.length === 0) {
    return <p className="caption">No statements uploaded yet. Upload a CSV or PDF statement to review its transactions.</p>;
  }
  return (
    <ul className="accounts-list">
      {state.data.map((statement) => (
        <li className="statement-row" key={statement.id}>
          <div className="account-main">
            <span className="row-title">{statement.original_filename}</span>
            <span className="caption">
              {periodText(statement.statement_start_date, statement.statement_end_date)}
            </span>
          </div>
          <span className="status-text">{STATUS_LABELS[statement.processing_status]}</span>
          <Link
            className="btn btn-plain accounts-btn-sm"
            to={`?statement=${encodeURIComponent(statement.id)}`}
            aria-label={`Review ${statement.original_filename}`}
          >
            Review
          </Link>
        </li>
      ))}
    </ul>
  );
}
