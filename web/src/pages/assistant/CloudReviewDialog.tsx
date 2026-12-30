import { useEffect, useRef } from "react";
import type { CloudPreview, CloudProvider } from "../../api/types";
import { Button } from "../../components/Button";
import { Dialog } from "../../components/Dialog";
import { formatWholeRupees } from "../../lib/money";
import { CloudPayload } from "./CloudPayload";
import type { CloudReviewFlow, SendState } from "./useCloudReview";

const PROVIDER_NOTES: Record<CloudProvider, string> = {
  gemini: "On Google's free tier, Google may use this to improve its products, and its reviewers may read it. On the paid tier it does not.",
  openai: "OpenAI can keep requests for up to 30 days to check for abuse.",
};
const DEFAULT_ROUNDING_INR = 500;
const EXPIRED_MESSAGE = "This preview has expired. Review again to get a new one.";
const MAY_HAVE_SENT = "The request may already have been sent.";
const CAN_RESEND = "You can send the same request again.";
const SENT_EARLIER = "An earlier request may already have been sent.";

// What went wrong with this preview, and whether it may have left the computer anyway.
function problemText(send: SendState, expired: boolean, mayHaveSent: boolean): string {
  const resendable = !expired && (send.kind === "lost" || send.kind === "waiting");
  const parts = [
    send.kind === "stale" || resendable ? send.message : "",
    mayHaveSent ? MAY_HAVE_SENT : "",
    send.kind === "lost" && !expired ? CAN_RESEND : "",
    expired && send.kind !== "sending" && send.kind !== "stale" ? EXPIRED_MESSAGE : "",
  ];
  return parts.filter((part) => part !== "").join(" ");
}

export function CloudReviewDialog({ flow }: { flow: CloudReviewFlow }) {
  const { review } = flow;
  return (
    <Dialog open={review.phase !== "closed"} title="Review before sending" onClose={flow.close} busy={flow.sending}>
      {review.phase === "loading" ? (
        <p className="caption" role="status">
          Preparing what would be sent. {flow.sentEarlier ? SENT_EARLIER : "Nothing has been sent."}
        </p>
      ) : null}
      {review.phase === "failed" ? (
        <>
          <p className="caption ai-error" role="alert">
            {review.message}
          </p>
          {flow.sentEarlier ? <p className="caption">{SENT_EARLIER}</p> : null}
          <div className="dialog-actions">
            <Button variant="plain" onClick={flow.close}>
              Cancel
            </Button>
            <Button variant="primary" onClick={flow.reviewAgain}>
              Review again
            </Button>
          </div>
        </>
      ) : null}
      {review.phase === "ready" ? (
        <Review
          key={review.key}
          preview={review.preview}
          send={review.send}
          mayHaveSent={review.mayHaveSent}
          flow={flow}
        />
      ) : null}
    </Dialog>
  );
}

interface ReviewProps {
  preview: CloudPreview;
  send: SendState;
  mayHaveSent: boolean;
  flow: CloudReviewFlow;
}

function Review({ preview, send, mayHaveSent, flow }: ReviewProps) {
  const introRef = useRef<HTMLDivElement>(null);
  const actionsRef = useRef<HTMLDivElement>(null);
  const sending = send.kind === "sending";
  const blocked = !sending && (send.kind === "stale" || flow.expired);
  const empty = preview.months.length === 0;
  const rounding = preview.months[0]?.bucket_resolution_inr ?? DEFAULT_ROUNDING_INR;
  const problem = problemText(send, flow.expired, mayHaveSent);

  // Focus starts on the explanation, never on the send button.
  useEffect(() => {
    introRef.current?.focus();
  }, []);

  // A disabled send button cannot keep focus, so it moves to the next step.
  useEffect(() => {
    const active = document.activeElement;
    const onSend = active instanceof HTMLElement && active.dataset.action === "send";
    if (blocked && (onSend || active === document.body)) {
      actionsRef.current?.querySelector<HTMLElement>('[data-action="again"]')?.focus();
    }
  }, [blocked]);

  return (
    <>
      <div ref={introRef} tabIndex={-1} className="cloud-intro">
        <p>
          This goes to <strong>{preview.provider_name}</strong> at <span className="num">{preview.host}</span>, model{" "}
          <span className="num">{preview.model}</span>. Nothing is sent until you press send.
        </p>
        <p>
          Totals are rounded to the nearest {formatWholeRupees(rounding * 100)}. Account names, merchants, payment dates
          and descriptions are not included. Private spending is combined into one total without names, and private
          income is left out. Category names you made up are added together as Other.
        </p>
        <p className="caption">{PROVIDER_NOTES[preview.provider]}</p>
        {flow.sentEarlier ? <p className="caption">{SENT_EARLIER}</p> : null}
      </div>
      {empty ? <p>There are no monthly totals to send yet.</p> : <CloudPayload months={preview.months} />}
      <details className="cloud-exact">
        <summary>Show the exact request</summary>
        {/* Focusable so the keyboard can scroll it. The text is shown exactly as the server gave it. */}
        {/* eslint-disable-next-line jsx-a11y/no-noninteractive-tabindex */}
        <pre tabIndex={0} role="region" aria-label="Exact request" className="cloud-request">
          {preview.request_body}
        </pre>
      </details>
      {problem !== "" ? (
        <p className="caption ai-error" role="alert">
          {problem}
        </p>
      ) : null}
      {sending ? (
        <p className="caption" role="status">
          Waiting for {preview.provider_name} to reply.
        </p>
      ) : null}
      <div ref={actionsRef} className="dialog-actions">
        <Button variant="plain" onClick={flow.close} disabled={sending}>
          Cancel
        </Button>
        {blocked ? (
          <Button data-action="again" variant="secondary" onClick={flow.reviewAgain}>
            Review again
          </Button>
        ) : null}
        {empty ? null : (
          <Button
            data-action="send"
            variant="primary"
            onClick={flow.send}
            disabled={blocked}
            aria-disabled={sending || undefined}
          >
            {sending ? "Sending…" : `Send to ${preview.provider_name}`}
          </Button>
        )}
      </div>
    </>
  );
}
