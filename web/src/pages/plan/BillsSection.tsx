import { useRef, useState } from "react";
import { advanceRecurring, deleteRecurring, listRecurring, updateRecurring, type RecurringRule, type RecurringSuggestion } from "../../api/recurring";
import type { Category } from "../../api/types";
import { Button } from "../../components/Button";
import { LoadError } from "../../components/LoadError";
import { useLoader } from "../../hooks/useLoader";
import { BillDialog } from "./BillDialog";
import { BillCalendar } from "./BillCalendar";
import { BillList, type BillListActions } from "./BillList";
import { BillSuggestions, useBillSuggestions } from "./BillSuggestions";
import { BillViewSwitch, type BillView } from "./BillViewSwitch";
import { errorText } from "./planFormat";

interface BillsSectionProps {
  // null while the categories are still loading.
  categories: readonly Category[] | null;
}

export function BillsSection({ categories }: BillsSectionProps) {
  const loader = useLoader(listRecurring, "recurring");
  // Open dialog: { rule: null } adds a bill, { rule } edits that one, { rule: null, suggestion } adds one from a suggestion.
  const [dialog, setDialog] = useState<{ rule: RecurringRule | null; suggestion?: RecurringSuggestion } | null>(null);
  const [busyId, setBusyId] = useState<string | null>(null);
  const [confirmId, setConfirmId] = useState<string | null>(null);
  const [actionError, setActionError] = useState<string | null>(null);
  const [view, setView] = useState<BillView>("list");
  // Counts saved bill changes. The calendar loads again when it goes up.
  const [revision, setRevision] = useState(0);
  const headingRef = useRef<HTMLHeadingElement>(null);
  const panelRef = useRef<HTMLDivElement>(null);
  const suggestions = useBillSuggestions({ dialogOpen: dialog !== null, headingRef, scopeRef: panelRef, onError: setActionError });
  const state = loader.state;
  const hasBills = state.status === "ready" && state.data.length > 0;
  // The calendar replaces the list only while there are bills to show.
  const showCalendar = hasBills && view === "calendar";
  // Suggestions show only under a loaded bills list, empty or not, and only in the list view.
  const suggestionList = state.status === "ready" && suggestions.state.status === "ready" && !showCalendar ? suggestions.state.data : [];

  function updateBills(next: (rules: RecurringRule[]) => RecurringRule[]) {
    loader.update(next);
    setRevision((current) => current + 1);
  }

  function replaceBill(updated: RecurringRule) {
    updateBills((rules) => rules.map((rule) => (rule.id === updated.id ? updated : rule)));
  }

  // Runs one row action. Only one action per row is in flight at a time.
  async function perform(id: string, run: () => Promise<void>, fallback: string) {
    setBusyId(id);
    setActionError(null);
    try {
      await run();
    } catch (error) {
      setActionError(errorText(error, fallback));
    } finally {
      setBusyId(null);
    }
  }

  const actions: BillListActions = {
    onEdit: (rule) => setDialog({ rule }),
    onMarkPaid: (rule) =>
      void perform(
        rule.id,
        async () => replaceBill(await advanceRecurring(rule.id, rule.next_expected_date)),
        "Could not mark this bill as paid. Try again.",
      ),
    onToggleActive: (rule) =>
      void perform(
        rule.id,
        async () => replaceBill(await updateRecurring(rule.id, { is_active: !rule.is_active })),
        "Could not update this bill. Try again.",
      ),
    onAskDelete: (rule) => setConfirmId(rule.id),
    onCancelDelete: () => setConfirmId(null),
    onDelete: (rule) =>
      void perform(
        rule.id,
        async () => {
          await deleteRecurring(rule.id);
          setConfirmId(null);
          updateBills((rules) => rules.filter((item) => item.id !== rule.id));
        },
        "Could not delete this bill. Try again.",
      ),
  };

  return (
    <section className="plan-block" aria-labelledby="bills-heading">
      <div className="plan-block-head">
        <h2 id="bills-heading" ref={headingRef} tabIndex={-1} className="section-title">
          Bills
        </h2>
        {hasBills ? (
          <Button className="plan-btn-sm" onClick={() => setDialog({ rule: null })}>
            Add bill
          </Button>
        ) : null}
      </div>
      <div className="panel" ref={panelRef}>
        {hasBills ? <BillViewSwitch value={view} onChange={setView} /> : null}
        {state.status === "loading" ? (
          <p className="empty-state" role="status">
            Loading bills…
          </p>
        ) : null}
        {state.status === "error" ? (
          <LoadError message="Could not load your bills. Check your connection and try again." onRetry={loader.reload} />
        ) : null}
        {state.status === "ready" && state.data.length === 0 ? (
          <div className="plan-empty">
            <p className="caption">No recurring bills yet. Add a bill to see what is due next.</p>
            <Button className="plan-btn-sm" onClick={() => setDialog({ rule: null })}>
              Add bill
            </Button>
          </div>
        ) : null}
        {state.status === "ready" && state.data.length > 0 && !showCalendar ? (
          <BillList rules={state.data} busyId={busyId} confirmId={confirmId} actions={actions} />
        ) : null}
        {showCalendar ? <BillCalendar revision={revision} /> : null}
        {suggestionList.length > 0 ? (
          <BillSuggestions
            suggestions={suggestionList}
            dismissing={suggestions.dismissing}
            onAdd={(suggestion) => setDialog({ rule: null, suggestion })}
            onDismiss={(suggestion) => void suggestions.dismiss(suggestion)}
          />
        ) : null}
        {actionError ? (
          <p className="field-error" role="alert">
            {actionError}
          </p>
        ) : null}
      </div>
      <BillDialog
        open={dialog !== null}
        rule={dialog?.rule ?? null}
        suggestion={dialog?.suggestion}
        categories={categories}
        onClose={() => setDialog(null)}
        onSaved={(saved) => {
          updateBills((rules) =>
            rules.some((rule) => rule.id === saved.id) ? rules.map((rule) => (rule.id === saved.id ? saved : rule)) : [...rules, saved],
          );
          suggestions.markSaved(saved.merchant_id, dialog?.suggestion?.merchant_id);
          setDialog(null);
        }}
      />
    </section>
  );
}
