import type { ReviewStatement, StatementImportError, StatementRow } from "../../api/statements";
import { Money } from "../../components/Money";
import { formatMinor } from "../../lib/money";
import { DownloadOriginal } from "./DownloadOriginal";
import { periodText } from "./format";
import { ReconciliationWarning } from "./ReconciliationWarning";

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
  const unverified = statement.balance_source === "UNVERIFIED";
  // The opening balance comes from the first row, which can state a balance when the last row does not.
  const openingUnknown = unverified && (rows[0]?.stated_balance_minor ?? null) === null;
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
              {openingUnknown ? "Not in the file" : <Money minor={statement.opening_balance_minor} />}
            </dd>
          </div>
          <div className="summary-metric">
            <dt className="caption">Closing balance</dt>
            <dd className="metric">
              {unverified ? "Not in the file" : <Money minor={statement.closing_balance_minor} />}
            </dd>
          </div>
        </dl>
        <dl className="summary-list">
          <SummaryItem label="Account" value={statement.account_name} />
          <SummaryItem label="File" value={statement.original_filename} />
          <SummaryItem label="Period" value={periodText(statement.statement_start_date, statement.statement_end_date)} />
          <SummaryItem
            label="Rows"
            value={`${rows.length} in total, ${pending} pending, ${duplicates} duplicate, ${rejected} rejected`}
          />
          <SummaryItem
            label="Reconciliation"
            value={unverified ? "Not checked: the file states no closing balance" : reconciliationText(difference)}
          />
        </dl>
        {unverified && statement.processing_status === "REVIEW_REQUIRED" ? (
          <p className="accounts-warning">
            FinSight cannot tell if rows are missing. Compare the rows with your bank before you commit.
          </p>
        ) : null}
        {needsCheck ? <ReconciliationWarning statement={statement} difference={difference} importErrors={importErrors} /> : null}
        <DownloadOriginal statement={statement} />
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
