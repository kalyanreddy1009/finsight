import { Button } from "../../components/Button";

// Shapes that match the loaded layout (Runway, This month, Coming up), so nothing jumps when data arrives.
export function HomeSkeleton() {
  return (
    <div className="home-grid" aria-busy="true">
      <p className="visually-hidden" role="status">
        Loading your summary
      </p>
      <div className="home-skeleton home-skeleton-runway" aria-hidden="true" />
      <div className="home-skeleton home-skeleton-month" aria-hidden="true" />
      <div className="home-skeleton home-skeleton-bills" aria-hidden="true" />
    </div>
  );
}

export function HomeLoadError({ onRetry }: { onRetry: () => void }) {
  return (
    <div className="panel notice" role="alert">
      <p>Could not load your summary. Check your connection and try again.</p>
      <Button variant="secondary" onClick={onRetry}>
        Try Again
      </Button>
    </div>
  );
}
