import { useMemo } from "react";
import { getDashboardSummary } from "../../api/dashboard";
import type { DashboardSummary } from "../../api/types";
import { useLoader, type LoadState } from "../../hooks/useLoader";

export type SummaryState =
  | { status: "loading" }
  | { status: "error" }
  | { status: "ready"; summary: DashboardSummary };

// Maps the shared loader state onto the Home summary states.
function toSummaryState(state: LoadState<DashboardSummary>): SummaryState {
  if (state.status === "ready") {
    return { status: "ready", summary: state.data };
  }
  return state.status === "error" ? { status: "error" } : { status: "loading" };
}

// Shows the cached summary at once on a repeat visit, then refreshes it in the background.
export function useDashboardSummary(): { state: SummaryState; reload: () => void } {
  const loader = useLoader(getDashboardSummary, "dashboard");
  const state = useMemo(() => toSummaryState(loader.state), [loader.state]);
  return { state, reload: loader.reload };
}
