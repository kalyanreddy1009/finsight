import type { DashboardSummary } from "../api/types";
import { useDocumentTitle } from "../hooks/useDocumentTitle";
import { HomeLoadError, HomeSkeleton } from "./home/HomeStates";
import { InsightsSection } from "./home/InsightsSection";
import { ReviewRow, UpcomingBills } from "./home/UpcomingBills";
import { KpiTiles } from "./home/KpiTiles";
import { SafeToSpend } from "./home/SafeToSpend";
import { useDashboardSummary } from "./home/useDashboardSummary";

const TODAY_FORMAT = new Intl.DateTimeFormat("en-IN", { weekday: "long", day: "numeric", month: "long" });

export function HomePage() {
  useDocumentTitle("Home");
  const { state, reload } = useDashboardSummary();
  return (
    <div className="home">
      <header className="home-header">
        <h1 className="large-title">Home</h1>
        <p className="footnote home-date">{TODAY_FORMAT.format(new Date())}</p>
      </header>
      {state.status === "loading" ? <HomeSkeleton /> : null}
      {state.status === "error" ? <HomeLoadError onRetry={reload} /> : null}
      {state.status === "ready" ? <HomeContent summary={state.summary} /> : null}
    </div>
  );
}

function HomeContent({ summary }: { summary: DashboardSummary }) {
  // home.css lays these tiles out as the bento grid; data-enter opts them into the entrance.
  return (
    <div className="home-content" data-enter>
      <SafeToSpend safe={summary.safe_to_spend} />
      <KpiTiles
        netWorthMinor={summary.net_worth_minor}
        monthExpenseMinor={summary.month_expense_minor}
        monthIncomeMinor={summary.month_income_minor}
      />
      <InsightsSection />
      <UpcomingBills bills={summary.upcoming_bills} />
      <ReviewRow pendingCount={summary.pending_review_count} />
    </div>
  );
}
