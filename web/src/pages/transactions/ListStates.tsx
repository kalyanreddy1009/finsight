import { Button } from "../../components/Button";

const SKELETON_ROWS = 6;

// Static placeholder rows with the shape of a real row: chip, two lines, amount.
export function ListSkeleton() {
  return (
    <div className="tx-list" aria-busy="true">
      <p className="visually-hidden" role="status">
        Loading transactions
      </p>
      <ul className="panel tx-day-rows" aria-hidden="true">
        {Array.from({ length: SKELETON_ROWS }, (_unused, index) => (
          <li key={index} className="tx-item">
            <div className="tx-row tx-row--skeleton">
              <span className="skeleton tx-skeleton-chip" />
              <span className="tx-row-main">
                <span className="skeleton tx-skeleton-title" />
                <span className="skeleton tx-skeleton-caption" />
              </span>
              <span className="skeleton tx-skeleton-amount" />
            </div>
          </li>
        ))}
      </ul>
    </div>
  );
}

interface ListEmptyProps {
  filtersActive: boolean;
  onAdd: () => void;
  onClearFilters: () => void;
}

export function ListEmpty({ filtersActive, onAdd, onClearFilters }: ListEmptyProps) {
  if (filtersActive) {
    return (
      <div className="tx-empty">
        <p className="caption">No transactions match these filters.</p>
        <Button variant="plain" onClick={onClearFilters}>
          Clear filters
        </Button>
      </div>
    );
  }
  return (
    <div className="tx-empty">
      <p className="row-title">No transactions yet</p>
      <p className="caption">Record an expense, income or transfer to start your ledger.</p>
      <Button variant="secondary" onClick={onAdd}>
        Add expense
      </Button>
    </div>
  );
}
