import type { ReviewStatement } from "../../api/statements";
import { formatMinor } from "../../lib/money";

const SCAN_NOTICE =
  "This statement was read from a scan. Text recognition can misread dates and descriptions or miss a faint row, so compare it with the original before you approve anything.";

// A scanned statement still awaiting review needs the person to confirm it against the original.
export function isScanUnderReview(statement: ReviewStatement): boolean {
  return statement.read_from_scan && statement.processing_status === "REVIEW_REQUIRED";
}

interface ScanCheckProps {
  statement: ReviewStatement;
  checked: boolean;
  onCheckedChange: (checked: boolean) => void;
}

// Shown between the summary and the rows, only for a scan under review.
export function ScanCheck({ statement, checked, onCheckedChange }: ScanCheckProps) {
  if (!isScanUnderReview(statement)) {
    return null;
  }
  const opening = formatMinor(statement.opening_balance_minor);
  const closing = formatMinor(statement.closing_balance_minor);
  return (
    <section className="accounts-block" aria-label="Scan check">
      <div className="panel">
        <div className="card notice">
          <p>{SCAN_NOTICE}</p>
        </div>
        <label className="switch-row">
          {`The rows, the opening balance of ${opening} and the closing balance of ${closing} match the original.`}
          <input
            type="checkbox"
            role="switch"
            className="switch"
            checked={checked}
            onChange={(event) => onCheckedChange(event.target.checked)}
          />
        </label>
      </div>
    </section>
  );
}
