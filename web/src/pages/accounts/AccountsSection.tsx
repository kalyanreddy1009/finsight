import type { Account } from "../../api/types";
import { Button } from "../../components/Button";
import { Money } from "../../components/Money";
import { AccountRow, type AccountRowActions } from "./AccountRow";
import type { AccountActionError } from "./useAccountActions";
import { closedAccounts, groupAccounts, groupTotal } from "./accountOptions";

interface AccountsSectionProps {
  accounts: readonly Account[];
  onAdd: () => void;
  actions: AccountRowActions;
  busyIds: ReadonlySet<string>;
  actionError: AccountActionError | null;
}

// One block per account group: its title with the group total on the right, then one panel of rows.
// Closed accounts follow in a block of their own, with no total.
export function AccountsSection({ accounts, onAdd, actions, busyIds, actionError }: AccountsSectionProps) {
  if (accounts.length === 0) {
    return (
      <section className="accounts-block" aria-label="Accounts">
        <div className="panel accounts-empty">
          <p className="row-title">No accounts yet</p>
          <p className="caption">Add a bank, card or loan account, or upload a bank statement below and FinSight adds its account.</p>
          <Button variant="secondary" className="accounts-btn-sm" onClick={onAdd}>
            Add account
          </Button>
        </div>
      </section>
    );
  }
  const renderRow = (account: Account) => (
    <AccountRow
      key={account.id}
      account={account}
      busy={busyIds.has(account.id)}
      error={actionError?.accountId === account.id ? actionError.message : undefined}
      actions={actions}
    />
  );
  const closed = closedAccounts(accounts);
  return (
    <>
      {groupAccounts(accounts).map((group, index) => {
        const total = groupTotal(group.accounts);
        const headingId = `account-group-${index}`;
        return (
          <section className="accounts-block" key={group.title} aria-labelledby={headingId}>
            <div className="accounts-block-head">
              <h2 id={headingId} className="section-title">
                {group.title}
              </h2>
              <p className="caption accounts-total">
                <Money minor={total.minor} whole />
                {total.owed ? " owed" : null}
              </p>
            </div>
            <ul className="panel accounts-rows">{group.accounts.map(renderRow)}</ul>
          </section>
        );
      })}
      {closed.length > 0 ? (
        <section className="accounts-block" aria-labelledby="account-group-closed">
          <div className="accounts-block-head">
            <h2 id="account-group-closed" className="section-title">
              Closed
            </h2>
          </div>
          <ul className="panel accounts-rows">{closed.map(renderRow)}</ul>
        </section>
      ) : null}
    </>
  );
}
