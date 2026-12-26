import { useState, type ReactNode } from "react";
import type { Category, Transaction } from "../../api/types";
import { Money } from "../../components/Money";
import { displayName } from "../../lib/displayName";
import { ReverseSection } from "./ReverseSection";
import { SourceStatement } from "./SourceStatement";
import { TransactionEditForm } from "./TransactionEditForm";
import { Dialog } from "../../components/Dialog";
import { formatDateHeading } from "./groupByDate";
import {
  displayTitle,
  isMoneyIn,
  isSplitExpense,
  otherAccountName,
  statusLabel,
  transactionTypeLabel,
} from "./transactionLabels";

interface TransactionDetailDialogProps {
  transaction: Transaction | null;
  categories: readonly Category[];
  onClose: () => void;
  onSaved: (transaction: Transaction) => void;
  onReversed: () => void;
}

// Keyed by id and version, so the body starts fresh from every server copy.
export function TransactionDetailDialog({
  transaction,
  categories,
  onClose,
  onSaved,
  onReversed,
}: TransactionDetailDialogProps) {
  // Saving and reversing are tracked separately: either one in flight keeps the dialog open.
  const [editing, setEditing] = useState(false);
  const [reversing, setReversing] = useState(false);
  return (
    <Dialog open={transaction !== null} title="Transaction" onClose={onClose} busy={editing || reversing}>
      {transaction !== null ? (
        <TransactionDetailBody
          key={`${transaction.id}:${transaction.version}`}
          transaction={transaction}
          categories={categories}
          busy={editing || reversing}
          onClose={onClose}
          onSaved={onSaved}
          onReversed={onReversed}
          onEditBusyChange={setEditing}
          onReverseBusyChange={setReversing}
        />
      ) : null}
    </Dialog>
  );
}

interface TransactionDetailBodyProps {
  transaction: Transaction;
  categories: readonly Category[];
  busy: boolean;
  onClose: () => void;
  onSaved: (transaction: Transaction) => void;
  onReversed: () => void;
  onEditBusyChange: (busy: boolean) => void;
  onReverseBusyChange: (busy: boolean) => void;
}

function TransactionDetailBody({
  transaction,
  categories,
  busy,
  onClose,
  onSaved,
  onReversed,
  onEditBusyChange,
  onReverseBusyChange,
}: TransactionDetailBodyProps) {
  if (transaction.review_status === "SUPERSEDED") {
    return (
      <div className="tx-dialog-body">
        <TransactionFacts transaction={transaction} busy={busy} onClose={onClose} />
        <p className="panel tx-notice">This transaction was reversed, so it can no longer be changed.</p>
      </div>
    );
  }
  return (
    <div className="tx-dialog-body">
      <TransactionFacts transaction={transaction} busy={busy} onClose={onClose} />
      <h3 className="section-title">Edit</h3>
      <TransactionEditForm
        transaction={transaction}
        categories={categories}
        onSaved={onSaved}
        onBusyChange={onEditBusyChange}
      />
      <ReverseSection transaction={transaction} onReversed={onReversed} onBusyChange={onReverseBusyChange} />
    </div>
  );
}

interface TransactionFactsProps {
  transaction: Transaction;
  busy: boolean;
  onClose: () => void;
}

function TransactionFacts({ transaction, busy, onClose }: TransactionFactsProps) {
  const moneyIn = isMoneyIn(transaction);
  const title = displayTitle(transaction);
  const facts: Array<[string, ReactNode]> = [
    ["Date", formatDateHeading(transaction.transaction_date)],
    ["Description", displayName(title)],
    ["Original description", transaction.description ?? "Not recorded"],
    ["Amount", <Money key="amount" minor={moneyIn ? transaction.amount_minor : -transaction.amount_minor} sign />],
    ["Direction", moneyIn ? "Money in" : "Money out"],
    ["Account", transaction.account_name],
    ["Type", transactionTypeLabel(transaction.transaction_type)],
    ["Status", statusLabel(transaction.review_status)],
    ["Verified", transaction.is_verified ? "Yes" : "No"],
  ];
  const otherAccount = otherAccountName(transaction);
  if (otherAccount !== null) {
    facts.splice(facts.findIndex(([label]) => label === "Account") + 1, 0, ["Other account", otherAccount]);
  }
  if (isSplitExpense(transaction)) {
    facts.splice(5, 0, ["Your share", <Money key="share" minor={transaction.user_share_minor} />]);
  }
  return (
    <section className="tx-facts" aria-labelledby="tx-details-heading">
      <h3 id="tx-details-heading" className="section-title">
        Details
      </h3>
      <dl className="panel tx-details">
        {facts.map(([label, value]) => (
          <div key={label}>
            <dt className="caption">{label}</dt>
            <dd>{value}</dd>
          </div>
        ))}
        <SourceStatement transactionId={transaction.id} busy={busy} onSelect={onClose} />
      </dl>
    </section>
  );
}
