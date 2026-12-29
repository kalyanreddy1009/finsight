import type { AccountTotal, Holding } from "../../api/wealth";
import { Button } from "../../components/Button";
import { formatMinor } from "../../lib/money";
import type { HoldingGroup } from "./groups";
import { HoldingRow, type HoldingActions } from "./HoldingRow";

interface AccountGroupProps {
  group: HoldingGroup;
  busyId: string | null;
  confirmId: string | null;
  actions: HoldingActions;
  onMatch: (account: AccountTotal) => void;
}

function BalanceNote({ total, onMatch }: { total: AccountTotal; onMatch: (account: AccountTotal) => void }) {
  if (total.holdings_value_minor === total.ledger_balance_minor) {
    return null;
  }
  return (
    <div className="card notice inv-note">
      <p>
        {`Your net worth uses ${formatMinor(total.ledger_balance_minor)} for this account. Your holdings add up to ${formatMinor(total.holdings_value_minor)}.`}
      </p>
      <Button className="accounts-btn-sm" onClick={() => onMatch(total)}>
        Use the holdings value
      </Button>
    </div>
  );
}

export function AccountGroup({ group, busyId, confirmId, actions, onMatch }: AccountGroupProps) {
  const headingId = `inv-account-${group.accountId}`;
  const row = (holding: Holding) => (
    <HoldingRow
      key={holding.id}
      holding={holding}
      accountClosed={group.total === null}
      busy={busyId === holding.id}
      confirming={confirmId === holding.id}
      actions={actions}
    />
  );
  return (
    <section className="accounts-block" aria-labelledby={headingId}>
      <div className="accounts-block-head">
        <h2 id={headingId} className="section-title">
          {group.name}
        </h2>
      </div>
      {group.total === null ? null : <BalanceNote total={group.total} onMatch={onMatch} />}
      {group.held.length > 0 ? <ul className="panel inv-holdings">{group.held.map(row)}</ul> : null}
      {group.closed.length > 0 ? (
        <details className="inv-closed">
          <summary>{`Sold or matured (${group.closed.length})`}</summary>
          <ul className="panel inv-holdings">{group.closed.map(row)}</ul>
        </details>
      ) : null}
    </section>
  );
}
