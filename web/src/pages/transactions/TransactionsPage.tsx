import { useCallback, useState } from "react";
import type { Transaction } from "../../api/types";
import { Button } from "../../components/Button";
import { LoadError } from "../../components/LoadError";
import { PageHeader } from "../../components/PageHeader";
import { useDocumentTitle } from "../../hooks/useDocumentTitle";
import "../../styles/transactions.css";
import { summaryText } from "./ledgerTotals";
import { MerchantReviewSection } from "./MerchantReviewSection";
import { QuickAddDialog } from "./QuickAddDialog";
import { TransactionDetailDialog } from "./TransactionDetailDialog";
import { TransactionFilters } from "./TransactionFilters";
import { TransactionList } from "./TransactionList";
import { useReferenceData } from "./useReferenceData";
import { useTransactionFilters } from "./useTransactionFilters";
import { useTransactionList } from "./useTransactionList";

export function TransactionsPage() {
  useDocumentTitle("Transactions");
  const { filters, setFilters } = useTransactionFilters();
  const references = useReferenceData();
  const list = useTransactionList(filters);
  const { reload: reloadList } = list;
  const { reload: reloadReferences } = references;
  const [addOpen, setAddOpen] = useState(false);
  const [selected, setSelected] = useState<Transaction | null>(null);

  const openAdd = useCallback(() => setAddOpen(true), []);
  const closeAdd = useCallback(() => setAddOpen(false), []);
  const closeDetail = useCallback(() => setSelected(null), []);
  const handleSaved = useCallback(
    (updated: Transaction) => {
      setSelected(updated);
      reloadList();
    },
    [reloadList],
  );
  // Reversing and refunding both post a new entry: close the dialog and reload the list.
  const handleReversedOrRefunded = useCallback(() => {
    setSelected(null);
    reloadList();
  }, [reloadList]);

  const clearFilters = useCallback(() => setFilters({ q: "", accountId: "", categoryId: "", needsReview: false }), [setFilters]);

  const filtersActive = filters.q.trim() !== "" || filters.accountId !== "" || filters.categoryId !== "" || filters.needsReview;

  return (
    <div className="tx-page" data-enter>
      <PageHeader
        title="Transactions"
        actions={
          <Button variant="primary" onClick={openAdd}>
            Add expense
          </Button>
        }
        toolbar={
          <TransactionFilters
            filters={filters}
            accounts={references.accounts}
            categories={references.categories}
            onChange={setFilters}
          />
        }
      />
      {references.status === "error" ? (
        <LoadError message="Accounts and categories could not be loaded." onRetry={reloadReferences} />
      ) : null}
      {list.status === "ready" && list.items.length > 0 ? (
        <p className="caption tx-summary">{summaryText(list.items, list.nextCursor !== null)}</p>
      ) : null}
      <TransactionList
        view={list}
        filtersActive={filtersActive}
        onSelect={setSelected}
        onAdd={openAdd}
        onClearFilters={clearFilters}
      />
      <MerchantReviewSection onLinked={reloadList} />
      <QuickAddDialog
        open={addOpen}
        accounts={references.accounts}
        categories={references.categories}
        onClose={closeAdd}
        onAdded={reloadList}
      />
      <TransactionDetailDialog
        transaction={selected}
        categories={references.categories}
        accounts={references.accounts}
        onClose={closeDetail}
        onSaved={handleSaved}
        onReversed={handleReversedOrRefunded}
        onRefunded={handleReversedOrRefunded}
      />
    </div>
  );
}
