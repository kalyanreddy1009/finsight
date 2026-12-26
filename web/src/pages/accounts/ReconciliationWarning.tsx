import type { StatementImportError } from "../../api/statements";
import { formatMinor } from "../../lib/money";

interface ReconciliationWarningProps {
  difference: number | null;
  importErrors: readonly StatementImportError[];
}

// Shown when the statement does not reconcile or rows failed the running-balance check.
export function ReconciliationWarning({ difference, importErrors }: ReconciliationWarningProps) {
  const off = difference !== null && difference !== 0;
  return (
    <div className="stmt-warning" role="alert">
      <h3 className="row-title">This statement needs a check</h3>
      {off ? (
        <p>
          The rows do not add up to the statement's closing balance. The difference is{" "}
          {formatMinor(Math.abs(difference))}. Check the rows below before you commit.
        </p>
      ) : null}
      {importErrors.length > 0 ? (
        <>
          <p>
            {importErrors.length === 1
              ? "One row could not be checked against the running balance:"
              : `${importErrors.length} rows could not be checked against the running balance:`}
          </p>
          <ol className="error-list">
            {importErrors.map((error) => (
              <li key={error.id}>
                {errorLocation(error)}: {error.error_message}. Expected{" "}
                {minorOrDash(error.expected_running_balance_minor)}, statement states{" "}
                {minorOrDash(error.actual_running_balance_minor)}.
                {error.raw_row_text ? <q className="stmt-raw-row">{error.raw_row_text}</q> : null}
              </li>
            ))}
          </ol>
        </>
      ) : null}
    </div>
  );
}

// "Page 2, statement row 38". Rows are stored from 0 and counted through the whole statement, not per page.
function errorLocation(error: StatementImportError): string {
  const page = error.page_number === null ? null : `Page ${error.page_number}`;
  if (error.row_index === null) {
    return page === null ? "Unknown row" : `${page}, unknown row`;
  }
  const row = `row ${error.row_index + 1}`;
  return page === null ? `Statement ${row}` : `${page}, statement ${row}`;
}

function minorOrDash(minor: number | null): string {
  return minor === null ? "no balance" : formatMinor(minor);
}
