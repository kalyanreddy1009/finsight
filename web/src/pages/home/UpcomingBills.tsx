import { Link } from "react-router-dom";
import type { UpcomingBill } from "../../api/types";
import { ChevronIcon } from "../../components/icons";
import { Money } from "../../components/Money";
import { formatMinor } from "../../lib/money";

const DUE_DATE_FORMAT = new Intl.DateTimeFormat("en-IN", { day: "numeric", month: "short", timeZone: "UTC" });
const DUE_SOON_DAYS = 3;
const MAX_BILLS = 5;
const MS_PER_DAY = 86_400_000;
const REVIEW_HREF = "/transactions?review=1";
const PLAN_HREF = "/plan";

function formatDueDate(isoDate: string): string {
  return DUE_DATE_FORMAT.format(new Date(`${isoDate}T00:00:00Z`));
}

// Whole calendar days from the summary's as-of date to the due date; negative once past.
function daysUntilDue(isoDate: string, asOf: string): number {
  return Math.round((Date.parse(`${isoDate}T00:00:00Z`) - Date.parse(`${asOf}T00:00:00Z`)) / MS_PER_DAY);
}

function plural(count: number, one: string, many: string): string {
  return count === 1 ? one : many;
}

// Relative to the as-of date: how late an overdue bill is, or when a bill that is not yet overdue falls due.
function dueCaption(days: number): string {
  if (days < 0) {
    return `Overdue by ${-days} ${plural(-days, "day", "days")}`;
  }
  if (days === 0) {
    return "Today";
  }
  if (days === 1) {
    return "Tomorrow";
  }
  return `In ${days} days`;
}

function dueLabelPrefix(days: number): string {
  if (days < 0) {
    return "Overdue: ";
  }
  return days <= DUE_SOON_DAYS ? "Due soon: " : "Due ";
}

function BillRow({ bill, asOf }: { bill: UpcomingBill; asOf: string }) {
  const days = daysUntilDue(bill.next_expected_date, asOf);
  const warn = days <= DUE_SOON_DAYS;
  return (
    <li className={warn ? "bill-row is-due-soon" : "bill-row"}>
      <span className="caption bill-date">
        <span className="visually-hidden">{dueLabelPrefix(days)}</span>
        {formatDueDate(bill.next_expected_date)}
      </span>
      <span className="bill-main">
        <span className="row-title bill-name">{bill.merchant_name}</span>
        <span className="caption bill-caption">{dueCaption(days)}</span>
      </span>
      <span className="bill-amount">
        <Money minor={-bill.expected_amount_minor} />
      </span>
    </li>
  );
}

export function UpcomingBills({
  bills,
  overdue,
  asOf,
}: {
  bills: UpcomingBill[];
  overdue: UpcomingBill[];
  asOf: string;
}) {
  const listed = [...overdue, ...bills];
  const shown = listed.slice(0, MAX_BILLS);
  const hidden = listed.length - shown.length;
  return (
    <section className="panel bills-panel" aria-labelledby="upcoming-bills-heading">
      <h2 id="upcoming-bills-heading" className="section-title">
        Coming up
      </h2>
      {listed.length === 0 ? (
        <p className="caption">No bills in the next 7 days.</p>
      ) : (
        <ul className="bill-list">
          {shown.map((bill) => (
            <BillRow key={bill.id} bill={bill} asOf={asOf} />
          ))}
        </ul>
      )}
      <Link to={PLAN_HREF} className="caption bill-all">
        {hidden > 0 ? `All bills (${hidden} more)` : "All bills"}
      </Link>
    </section>
  );
}

// Wording for the overdue and upcoming counts. Plain words, so the meaning does not depend on colour.
function reminderDetail(overdueCount: number, upcomingCount: number): string {
  const upcomingText = `${upcomingCount} ${plural(upcomingCount, "bill", "bills")} due in the next 7 days`;
  if (overdueCount === 0) {
    return upcomingText;
  }
  const overdueText = `${overdueCount} ${plural(overdueCount, "bill", "bills")} overdue`;
  return upcomingCount === 0 ? overdueText : `${overdueText}, ${upcomingCount} due in the next 7 days`;
}

// One slim inline row under the review row; renders nothing when no bill is overdue or due within 7 days.
export function ReminderRow({ overdue, upcoming }: { overdue: UpcomingBill[]; upcoming: UpcomingBill[] }) {
  if (overdue.length === 0 && upcoming.length === 0) return null;
  const total = [...overdue, ...upcoming].reduce((sum, bill) => sum + bill.expected_amount_minor, 0);
  const detail = `${reminderDetail(overdue.length, upcoming.length)} · ${formatMinor(total)}`;
  return (
    <Link to={PLAN_HREF} className="home-review home-reminder">
      <span className="home-review-dot" aria-hidden="true" />
      <span className="row-title home-reminder-text">{detail}</span>
      <ChevronIcon className="home-review-chevron" />
    </Link>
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
