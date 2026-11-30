import { useEffect, useRef, useState } from "react";
import { linkMerchantAlias, listMerchantReview, type AliasResult, type MerchantReviewItem } from "../../api/merchants";
import { Button } from "../../components/Button";
import { LoadError } from "../../components/LoadError";
import { useLoader, type LoadState } from "../../hooks/useLoader";
import { formatMinor } from "../../lib/money";
import { formatIsoDate } from "../accounts/format";
import { linkErrorText, MerchantNameDialog } from "./MerchantNameDialog";

const REVIEW_LIMIT = 50;
const REVIEW_CACHE_KEY = "merchants-review";
const HEADING_ID = "merchant-review-heading";
const HELP_TEXT =
  "Statement names often differ from brand names. Name one once and FinSight recognises it on future statements.";

interface Announcement {
  text: string;
}

interface MerchantReviewSectionProps {
  // Called after a link succeeds, so the transactions list on the page shows the new merchant names.
  onLinked: () => void;
}

function transactionCountText(count: number): string {
  return `${count} ${count === 1 ? "transaction" : "transactions"}`;
}

function linkedText(result: AliasResult): string {
  return `Linked to ${result.merchant_name}. ${transactionCountText(result.updated_transactions)} updated.`;
}

export function MerchantReviewSection({ onLinked }: MerchantReviewSectionProps) {
  const review = useLoader(() => listMerchantReview(REVIEW_LIMIT), REVIEW_CACHE_KEY);
  // The statement being named; null while the dialog is closed.
  const [naming, setNaming] = useState<MerchantReviewItem | null>(null);
  // The one-tap link in flight, if any. Every "Use" and "Name Merchant" button stays aria-disabled until it finishes.
  const [pendingKey, setPendingKey] = useState<string | null>(null);
  const [actionError, setActionError] = useState<string | null>(null);
  const [announcement, setAnnouncement] = useState<Announcement | null>(null);
  // Synchronous re-entry guard for the one-tap link. Reset on failure so a retry can run.
  const inFlight = useRef(false);
  const statusRef = useRef<HTMLParagraphElement>(null);

  // A linked row leaves the list, so focus would fall to the page. Move it to the status line instead.
  useEffect(() => {
    if (announcement !== null) {
      statusRef.current?.focus({ preventScroll: true });
    }
  }, [announcement]);

  // Removes the linked row at once, refreshes the review list and the page's transactions list.
  function finishLink(item: MerchantReviewItem, result: AliasResult) {
    setActionError(null);
    setAnnouncement({ text: linkedText(result) });
    review.update((items) => items.filter((row) => row.descriptor_key !== item.descriptor_key));
    review.reload();
    onLinked();
  }

  async function linkSuggestion(item: MerchantReviewItem) {
    const suggestion = item.suggestion;
    if (suggestion === null || inFlight.current) {
      return;
    }
    inFlight.current = true;
    setPendingKey(item.descriptor_key);
    setActionError(null);
    let result: AliasResult;
    try {
      result = await linkMerchantAlias({ descriptor_key: item.descriptor_key, merchant_name: suggestion.merchant_name });
    } catch (failure) {
      inFlight.current = false;
      setPendingKey(null);
      setActionError(linkErrorText(failure));
      return;
    }
    inFlight.current = false;
    setPendingKey(null);
    finishLink(item, result);
  }

  function startNaming(item: MerchantReviewItem) {
    if (inFlight.current) {
      return;
    }
    setNaming(item);
  }

  function handleDialogLinked(item: MerchantReviewItem, result: AliasResult) {
    setNaming(null);
    finishLink(item, result);
  }

  return (
    <section className="card tx-merchant-review" aria-labelledby={HEADING_ID}>
      <div className="section-header">
        <h2 id={HEADING_ID} className="section-title">
          Merchants to Review
        </h2>
      </div>
      <p className="tx-review-help">{HELP_TEXT}</p>
      <p ref={statusRef} role="status" tabIndex={-1} className="tx-review-status">
        {announcement?.text}
      </p>
      {actionError ? (
        <p className="field-error" role="alert">
          {actionError}
        </p>
      ) : null}
      <ReviewBody
        status={review.state}
        pendingKey={pendingKey}
        onUse={(item) => void linkSuggestion(item)}
        onName={startNaming}
        onRetry={review.reload}
      />
      <MerchantNameDialog
        open={naming !== null}
        item={naming}
        onClose={() => setNaming(null)}
        onLinked={handleDialogLinked}
      />
    </section>
  );
}

interface ReviewBodyProps {
  status: LoadState<MerchantReviewItem[]>;
  pendingKey: string | null;
  onUse: (item: MerchantReviewItem) => void;
  onName: (item: MerchantReviewItem) => void;
  onRetry: () => void;
}

function ReviewBody({ status, pendingKey, onUse, onName, onRetry }: ReviewBodyProps) {
  if (status.status === "loading") {
    return <p className="empty-state tx-review-state">Loading merchants…</p>;
  }
  if (status.status === "error") {
    return (
      <LoadError message="Could not load merchants to review. Check your connection and try again." onRetry={onRetry} />
    );
  }
  const items = status.data;
  if (items.length === 0) {
    return <p className="empty-state tx-review-state">Every merchant is recognised.</p>;
  }
  return (
    <>
      <ul className="row-list tx-review-list" aria-label="Merchants to review">
        {items.map((item) => (
          <ReviewRow key={item.descriptor_key} item={item} pendingKey={pendingKey} onUse={onUse} onName={onName} />
        ))}
      </ul>
      {items.length >= REVIEW_LIMIT ? (
        <p className="tx-row-meta tx-review-note">Showing the first {REVIEW_LIMIT} names. Name these to see more.</p>
      ) : null}
    </>
  );
}

interface ReviewRowProps {
  item: MerchantReviewItem;
  pendingKey: string | null;
  onUse: (item: MerchantReviewItem) => void;
  onName: (item: MerchantReviewItem) => void;
}

// The button names carry the descriptor key, which is unique per row, so repeated buttons stay distinct
// even when two rows show the same sample text. While a link runs, the name matches the visible words.
function ReviewRow({ item, pendingKey, onUse, onName }: ReviewRowProps) {
  const suggestion = item.suggestion;
  const linking = pendingKey === item.descriptor_key;
  const busy = pendingKey !== null;
  return (
    <li className="row tx-review-row">
      <div className="row-main">
        <span className="tx-row-title">{item.sample_description}</span>
        <span className="tx-row-meta">
          {`${transactionCountText(item.transaction_count)} · ${formatMinor(item.total_minor)} · last ${formatIsoDate(item.last_seen)}`}
        </span>
        {suggestion ? <span className="tx-row-meta">{`Likely ${suggestion.merchant_name}`}</span> : null}
      </div>
      <div className="tx-review-actions">
        {suggestion ? (
          <Button
            variant="secondary"
            aria-label={
              linking
                ? `Linking ${suggestion.merchant_name} for ${item.descriptor_key}`
                : `Use ${suggestion.merchant_name} for ${item.descriptor_key}`
            }
            aria-disabled={busy || undefined}
            onClick={() => onUse(item)}
          >
            {linking ? `Linking ${suggestion.merchant_name}…` : `Use ${suggestion.merchant_name}`}
          </Button>
        ) : null}
        <Button
          variant="plain"
          aria-label={`Name merchant for ${item.descriptor_key}`}
          aria-disabled={busy || undefined}
          onClick={() => onName(item)}
        >
          Name Merchant
        </Button>
      </div>
    </li>
  );
}
