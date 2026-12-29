import type { Statement, StatementImportError } from "../../api/statements";
import { formatMinor } from "../../lib/money";
import { errorLocation, PrintedRow } from "./PrintedRow";

interface ReconciliationWarningProps {
  statement: Pick<Statement, "id" | "statement_kind">;
  difference: number | null;
  importErrors: readonly StatementImportError[];
}

// Shown when the statement does not reconcile or rows failed the running-balance check.
export function ReconciliationWarning({ statement, difference, importErrors }: ReconciliationWarningProps) {
  const off = difference !== null && difference !== 0;
  return (
    <div className="stmt-warning">
      {/* The rows stay outside the alert: pressing a picture button would otherwise read out the whole warning again. */}
      <div className="stmt-warning-text" role="alert">
        <h3 className="row-title">This statement needs a check</h3>
        {off ? (
          <p>
            The rows do not add up to the statement's closing balance. The difference is{" "}
            {formatMinor(Math.abs(difference))}. Check the rows below before you commit.
          </p>
        ) : null}
        {importErrors.length > 0 ? (
          <p>
            {importErrors.length === 1
              ? "One row could not be checked against the running balance:"
              : `${importErrors.length} rows could not be checked against the running balance:`}
          </p>
        ) : null}
      </div>
      {importErrors.length > 0 ? (
        <ol className="error-list">
          {importErrors.map((error) => (
            <li key={error.id}>
              {errorLocation(error)}: {error.error_message}. Expected{" "}
              {minorOrDash(error.expected_running_balance_minor)}, statement states{" "}
              {minorOrDash(error.actual_running_balance_minor)}.
              {error.raw_row_text ? <q className="stmt-raw-row">{error.raw_row_text}</q> : null}
              {canShowPrintedRow(statement, error) ? (
                <PrintedRow statementId={statement.id} error={error} location={errorLocation(error)} />
              ) : null}
            </li>
          ))}
        </ol>
      ) : null}
    </div>
  );
}

// The picture exists only for a bank PDF row that has a page, a row number and the balance the statement states.
function canShowPrintedRow(statement: ReconciliationWarningProps["statement"], error: StatementImportError): boolean {
  return (
    statement.statement_kind === "BANK_PDF" &&
    error.page_number !== null &&
    error.row_index !== null &&
    error.actual_running_balance_minor !== null
  );
}

function minorOrDash(minor: number | null): string {
  return minor === null ? "no balance" : formatMinor(minor);
}
