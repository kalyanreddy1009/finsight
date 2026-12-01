import type { Account } from "../../api/types";
import { Button } from "../../components/Button";
import { Money } from "../../components/Money";
import { AccountRow } from "./AccountRow";
import { groupAccounts, groupTotal } from "./accountOptions";

interface AccountsSectionProps {
  accounts: readonly Account[];
  onAdd: () => void;
}

// One block per account group: its title with the group total on the right, then one panel of rows.
export function AccountsSection({ accounts, onAdd }: AccountsSectionProps) {
  if (accounts.length === 0) {
    return (
      <section className="accounts-block" aria-label="Accounts">
        <div className="panel accounts-empty">
          <p className="row-title">No accounts yet</p>
          <p className="caption">Add a bank, card or loan account to start tracking balances.</p>
          <Button variant="secondary" className="accounts-btn-sm" onClick={onAdd}>
            Add account
          </Button>
        </div>
      </section>
    );
  }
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
            <ul className="panel accounts-rows">
              {group.accounts.map((account) => (
                <AccountRow key={account.id} account={account} />
              ))}
            </ul>
          </section>
        );
      })}
    </>
  );
}
