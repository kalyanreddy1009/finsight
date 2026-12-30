import { useEffect, useRef, type ReactNode } from "react";
import type { CloudStatus } from "../../api/types";
import { Button } from "../../components/Button";
import { CloudReviewDialog } from "./CloudReviewDialog";
import { InsightResult } from "./SummariseMonth";
import { useCloudReview } from "./useCloudReview";

interface CloudReviewCardProps {
  status: CloudStatus;
  // True while any AI request runs, this card's own included.
  aiBusy: boolean;
  onBusyChange: (busy: boolean) => void;
}

function CardFrame({ children }: { children: ReactNode }) {
  return (
    <section className="panel ai-notice ai-cloud" aria-labelledby="cloud-review-heading">
      <h2 id="cloud-review-heading" className="section-title">
        Cloud review
      </h2>
      {children}
    </section>
  );
}

// The optional cloud review. It does not depend on the local AI.
export function CloudReviewCard({ status, aiBusy, onBusyChange }: CloudReviewCardProps) {
  if (!status.configured) {
    return (
      <CardFrame>
        <p>
          To turn it on, set <code className="ai-command">FINSIGHT_CLOUD_AI_KEY</code> on the server and restart it.
        </p>
      </CardFrame>
    );
  }
  return <CloudReview status={status} aiBusy={aiBusy} onBusyChange={onBusyChange} />;
}

function CloudReview({ status, aiBusy, onBusyChange }: CloudReviewCardProps) {
  const flow = useCloudReview(onBusyChange);
  const headingRef = useRef<HTMLHeadingElement>(null);
  const { result } = flow;

  // Runs after the dialog's own effect has returned focus to the button, so the result wins.
  useEffect(() => {
    if (result !== null) {
      headingRef.current?.focus();
    }
  }, [result]);

  return (
    <>
      <CardFrame>
        <p>
          Ask {status.provider_name} to comment on rounded monthly totals. You see exactly what would be sent first.
        </p>
        <Button variant="secondary" onClick={flow.open} disabled={aiBusy && !flow.sending}>
          Review what would be sent
        </Button>
        {result !== null ? (
          <>
            <InsightResult insight={result.insight} className="ai-result" headingRef={headingRef} />
            <p className="caption is-quiet">Written by {result.provider_name} from rounded totals.</p>
          </>
        ) : null}
      </CardFrame>
      {/* Outside the card, so the card's text styles do not reach into the dialog. */}
      <CloudReviewDialog key={flow.opening} flow={flow} />
    </>
  );
}
