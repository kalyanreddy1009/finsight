import { useEffect, useRef, useState } from "react";
import { Link, useNavigationType } from "react-router-dom";
import { listCategories } from "../../api/categories";
import { getStatementReview } from "../../api/statements";
import { useDocumentTitle } from "../../hooks/useDocumentTitle";
import { CommitPanel } from "./CommitPanel";
import { DiscardStatement } from "./DiscardStatement";
import { LoadError } from "../../components/LoadError";
import { PageHeader } from "../../components/PageHeader";
import { StatementRows } from "./StatementRows";
import { StatementSummary } from "./StatementSummary";
import { useLoader } from "../../hooks/useLoader";
import { useRowActions } from "./useRowActions";
import { ScanCheck, isScanUnderReview } from "./ScanCheck";

interface StatementReviewViewProps {
  statementId: string;
}

export function StatementReviewView({ statementId }: StatementReviewViewProps) {
  useDocumentTitle("Statement review");
  const review = useLoader(() => getStatementReview(statementId), `statement-review:${statementId}`);
  const categories = useLoader(listCategories, "categories");
  const rowActions = useRowActions(review.update);
  const state = review.state;
  const categoryList = categories.state.status === "ready" ? categories.state.data : [];
  // The scan check is remembered for the statement it was ticked on, so it resets when the statement changes.
  const [checkedStatementId, setCheckedStatementId] = useState<string | null>(null);
  const scanChecked = checkedStatementId === statementId;
  // A discard refused because the statement was committed meanwhile. The notice is kept for that statement and focused.
  const [refusedStatementId, setRefusedStatementId] = useState<string | null>(null);
  const noticeRef = useRef<HTMLDivElement>(null);
  const noticeShown = refusedStatementId === statementId;
  useEffect(() => {
    if (noticeShown) {
      noticeRef.current?.focus();
    }
  }, [noticeShown]);
  // Opened from a link or an upload: that control is gone, so focus starts at the title. A reload or Back is left alone.
  const openedByLink = useNavigationType() !== "POP";
  const titleRef = useRef<HTMLHeadingElement>(null);
  useEffect(() => {
    if (openedByLink) {
      titleRef.current?.focus({ preventScroll: true });
    }
    // Only when the review opens, not when the navigation type changes later.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);
  return (
    <div className="accounts-page">
      <PageHeader
        title="Statement review"
        titleRef={titleRef}
        meta={
          <Link className="back-link" to=".">
            Back to Accounts
          </Link>
        }
      />
      {noticeShown ? (
        <div className="card notice" role="alert" tabIndex={-1} ref={noticeRef}>
          <p>This statement was already committed, so it cannot be discarded.</p>
        </div>
      ) : null}
      {state.status === "loading" ? (
        <p className="caption" role="status">
          Loading statement…
        </p>
      ) : null}
      {state.status === "error" ? (
        <LoadError message="Could not load this statement. Check your connection and try again." onRetry={review.reload} />
      ) : null}
      {state.status === "ready" ? (
        <>
          <StatementSummary
            statement={state.data.statement}
            rows={state.data.rows}
            importErrors={state.data.import_errors}
          />
          <ScanCheck
            statement={state.data.statement}
            rowCount={state.data.rows.length}
            checked={scanChecked}
            onCheckedChange={(checked) => setCheckedStatementId(checked ? statementId : null)}
          />
          <StatementRows
            rows={state.data.rows}
            categories={categoryList}
            readOnly={state.data.statement.processing_status !== "REVIEW_REQUIRED"}
            fromScan={state.data.statement.read_from_scan}
            scanUnconfirmed={isScanUnderReview(state.data.statement) && !scanChecked}
            actions={rowActions}
          />
          <CommitPanel
            statement={state.data.statement}
            rows={state.data.rows}
            scanUnconfirmed={isScanUnderReview(state.data.statement) && !scanChecked}
            onCommitted={review.reload}
          />
          <DiscardStatement
            statement={state.data.statement}
            rowCount={state.data.rows.length}
            onCommittedMeanwhile={() => {
              setRefusedStatementId(statementId);
              review.reload();
            }}
          />
        </>
      ) : null}
    </div>
  );
}
