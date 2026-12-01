import type { AiState } from "./useAiStatus";

type PillTone = "ready" | "warning" | "checking";

function describe(state: AiState): { tone: PillTone; label: string } {
  switch (state.kind) {
    case "loading":
      return { tone: "checking", label: "Checking the local AI…" };
    case "ready":
      return { tone: "ready", label: `On this device · ${state.model}` };
    case "missing":
      return { tone: "warning", label: "Model not installed" };
    case "down":
    case "error":
      return { tone: "warning", label: "Assistant offline" };
  }
}

// The honest one-line status in the page header. The guidance for fixing a problem lives in StatusCard.
export function StatusPill({ state }: { state: AiState }) {
  const { tone, label } = describe(state);
  return (
    <p className="ai-pill caption" role="status">
      <span className={`ai-dot ai-dot-${tone}`} aria-hidden="true" />
      <span>{label}</span>
    </p>
  );
}
