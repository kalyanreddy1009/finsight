import type { DashboardSummary } from "../api/types";
import { PageHeader } from "../components/PageHeader";
import { useDocumentTitle } from "../hooks/useDocumentTitle";
import { HomeLoadError, HomeSkeleton } from "./home/HomeStates";
import { InsightsSection } from "./home/InsightsSection";
import { Runway } from "./home/Runway";
import { ThisMonth } from "./home/ThisMonth";
import { ReminderRow, ReviewRow, UpcomingBills } from "./home/UpcomingBills";
import { useDashboardSummary } from "./home/useDashboardSummary";

const TODAY_FORMAT = new Intl.DateTimeFormat("en-IN", { weekday: "long", day: "numeric", month: "long" });

// "Tuesday, 1 December": en-IN puts no comma after the weekday.
function todayLabel(): string {
  const parts = TODAY_FORMAT.formatToParts(new Date());
  const get = (type: string) => parts.find((part) => part.type === type)?.value ?? "";
  return `${get("weekday")}, ${get("day")} ${get("month")}`;
}

export function HomePage() {
  useDocumentTitle("Home");
  const { state, reload } = useDashboardSummary();
  return (
    <div className="home">
      <PageHeader title="Home" meta={todayLabel()} />
      {state.status === "loading" ? <HomeSkeleton /> : null}
      {state.status === "error" ? <HomeLoadError onRetry={reload} /> : null}
      {state.status === "ready" ? <HomeContent summary={state.summary} /> : null}
    </div>
  );
}

function HomeContent({ summary }: { summary: DashboardSummary }) {
  // An older backend omits overdue_bills; absent means none.
  const overdue = summary.overdue_bills ?? [];
  return (
    <>
      <ReviewRow pendingCount={summary.pending_review_count} />
      <ReminderRow overdue={overdue} upcoming={summary.upcoming_bills} />
      <div className="home-grid">
        <Runway safe={summary.safe_to_spend} asOf={summary.as_of} bills={summary.upcoming_bills} />
        <ThisMonth
          netWorthMinor={summary.net_worth_minor}
          monthExpenseMinor={summary.month_expense_minor}
          monthIncomeMinor={summary.month_income_minor}
        />
        <UpcomingBills bills={summary.upcoming_bills} overdue={overdue} asOf={summary.as_of} />
        <InsightsSection />
      </div>
    </>
  );
}
