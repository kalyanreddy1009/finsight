import { useState, type ReactNode } from "react";
import type { Account, Category, Transaction } from "../../api/types";
import { Money } from "../../components/Money";
import { displayName } from "../../lib/displayName";
import { RefundSection } from "./RefundSection";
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
  accounts: readonly Account[];
  onClose: () => void;
  onSaved: (transaction: Transaction) => void;
  onReversed: () => void;
  onRefunded: () => void;
}

// Keyed by id and version, so the body starts fresh from every server copy.
export function TransactionDetailDialog({
  transaction,
  categories,
  accounts,
  onClose,
  onSaved,
  onReversed,
  onRefunded,
}: TransactionDetailDialogProps) {
  // Saving, refunding and reversing are tracked separately: any one in flight keeps the dialog open.
  const [editing, setEditing] = useState(false);
  const [refunding, setRefunding] = useState(false);
  const [reversing, setReversing] = useState(false);
  const busy = editing || refunding || reversing;
  return (
    <Dialog open={transaction !== null} title="Transaction" onClose={onClose} busy={busy}>
      {transaction !== null ? (
        <TransactionDetailBody
          key={`${transaction.id}:${transaction.version}`}
          transaction={transaction}
          categories={categories}
          accounts={accounts}
          busy={busy}
          onClose={onClose}
          onSaved={onSaved}
          onReversed={onReversed}
          onRefunded={onRefunded}
          onEditBusyChange={setEditing}
          onRefundBusyChange={setRefunding}
          onReverseBusyChange={setReversing}
        />
      ) : null}
    </Dialog>
  );
}

interface TransactionDetailBodyProps {
  transaction: Transaction;
  categories: readonly Category[];
  accounts: readonly Account[];
  busy: boolean;
  onClose: () => void;
  onSaved: (transaction: Transaction) => void;
  onReversed: () => void;
  onRefunded: () => void;
  onEditBusyChange: (busy: boolean) => void;
  onRefundBusyChange: (busy: boolean) => void;
  onReverseBusyChange: (busy: boolean) => void;
}

function TransactionDetailBody({
  transaction,
  categories,
  accounts,
  busy,
  onClose,
  onSaved,
  onReversed,
  onRefunded,
  onEditBusyChange,
  onRefundBusyChange,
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
      {transaction.transaction_type === "EXPENSE" ? (
        <RefundSection
          transaction={transaction}
          accounts={accounts}
          onRefunded={onRefunded}
          onBusyChange={onRefundBusyChange}
        />
      ) : null}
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
