import type { Account } from "../../api/types";
import { Money } from "../../components/Money";
import { institutionInitial, institutionOrType, isOwed, utilisationFor } from "./accountOptions";

export function AccountRow({ account }: { account: Account }) {
  const utilisation = utilisationFor(account);
  const owed = isOwed(account);
  return (
    <li className="account-row">
      <span className="account-chip" aria-hidden="true">
        {institutionInitial(account)}
      </span>
      <div className="account-main">
        <span className="row-title">{account.name}</span>
        <span className="caption">{utilisation ? utilisation.text : institutionOrType(account)}</span>
        {account.is_active ? null : <span className="caption">Closed</span>}
      </div>
      <span className="account-balance">
        <Money minor={owed ? Math.abs(account.current_balance_minor) : account.current_balance_minor} />
        {owed ? <span className="caption account-owed"> owed</span> : null}
      </span>
      {utilisation ? (
        <div className={`util-track is-${utilisation.tone}`} aria-hidden="true">
          <div className="util-fill" style={{ transform: `scaleX(${utilisation.barPercent / 100})` }} />
        </div>
      ) : null}
    </li>
  );
}
