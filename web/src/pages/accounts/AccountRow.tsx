import type { Account } from "../../api/types";
import { Menu, type MenuItem } from "../../components/Menu";
import { Money } from "../../components/Money";
import { institutionInitial, institutionOrType, isOwed, utilisationFor } from "./accountOptions";
import { cardDue } from "./cardDue";

export interface AccountRowActions {
  onEdit(account: Account): void;
  onClose(account: Account): void;
  onReopen(account: Account): void;
}

interface AccountRowProps {
  account: Account;
  // True while this account's change is in flight: its menu is disabled.
  busy: boolean;
  // Why the last action on this account failed.
  error?: string;
  actions: AccountRowActions;
}

export function AccountRow({ account, busy, error, actions }: AccountRowProps) {
  const utilisation = utilisationFor(account);
  const owed = isOwed(account);
  const due = cardDue(account, new Date());
  return (
    <li className="account-row" id={`account-${account.id}`}>
      <span className="account-chip" aria-hidden="true">
        {institutionInitial(account)}
      </span>
      <div className="account-main">
        <span className="row-title">{account.name}</span>
        <span className="caption">{utilisation ? utilisation.text : institutionOrType(account)}</span>
        {due ? <span className={due.soon ? "caption account-due-soon" : "caption"}>{due.text}</span> : null}
        {account.is_active ? null : <span className="caption">Closed</span>}
      </div>
      <span className="account-balance">
        <Money minor={owed ? Math.abs(account.current_balance_minor) : account.current_balance_minor} />
        {owed ? <span className="caption account-owed"> owed</span> : null}
      </span>
      <span className="account-menu">
        <Menu label={`More actions for ${account.name}`} items={menuItemsFor(account, actions)} disabled={busy} />
      </span>
      {utilisation ? (
        <div className={`util-track is-${utilisation.tone}`} aria-hidden="true">
          <div className="util-fill" style={{ transform: `scaleX(${utilisation.barPercent / 100})` }} />
        </div>
      ) : null}
      {error ? (
        <p className="field-error account-error" role="alert">
          {error}
        </p>
      ) : null}
    </li>
  );
}

function menuItemsFor(account: Account, actions: AccountRowActions): MenuItem[] {
  const edit: MenuItem = { label: "Edit", onSelect: () => actions.onEdit(account) };
  if (account.is_active) {
    return [edit, { label: "Close account", onSelect: () => actions.onClose(account) }];
  }
  return [edit, { label: "Reopen account", onSelect: () => actions.onReopen(account) }];
}
