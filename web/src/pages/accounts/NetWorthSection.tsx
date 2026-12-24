import { getNetWorthHistory } from "../../api/netWorth";
import type { NetWorthHistory } from "../../api/types";
import { Button } from "../../components/Button";
import { useLoader } from "../../hooks/useLoader";
import { formatWholeRupees } from "../../lib/money";
import { NetWorthChart } from "./NetWorthChart";
import { netWorthCaption } from "./netWorthFormat";

const CACHE_KEY = "net-worth";
const LOAD_ERROR = "Could not load your net worth history.";

// Net worth over the last 12 month-ends, above the account list. It has its own request, so a failure here leaves
// the rest of the Accounts page working.
export function NetWorthSection() {
  const history = useLoader(getNetWorthHistory, CACHE_KEY);
  const state = history.state;
  return (
    <section className="panel worth-card" aria-labelledby="net-worth-heading">
      <h2 id="net-worth-heading" className="section-title">
        Net worth
      </h2>
      {state.status === "loading" ? <NetWorthSkeleton /> : null}
      {state.status === "error" ? <NetWorthError onRetry={history.reload} /> : null}
      {state.status === "ready" ? <NetWorthBody history={state.data} onRetry={history.reload} /> : null}
    </section>
  );
}

function NetWorthBody({ history, onRetry }: { history: NetWorthHistory; onRetry: () => void }) {
  const latest = history.points[history.points.length - 1];
  if (latest === undefined) {
    return <NetWorthError onRetry={onRetry} />;
  }
  return (
    <>
      <p className="hero-figure">{formatWholeRupees(latest.net_worth_minor)}</p>
      <p className="caption">{netWorthCaption(history.points)}</p>
      {history.points.length > 1 ? <NetWorthChart points={history.points} /> : null}
    </>
  );
}

function NetWorthError({ onRetry }: { onRetry: () => void }) {
  return (
    <div className="worth-error" role="alert">
      <p className="caption">{LOAD_ERROR}</p>
      <Button onClick={onRetry}>Try again</Button>
    </div>
  );
}

function NetWorthSkeleton() {
  return (
    <div className="skeleton-stack" aria-busy="true">
      <p className="visually-hidden" role="status">
        Loading your net worth
      </p>
      <div className="skeleton worth-skeleton" aria-hidden="true" />
    </div>
  );
}
