import type { ReviewStatement, StatementImportError, StatementRow } from "../../api/statements";
import { Money } from "../../components/Money";
import { formatMinor } from "../../lib/money";
import { periodText } from "./format";
import { ReconciliationWarning } from "./ReconciliationWarning";

const SCAN_REVIEW_NOTICE =
  "This statement was read from a scan. Dates and descriptions can be misread, so compare every row with the original before you approve it.";

interface StatementSummaryProps {
  statement: ReviewStatement;
  rows: readonly StatementRow[];
  importErrors: readonly StatementImportError[];
}

export function StatementSummary({ statement, rows, importErrors }: StatementSummaryProps) {
  const pending = rows.filter((row) => row.row_status === "PENDING_REVIEW").length;
  const duplicates = rows.filter((row) => row.row_status === "DUPLICATE").length;
  const rejected = rows.filter((row) => row.row_status === "REJECTED").length;
  const difference = statement.reconciliation_diff_minor;
  const needsCheck = (difference !== null && difference !== 0) || importErrors.length > 0;
  return (
    <section className="accounts-block" aria-labelledby="summary-heading">
      <div className="accounts-block-head">
        <h2 id="summary-heading" className="section-title">
          Summary
        </h2>
      </div>
      <div className="panel">
        <dl className="summary-metrics">
          <div className="summary-metric">
            <dt className="caption">Opening balance</dt>
            <dd className="metric">
              <Money minor={statement.opening_balance_minor} />
            </dd>
          </div>
          <div className="summary-metric">
            <dt className="caption">Closing balance</dt>
            <dd className="metric">
              <Money minor={statement.closing_balance_minor} />
            </dd>
          </div>
        </dl>
        <dl className="summary-list">
          <SummaryItem label="File" value={statement.original_filename} />
          <SummaryItem label="Period" value={periodText(statement.statement_start_date, statement.statement_end_date)} />
          <SummaryItem
            label="Rows"
            value={`${rows.length} in total, ${pending} pending, ${duplicates} duplicate, ${rejected} rejected`}
          />
          <SummaryItem label="Reconciliation" value={reconciliationText(difference)} />
        </dl>
        {statement.read_from_scan && statement.processing_status === "REVIEW_REQUIRED" ? (
          <div className="card notice">
            <p>{SCAN_REVIEW_NOTICE}</p>
          </div>
        ) : null}
        {needsCheck ? <ReconciliationWarning difference={difference} importErrors={importErrors} /> : null}
      </div>
    </section>
  );
}

function reconciliationText(difference: number | null): string {
  if (difference === null) {
    return "Not checked yet";
  }
  if (difference === 0) {
    return "Matches the closing balance";
  }
  return `Differs by ${formatMinor(Math.abs(difference))}`;
}

function SummaryItem({ label, value }: { label: string; value: string }) {
  return (
    <div className="summary-item">
      <dt className="caption">{label}</dt>
      <dd>{value}</dd>
    </div>
  );
}
