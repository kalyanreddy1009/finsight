import { useEffect, useRef, useState, type RefObject } from "react";
import { dismissRecurringSuggestion, listRecurringSuggestions, type RecurringSuggestion } from "../../api/recurring";
import { Button } from "../../components/Button";
import { Money } from "../../components/Money";
import { useLoader } from "../../hooks/useLoader";
import { formatShortDate, frequencyLabel } from "./planFormat";

const DISMISS_ERROR = "Could not dismiss this suggestion. Try again.";
const ADD_BUTTON_SELECTOR = ".plan-suggestion-add";
const ROW_SELECTOR = "[data-merchant-id]";

interface SuggestionFlowOptions {
  // True while the bill dialog is open. Focus moves only after it has closed.
  dialogOpen: boolean;
  // The Bills heading, which takes focus when no suggestion is left.
  headingRef: RefObject<HTMLElement | null>;
  // The panel that holds the suggestion rows.
  scopeRef: RefObject<HTMLElement | null>;
  // Sets the section's alert line. null clears it.
  onError: (message: string | null) => void;
}

// Owns the suggestions list. The list is optional: a failed load is silent, so it never blocks or replaces the bills.
export function useBillSuggestions({ dialogOpen, headingRef, scopeRef, onError }: SuggestionFlowOptions) {
  const loader = useLoader(listRecurringSuggestions, "recurring-suggestions");
  const [dismissing, setDismissing] = useState<ReadonlySet<string>>(() => new Set());
  // Position of the row that just left. Focus moves once the dialog is closed.
  const pendingFocus = useRef<number | null>(null);
  // Read by a dismiss that resolves later, so it sees the dialog as it is now, not as it was when it started.
  const dialogOpenRef = useRef(dialogOpen);
  const state = loader.state;

  useEffect(() => {
    dialogOpenRef.current = dialogOpen;
    if (dialogOpen || pendingFocus.current === null) {
      return;
    }
    const index = pendingFocus.current;
    pendingFocus.current = null;
    focusAfterRemoval(scopeRef.current, headingRef.current, index);
  }, [dialogOpen, state, headingRef, scopeRef]);

  // Takes the listed merchants off the list. focusId names the row whose place focus should take, if focus moves.
  function removeSuggestions(merchantIds: readonly (string | undefined)[], focusId: string | undefined) {
    if (state.status !== "ready") {
      return;
    }
    if (focusId !== undefined) {
      pendingFocus.current = state.data.findIndex((item) => item.merchant_id === focusId);
    }
    loader.update((items) => items.filter((item) => !merchantIds.includes(item.merchant_id)));
  }

  // A saved bill removes its suggestion. Focus moves only when the bill came from a suggestion (addedId is set).
  function markSaved(savedId: string, addedId: string | undefined) {
    removeSuggestions([savedId, addedId], addedId);
  }

  async function dismiss(suggestion: RecurringSuggestion) {
    const id = suggestion.merchant_id;
    if (dismissing.has(id)) {
      return;
    }
    onError(null);
    setDismissing((current) => new Set(current).add(id));
    try {
      await dismissRecurringSuggestion(id);
      const moveFocus = focusIsLost(scopeRef.current, id) && !dialogOpenRef.current;
      removeSuggestions([id], moveFocus ? id : undefined);
    } catch {
      onError(DISMISS_ERROR);
    } finally {
      setDismissing((current) => new Set([...current].filter((item) => item !== id)));
    }
  }

  return { state, dismissing, dismiss, markSaved };
}

// Focus counts as lost when it is on the page body or inside the row being removed. Focus the user moved elsewhere stays put.
function focusIsLost(scope: HTMLElement | null, merchantId: string): boolean {
  const active = document.activeElement;
  if (active === null || active === document.body) {
    return true;
  }
  const rows = Array.from(scope?.querySelectorAll<HTMLElement>(ROW_SELECTOR) ?? []);
  const row = rows.find((element) => element.dataset.merchantId === merchantId);
  return row !== undefined && row.contains(active);
}

// Focus goes to the suggestion that moved into the removed row's place, else the one before it, else the heading.
export function focusAfterRemoval(scope: HTMLElement | null, heading: HTMLElement | null, removedIndex: number): void {
  const addButtons = Array.from(scope?.querySelectorAll<HTMLButtonElement>(ADD_BUTTON_SELECTOR) ?? []);
  const target = addButtons[Math.min(Math.max(removedIndex, 0), addButtons.length - 1)];
  if (target === undefined) {
    heading?.focus();
    return;
  }
  target.focus();
}

function suggestionCaption(suggestion: RecurringSuggestion): string {
  const charges = suggestion.occurrences === 1 ? "1 charge" : `${suggestion.occurrences} charges`;
  return `${frequencyLabel(suggestion.frequency)} · ${charges} · last on ${formatShortDate(suggestion.last_charge_date)}`;
}

interface BillSuggestionsProps {
  suggestions: readonly RecurringSuggestion[];
  // Merchant ids whose dismiss request is in flight.
  dismissing: ReadonlySet<string>;
  onAdd: (suggestion: RecurringSuggestion) => void;
  onDismiss: (suggestion: RecurringSuggestion) => void;
}

// Suggested bills under the bills. Nothing is added until the owner chooses Add.
export function BillSuggestions({ suggestions, dismissing, onAdd, onDismiss }: BillSuggestionsProps) {
  return (
    <section className="plan-group plan-suggestions" aria-labelledby="bill-suggestions-heading">
      <h3 id="bill-suggestions-heading" className="plan-group-title">
        Suggested
      </h3>
      <p className="caption">Charges that repeat. Nothing is added until you choose Add.</p>
      <ul className="plan-rows">
        {suggestions.map((suggestion) => (
          <SuggestionRow
            key={suggestion.merchant_id}
            suggestion={suggestion}
            busy={dismissing.has(suggestion.merchant_id)}
            onAdd={onAdd}
            onDismiss={onDismiss}
          />
        ))}
      </ul>
    </section>
  );
}

interface SuggestionRowProps {
  suggestion: RecurringSuggestion;
  busy: boolean;
  onAdd: (suggestion: RecurringSuggestion) => void;
  onDismiss: (suggestion: RecurringSuggestion) => void;
}

// A busy row keeps its buttons focusable (aria-disabled, not disabled) so focus is never dropped to the body.
function SuggestionRow({ suggestion, busy, onAdd, onDismiss }: SuggestionRowProps) {
  const name = suggestion.merchant_name;
  return (
    <li className="plan-suggestion" data-merchant-id={suggestion.merchant_id}>
      <div className="plan-suggestion-main">
        <span className="row-title">{name}</span>
        <p className="caption">{suggestionCaption(suggestion)}</p>
      </div>
      <Money minor={suggestion.expected_amount_minor} className="plan-bill-amount" />
      <div className="plan-suggestion-actions">
        <Button
          variant="secondary"
          className="plan-btn-sm plan-suggestion-add"
          aria-label={`Add ${name}`}
          aria-disabled={busy || undefined}
          onClick={() => {
            if (!busy) {
              onAdd(suggestion);
            }
          }}
        >
          Add
        </Button>
        <Button
          variant="plain"
          className="plan-btn-sm"
          aria-label={`Dismiss ${name}`}
          aria-disabled={busy || undefined}
          onClick={() => {
            if (!busy) {
              onDismiss(suggestion);
            }
          }}
        >
          Dismiss
        </Button>
      </div>
    </li>
  );
}
