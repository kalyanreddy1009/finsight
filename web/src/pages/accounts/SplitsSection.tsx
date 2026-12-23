import { useState } from "react";
import { listSplits, type Split } from "../../api/splits";
import type { Account } from "../../api/types";
import { Button } from "../../components/Button";
import { Money } from "../../components/Money";
import { activeAccounts, assetAccounts } from "./accountOptions";
import { formatIsoDate } from "./format";
import { LoadError } from "../../components/LoadError";
import { RepaymentDialog } from "./RepaymentDialog";
import { useLoader, type LoadState } from "../../hooks/useLoader";

// Open and partly repaid splits, newest first.
async function loadOutstandingSplits(): Promise<Split[]> {
  const [open, partial] = await Promise.all([listSplits("OPEN"), listSplits("PARTIAL")]);
  return [...open, ...partial].sort((a, b) => b.transaction_date.localeCompare(a.transaction_date));
}

interface SplitsSectionProps {
  accounts: readonly Account[];
}

export function SplitsSection({ accounts }: SplitsSectionProps) {
  const splits = useLoader(loadOutstandingSplits, "splits");
  const [active, setActive] = useState<Split | null>(null);
  const total =
    splits.state.status === "ready" && splits.state.data.length > 0
      ? splits.state.data.reduce((sum, split) => sum + split.outstanding_minor, 0)
      : null;
  return (
    <section className="accounts-block" aria-labelledby="owed-heading">
      <div className="accounts-block-head">
        <h2 id="owed-heading" className="section-title">
          Owed to you
        </h2>
        {total === null ? null : (
          <p className="caption accounts-total">
            <Money minor={total} whole />
          </p>
        )}
      </div>
      <div className="panel">
        <SplitList state={splits.state} onRetry={splits.reload} onRecord={setActive} />
      </div>
      <RepaymentDialog
        split={active}
        bankAccounts={assetAccounts(activeAccounts(accounts))}
        onClose={() => setActive(null)}
        onSettled={() => {
          setActive(null);
          splits.reload();
        }}
      />
    </section>
  );
}

interface SplitListProps {
  state: LoadState<Split[]>;
  onRetry: () => void;
  onRecord: (split: Split) => void;
}

function SplitList({ state, onRetry, onRecord }: SplitListProps) {
  if (state.status === "loading") {
    return (
      <p className="empty-state" role="status">
        Loading your splits…
      </p>
    );
  }
  if (state.status === "error") {
    return <LoadError message="Could not load your splits. Check your connection and try again." onRetry={onRetry} />;
  }
  if (state.data.length === 0) {
    return <p className="caption">Nobody owes you anything.</p>;
  }
  return (
    <ul className="accounts-list">
      {state.data.map((split) => (
        <li className="split-row" key={split.id}>
          <div className="account-main">
            <span className="row-title">{split.counterparty_name}</span>
            <span className="caption">
              {split.description ?? "No description"} · {formatIsoDate(split.transaction_date)}
            </span>
            <span className="caption is-quiet">{split.status === "PARTIAL" ? "Partly repaid" : "Not repaid yet"}</span>
          </div>
          <div className="split-end">
            <span className="account-balance">
              <Money minor={split.outstanding_minor} />
              <span className="caption"> outstanding</span>
            </span>
            <Button variant="secondary" className="accounts-btn-sm" onClick={() => onRecord(split)}>
              Record Repayment
            </Button>
          </div>
        </li>
      ))}
    </ul>
  );
}
