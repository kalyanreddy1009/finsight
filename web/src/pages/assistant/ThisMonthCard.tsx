import type { InsightsSummary } from "../../api/types";
import { LoadError } from "../../components/LoadError";
import { Money } from "../../components/Money";
import { HighlightList } from "../home/HighlightList";
import { NO_HIGHLIGHTS_MESSAGE } from "../home/insightFormat";
import { useInsightsSummary } from "../home/useInsightsSummary";
import { SummariseMonth } from "./SummariseMonth";

interface ThisMonthCardProps {
  aiReady: boolean;
  aiBusy: boolean;
  onBusyChange: (busy: boolean) => void;
  onAiProblem: () => void;
}

function Figure({ label, minor, sign = false }: { label: string; minor: number; sign?: boolean }) {
  return (
    <div className="snapshot-figure">
      <dt className="caption">{label}</dt>
      <dd className="metric">
        <Money minor={minor} whole sign={sign} />
      </dd>
    </div>
  );
}

function Snapshot({ data }: { data: InsightsSummary }) {
  return (
    <>
      <dl className="snapshot-figures">
        <Figure label="Spent" minor={0 - Math.abs(data.expense_minor)} />
        <Figure label="Income" minor={data.income_minor} sign />
        <Figure label="Net" minor={data.net_minor} />
      </dl>
      {data.highlights.length > 0 ? (
        <HighlightList highlights={data.highlights} />
      ) : (
        <p className="caption is-quiet">{NO_HIGHLIGHTS_MESSAGE}</p>
      )}
    </>
  );
}

// The rule-based snapshot is always shown, so the page is useful without a model.
export function ThisMonthCard({ aiReady, aiBusy, onBusyChange, onAiProblem }: ThisMonthCardProps) {
  const loader = useInsightsSummary();
  const { state } = loader;
  return (
    <div className="snapshot-wrap">
      <section className="panel snapshot" aria-labelledby="this-month-heading">
        <h2 id="this-month-heading" className="section-title">
          This month
        </h2>
        {state.status === "loading" ? (
          <p className="caption" role="status">
            Loading this month…
          </p>
        ) : null}
        {state.status === "error" ? (
          <LoadError message="Could not load this month. Check your connection and try again." onRetry={loader.reload} />
        ) : null}
        {state.status === "ready" ? <Snapshot data={state.data} /> : null}
      </section>
      {aiReady ? (
        <SummariseMonth aiBusy={aiBusy} onBusyChange={onBusyChange} onAiProblem={onAiProblem} />
      ) : (
        <p className="caption is-quiet">A written summary is available once the local AI is ready.</p>
      )}
    </div>
  );
}
