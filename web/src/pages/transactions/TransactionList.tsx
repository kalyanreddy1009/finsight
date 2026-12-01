import type { Transaction } from "../../api/types";
import { Button } from "../../components/Button";
import { LoadError } from "../../components/LoadError";
import { Money } from "../../components/Money";
import { groupByDate, type DateGroup } from "./groupByDate";
import { ListEmpty, ListSkeleton } from "./ListStates";
import { TransactionRow } from "./TransactionRow";
import type { TransactionListView } from "./useTransactionList";

interface TransactionListProps {
  view: TransactionListView;
  filtersActive: boolean;
  onSelect: (transaction: Transaction) => void;
  onAdd: () => void;
  onClearFilters: () => void;
}

export function TransactionList({ view, filtersActive, onSelect, onAdd, onClearFilters }: TransactionListProps) {
  if (view.status === "loading") {
    return <ListSkeleton />;
  }
  if (view.status === "error") {
    return <LoadError message="Could not load transactions. Check your connection and try again." onRetry={view.reload} />;
  }
  if (view.items.length === 0) {
    return <ListEmpty filtersActive={filtersActive} onAdd={onAdd} onClearFilters={onClearFilters} />;
  }
  return (
    <div className="tx-list">
      {groupByDate(view.items).map((group) => (
        <DateSection key={group.date} group={group} onSelect={onSelect} />
      ))}
      {view.loadMoreFailed ? (
        <p className="field-error" role="alert">
          Could not load more transactions.
        </p>
      ) : null}
      {view.nextCursor !== null ? (
        <Button className="tx-load-more" onClick={view.loadMore} aria-disabled={view.isLoadingMore || undefined}>
          {view.isLoadingMore ? "Loading…" : "Load More"}
        </Button>
      ) : null}
    </div>
  );
}

function DateSection({ group, onSelect }: { group: DateGroup; onSelect: (transaction: Transaction) => void }) {
  const headingId = `tx-date-${group.date}`;
  return (
    <section className="tx-group" aria-labelledby={headingId}>
      <div className="tx-day-head">
        <h2 id={headingId} className="row-title tx-day-title">
          {group.label}
        </h2>
        {group.netMinor === 0 ? null : (
          <span className={group.netMinor > 0 ? "caption tx-day-net tx-day-net--in" : "caption tx-day-net"}>
            <span className="visually-hidden">Day total </span>
            <Money minor={group.netMinor} whole sign />
          </span>
        )}
      </div>
      <ul className="panel tx-day-rows">
        {group.items.map((transaction) => (
          <TransactionRow key={transaction.id} transaction={transaction} onSelect={onSelect} />
        ))}
      </ul>
    </section>
  );
}
