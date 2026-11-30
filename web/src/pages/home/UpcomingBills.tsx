import type { CSSProperties } from "react";
import { Link } from "react-router-dom";
import type { UpcomingBill } from "../../api/types";
import { ChevronIcon } from "../../components/icons";
import { formatMinor } from "../../lib/money";

const DUE_DATE_FORMAT = new Intl.DateTimeFormat("en-IN", { day: "numeric", month: "short", timeZone: "UTC" });
const DUE_SOON_DAYS = 3;
const MS_PER_DAY = 86_400_000;

function formatDueDate(isoDate: string): string {
  return DUE_DATE_FORMAT.format(new Date(`${isoDate}T00:00:00Z`));
}

// Whole calendar days from today (local date) to the due date; negative once past. Both sides are UTC midnights,
// so daylight saving never shifts the count.
function daysUntilDue(isoDate: string, today: Date): number {
  const todayUtc = Date.UTC(today.getFullYear(), today.getMonth(), today.getDate());
  return Math.round((Date.parse(`${isoDate}T00:00:00Z`) - todayUtc) / MS_PER_DAY);
}

export function UpcomingBills({ bills }: { bills: UpcomingBill[] }) {
  const today = new Date();
  return (
    <section className="card bills-card" aria-labelledby="upcoming-bills-heading" style={{ "--i": 4 } as CSSProperties}>
      <h2 id="upcoming-bills-heading" className="eyebrow">
        Upcoming Bills
      </h2>
      {bills.length === 0 ? (
        <div className="empty-block">
          <p className="empty-state">No bills are due in the next week. Recurring bills appear here once they are recorded.</p>
          <Link to="/transactions" className="btn btn-secondary">
            Open Transactions
          </Link>
        </div>
      ) : (
        <ul className="bill-timeline">
          {bills.map((bill) => {
            const days = daysUntilDue(bill.next_expected_date, today);
            const dueSoon = days >= 0 && days <= DUE_SOON_DAYS;
            return (
              <li key={bill.id} className={dueSoon ? "bill-row is-due-soon" : "bill-row"}>
                <span className="inset bill-date num">
                  <span className="visually-hidden">Due </span>
                  {formatDueDate(bill.next_expected_date)}
                </span>
                <div className="bill-main">
                  <p className="headline">{bill.merchant_name}</p>
                  {dueSoon ? <p className="footnote bill-soon">Due soon</p> : null}
                </div>
                <p className="bill-amount num">{formatMinor(-bill.expected_amount_minor)}</p>
              </li>
            );
          })}
        </ul>
      )}
    </section>
  );
}

export function ReviewRow({ pendingCount }: { pendingCount: number }) {
  const detail =
    pendingCount === 0
      ? "Nothing to review"
      : `${pendingCount} ${pendingCount === 1 ? "transaction" : "transactions"} to review`;
  return (
    <Link to="/transactions" className="card review-row" style={{ "--i": 6 } as CSSProperties}>
      <span className="headline">Review</span>
      <span className="footnote">{detail}</span>
      <ChevronIcon className="row-chevron" />
    </Link>
  );
}
