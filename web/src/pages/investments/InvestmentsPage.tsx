import { useEffect } from "react";
import { Link } from "react-router-dom";
import { listAccounts } from "../../api/accounts";
import { getPortfolio } from "../../api/wealth";
import { Button } from "../../components/Button";
import { LoadError } from "../../components/LoadError";
import { PageHeader } from "../../components/PageHeader";
import { useDocumentTitle } from "../../hooks/useDocumentTitle";
import { useLoader } from "../../hooks/useLoader";
import "../../styles/accounts.css";
import "../../styles/plan.css";
import "../../styles/investments.css";
import { Content } from "./Content";
import { InvestmentDialogs } from "./InvestmentDialogs";
import { casAccounts, openInvestmentAccounts } from "./labels";
import { useInvestmentActions, type InvestmentActions } from "./useInvestmentActions";
import { useTitleFocus } from "./useTitleFocus";

function HeaderActions({ canImport, actions }: { canImport: boolean; actions: InvestmentActions }) {
  return (
    <>
      {canImport ? <Button onClick={() => actions.open({ cas: true })}>Import a statement</Button> : null}
      <Button variant="primary" onClick={() => actions.open({ edit: { holding: null } })}>
        Add holding
      </Button>
    </>
  );
}

export function InvestmentsPage() {
  useDocumentTitle("Investments");
  const portfolio = useLoader(getPortfolio);
  const accounts = useLoader(listAccounts, "accounts");
  const { titleRef, focusTitle } = useTitleFocus();
  const actions = useInvestmentActions(portfolio, focusTitle);
  const state = portfolio.state;
  const accountList = accounts.state.status === "ready" ? accounts.state.data : null;
  const open = openInvestmentAccounts(accountList ?? []);
  const failed = state.status === "error" || accounts.state.status === "error";
  const ready = !failed && state.status === "ready" && accountList !== null;
  const deleteError = actions.deletion.error;

  // A delete that failed may still have removed the row, and with it the focused button.
  useEffect(() => {
    if (deleteError !== null && document.activeElement === document.body) {
      titleRef.current?.focus();
    }
  }, [deleteError, state, titleRef]);

  function retry() {
    portfolio.reload();
    accounts.reload();
  }

  return (
    <div className="accounts-page" data-enter={ready ? true : undefined}>
      <Link className="back-link" to="/accounts">
        Back to accounts
      </Link>
      <PageHeader
        title="Investments"
        titleRef={titleRef}
        actions={
          ready && open.length > 0 ? (
            <HeaderActions canImport={casAccounts(open).length > 0} actions={actions} />
          ) : undefined
        }
      />
      <p className="visually-hidden" role="status">
        {actions.status}
      </p>
      {/* Always mounted, so a screen reader hears the text when it arrives. */}
      <div className={actions.notice === "" ? "visually-hidden" : "card notice"} role="status">
        {actions.notice}
      </div>
      {deleteError ? (
        <p className="field-error" role="alert">
          {deleteError}
        </p>
      ) : null}
      {failed ? (
        <LoadError message="Could not load your investments. Check your connection and try again." onRetry={retry} />
      ) : null}
      {!failed && !ready ? <Skeleton /> : null}
      {ready ? <Content portfolio={state.data} accounts={accountList} actions={actions} /> : null}
      <InvestmentDialogs actions={actions} accounts={open} onRefresh={portfolio.reload} />
    </div>
  );
}

function Skeleton() {
  return (
    <div className="skeleton-stack" aria-busy="true">
      <p className="visually-hidden" role="status">
        Loading your investments
      </p>
      <div className="panel skeleton-card" aria-hidden="true">
        <div className="skeleton skeleton-subhead" />
        <div className="skeleton skeleton-line" />
        <div className="skeleton skeleton-line" />
      </div>
    </div>
  );
}
