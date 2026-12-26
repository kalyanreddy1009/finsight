import type { StatementRow } from "../../api/statements";
import type { Category } from "../../api/types";
import { Button } from "../../components/Button";
import type { RowActions } from "./useRowActions";
import { StatementRowItem } from "./StatementRowItem";

interface StatementRowsProps {
  rows: readonly StatementRow[];
  categories: readonly Category[];
  readOnly: boolean;
  fromScan: boolean;
  // A scan under review must be confirmed against the original before rows are approved in bulk.
  scanUnconfirmed: boolean;
  actions: RowActions;
}

const SCAN_HINT_ID = "approve-all-scan-hint";

export function StatementRows({ rows, categories, readOnly, fromScan, scanUnconfirmed, actions }: StatementRowsProps) {
  const pending = rows.filter((row) => row.row_status === "PENDING_REVIEW").length;
  const approving = actions.progress !== null;
  const bulkBlocked = scanUnconfirmed && !readOnly;
  return (
    <section className="accounts-block" aria-labelledby="rows-heading">
      <div className="accounts-block-head">
        <h2 id="rows-heading" className="section-title">
          Transactions ({rows.length})
        </h2>
        {readOnly ? null : (
          <Button
            className="accounts-btn-sm"
            onClick={() => void actions.approveAll(rows)}
            disabled={approving || pending === 0 || bulkBlocked}
            aria-describedby={bulkBlocked ? SCAN_HINT_ID : undefined}
          >
            {approving ? "Approving…" : "Approve all pending"}
          </Button>
        )}
      </div>
      <div className="panel">
        {bulkBlocked ? (
          <p id={SCAN_HINT_ID} className="caption">
            Confirm the scan check above first.
          </p>
        ) : null}
        {actions.progress ? (
          <p className="caption" role="status">
            Approved {actions.progress.done} of {actions.progress.total}…
          </p>
        ) : null}
        {actions.error ? (
          <p className="field-error" role="alert">
            {actions.error}
          </p>
        ) : null}
        <ul className="accounts-list">
          {rows.map((row) => (
            <StatementRowItem
              key={row.id}
              row={row}
              categories={categories}
              readOnly={readOnly}
              fromScan={fromScan}
              actions={actions}
            />
          ))}
        </ul>
      </div>
    </section>
  );
}
