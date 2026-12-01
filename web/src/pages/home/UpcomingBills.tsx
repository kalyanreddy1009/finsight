import { Link } from "react-router-dom";
import type { UpcomingBill } from "../../api/types";
import { ChevronIcon } from "../../components/icons";
import { Money } from "../../components/Money";

const DUE_DATE_FORMAT = new Intl.DateTimeFormat("en-IN", { day: "numeric", month: "short", timeZone: "UTC" });
const DUE_SOON_DAYS = 3;
const MAX_BILLS = 5;
const MS_PER_DAY = 86_400_000;
const REVIEW_HREF = "/transactions?review=1";

function formatDueDate(isoDate: string): string {
  return DUE_DATE_FORMAT.format(new Date(`${isoDate}T00:00:00Z`));
}

// Whole calendar days from the summary's as-of date to the due date; negative once past.
function daysUntilDue(isoDate: string, asOf: string): number {
  return Math.round((Date.parse(`${isoDate}T00:00:00Z`) - Date.parse(`${asOf}T00:00:00Z`)) / MS_PER_DAY);
}

export function UpcomingBills({ bills, asOf }: { bills: UpcomingBill[]; asOf: string }) {
  return (
    <section className="panel bills-panel" aria-labelledby="upcoming-bills-heading">
      <h2 id="upcoming-bills-heading" className="section-title">
        Coming up
      </h2>
      {bills.length === 0 ? (
        <p className="caption">No bills in the next 30 days.</p>
      ) : (
        <ul className="bill-list">
          {bills.slice(0, MAX_BILLS).map((bill) => {
            const days = daysUntilDue(bill.next_expected_date, asOf);
            const dueSoon = days >= 0 && days <= DUE_SOON_DAYS;
            return (
              <li key={bill.id} className={dueSoon ? "bill-row is-due-soon" : "bill-row"}>
                <span className="caption bill-date">
                  <span className="visually-hidden">{dueSoon ? "Due soon: " : "Due "}</span>
                  {formatDueDate(bill.next_expected_date)}
                </span>
                <span className="row-title bill-name">{bill.merchant_name}</span>
                <span className="bill-amount">
                  <Money minor={-bill.expected_amount_minor} />
                </span>
              </li>
            );
          })}
        </ul>
      )}
      <Link to="/plan" className="caption bill-all">
        All bills
      </Link>
    </section>
  );
}

// One slim inline row under the page header; renders nothing when there is nothing to review.
export function ReviewRow({ pendingCount }: { pendingCount: number }) {
  if (pendingCount <= 0) return null;
  const detail = `${pendingCount} ${pendingCount === 1 ? "transaction" : "transactions"} to review`;
  return (
    <Link to={REVIEW_HREF} className="home-review">
      <span className="home-review-dot" aria-hidden="true" />
      <span className="row-title">{detail}</span>
      <ChevronIcon className="home-review-chevron" />
    </Link>
  );
}
