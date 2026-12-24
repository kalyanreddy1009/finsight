import type { InsightsSummary } from "../../api/types";
import { LoadError } from "../../components/LoadError";
import { CategorySpend } from "./CategorySpend";
import { HighlightList } from "./HighlightList";
import { NO_HIGHLIGHTS_MESSAGE } from "./insightFormat";
import { TrendChart } from "./TrendChart";
import { useInsightsSummary } from "./useInsightsSummary";

// Loads on its own, so a slow or failed insights request never holds back the Runway. Its children are grid items of
// the Home grid (no wrapper), so Where it went, Six months and Highlights sit in the page layout.
export function InsightsSection() {
  const loader = useInsightsSummary();
  const { state } = loader;
  if (state.status === "loading") {
    return <InsightsSkeleton />;
  }
  if (state.status === "error") {
    return (
      <div className="home-span-full">
        <LoadError message="Could not load your insights. Check your connection and try again." onRetry={loader.reload} />
      </div>
    );
  }
  return <InsightCards summary={state.data} />;
}

function InsightCards({ summary }: { summary: InsightsSummary }) {
  return (
    <>
      <CategorySpend categories={summary.categories} split={summary.split} />
      <TrendChart summary={summary} />
      <HighlightsSection highlights={summary.highlights} />
    </>
  );
}

// Highlights sit directly on the page: a heading and a list, no panel.
function HighlightsSection({ highlights }: { highlights: InsightsSummary["highlights"] }) {
  return (
    <section className="home-highlights" aria-labelledby="highlights-heading">
      <h2 id="highlights-heading" className="section-title">
        Highlights
      </h2>
      {highlights.length > 0 ? <HighlightList highlights={highlights} /> : <p className="caption">{NO_HIGHLIGHTS_MESSAGE}</p>}
    </section>
  );
}

function InsightsSkeleton() {
  return (
    <>
      <p className="visually-hidden" role="status">
        Loading your insights
      </p>
      <div className="home-skeleton home-skeleton-category" aria-hidden="true" />
      <div className="home-skeleton home-skeleton-trend" aria-hidden="true" />
    </>
  );
}
