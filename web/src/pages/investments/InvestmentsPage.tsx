import { useRef } from "react";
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
import { openInvestmentAccounts } from "./labels";
import { useInvestmentActions } from "./useInvestmentActions";

export function InvestmentsPage() {
  useDocumentTitle("Investments");
  const portfolio = useLoader(getPortfolio);
  const accounts = useLoader(listAccounts, "accounts");
  const titleRef = useRef<HTMLHeadingElement>(null);
  const actions = useInvestmentActions(portfolio, () => titleRef.current?.focus());
  const state = portfolio.state;
  const accountList = accounts.state.status === "ready" ? accounts.state.data : null;
  const open = openInvestmentAccounts(accountList ?? []);
  const failed = state.status === "error" || accounts.state.status === "error";
  const ready = !failed && state.status === "ready" && accountList !== null;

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
            <Button variant="primary" onClick={() => actions.open({ edit: { holding: null } })}>
              Add holding
            </Button>
          ) : undefined
        }
      />
      <p className="visually-hidden" role="status">
        {actions.status}
      </p>
      {actions.notice === "" ? null : (
        <div className="card notice" role="status">
          {actions.notice}
        </div>
      )}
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
