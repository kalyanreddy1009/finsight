import { Link } from "react-router-dom";
import type { Holding, Portfolio } from "../../api/wealth";
import type { Account } from "../../api/types";
import { Button } from "../../components/Button";
import { AccountGroup } from "./AccountGroup";
import { Allocation } from "./Allocation";
import { groupHoldings } from "./groups";
import { openInvestmentAccounts } from "./labels";
import { PortfolioSummary } from "./PortfolioSummary";
import type { InvestmentActions } from "./useInvestmentActions";

interface ContentProps {
  portfolio: Portfolio;
  accounts: readonly Account[];
  actions: InvestmentActions;
}

export function Content({ portfolio, accounts, actions }: ContentProps) {
  if (portfolio.holdings.length === 0) {
    return <Empty hasAccount={openInvestmentAccounts(accounts).length > 0} onAdd={() => actions.open({ edit: { holding: null } })} />;
  }
  const { deletion } = actions;
  const rowActions = {
    onEdit: (holding: Holding) => actions.open({ edit: { holding } }),
    onFlows: (holding: Holding) => actions.open({ flows: holding }),
    onAskDelete: deletion.ask,
    onCancelDelete: deletion.cancel,
    onDelete: (holding: Holding) => void deletion.remove(holding),
  };
  return (
    <>
      <PortfolioSummary portfolio={portfolio} />
      <Allocation parts={portfolio.allocation} />
      {deletion.error ? (
        <p className="field-error" role="alert">
          {deletion.error}
        </p>
      ) : null}
      {groupHoldings(portfolio, accounts).map((group) => (
        <AccountGroup
          key={group.accountId}
          group={group}
          busyId={deletion.busyId}
          confirmId={deletion.confirmId}
          actions={rowActions}
          onMatch={(match) => actions.open({ match })}
        />
      ))}
    </>
  );
}

function Empty({ hasAccount, onAdd }: { hasAccount: boolean; onAdd: () => void }) {
  return (
    <div className="panel accounts-empty">
      <p className="row-title">No holdings yet</p>
      {hasAccount ? (
        <>
          <p className="caption">Add a fund, share, deposit or provident fund to see what it is worth.</p>
          <Button className="accounts-btn-sm" onClick={onAdd}>
            Add your first holding
          </Button>
        </>
      ) : (
        <>
          <p className="caption">Holdings belong to an investment account, such as a demat or mutual fund account.</p>
          <Link className="btn btn-secondary accounts-btn-sm" to="/accounts">
            Add an investment account
          </Link>
        </>
      )}
    </div>
  );
}
