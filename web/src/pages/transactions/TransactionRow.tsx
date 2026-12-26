import type { Transaction } from "../../api/types";
import { CategoryChip } from "../../components/CategoryChip";
import { Money } from "../../components/Money";
import { displayName } from "../../lib/displayName";
import {
  badgesFor,
  displayTitle,
  isMoneyIn,
  transactionTypeLabel,
  transferRoute,
  uncategorisedLabel,
  yourShareText,
} from "./transactionLabels";

interface TransactionRowProps {
  transaction: Transaction;
  onSelect: (transaction: Transaction) => void;
}

// "Needs review" reads as "Needs review" inside the caption.
function sentenceCase(text: string): string {
  return text.charAt(0).toUpperCase() + text.slice(1).toLowerCase();
}

// "Needs review · Food · SBI Salary Account". Status never relies on the dot's colour alone.
function captionFor(transaction: Transaction): string {
  const status = badgesFor(transaction).map(sentenceCase);
  const route = transferRoute(transaction);
  if (route !== null) {
    return [...status, transactionTypeLabel(transaction.transaction_type), route].join(" · ");
  }
  const place = [transaction.category_name ?? uncategorisedLabel(transaction), transaction.account_name];
  return [...status, ...place].join(" · ");
}

export function TransactionRow({ transaction, onSelect }: TransactionRowProps) {
  const reversed = transaction.review_status === "SUPERSEDED";
  const needsReview = transaction.review_status === "PENDING_REVIEW";
  const moneyIn = isMoneyIn(transaction);
  const shareText = yourShareText(transaction);
  const transferred = transferRoute(transaction) !== null;
  const classes = ["tx-row", reversed ? "tx-row--reversed" : null].filter(Boolean).join(" ");
  const amountClasses = moneyIn ? "tx-amount tx-amount--in" : "tx-amount";
  return (
    <li className="tx-item">
      <button type="button" className={classes} onClick={() => onSelect(transaction)}>
        <CategoryChip name={transaction.category_name} family={transferred ? "transfer" : undefined} />
        <span className="tx-row-main">
          <span className="row-title tx-row-title">{displayName(displayTitle(transaction))}</span>
          <span className="caption tx-row-caption">
            {needsReview ? <span className="tx-review-dot" aria-hidden="true" /> : null}
            {captionFor(transaction)}
          </span>
          {shareText !== null ? <span className="caption is-quiet">{shareText}</span> : null}
        </span>
        <span className={amountClasses}>
          <Money minor={moneyIn ? transaction.amount_minor : -transaction.amount_minor} sign />
          <span className="visually-hidden">{moneyIn ? " in" : " out"}</span>
        </span>
      </button>
    </li>
  );
}
