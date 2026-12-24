import { useEffect, useRef, useState, type RefObject } from "react";
import { dismissRecurringSuggestion, listRecurringSuggestions, type RecurringSuggestion } from "../../api/recurring";
import { Button } from "../../components/Button";
import { Money } from "../../components/Money";
import { useLoader } from "../../hooks/useLoader";
import { formatShortDate, frequencyLabel } from "./planFormat";

const DISMISS_ERROR = "Could not dismiss this suggestion. Try again.";
const ADD_BUTTON_SELECTOR = ".plan-suggestion-add";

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
  const state = loader.state;

  useEffect(() => {
    if (dialogOpen || pendingFocus.current === null) {
      return;
    }
    const index = pendingFocus.current;
    pendingFocus.current = null;
    focusAfterRemoval(scopeRef.current, headingRef.current, index);
  }, [dialogOpen, state, headingRef, scopeRef]);

  // Takes a suggestion off the list and remembers where it was.
  function removeSuggestion(suggestion: RecurringSuggestion) {
    if (state.status !== "ready") {
      return;
    }
    pendingFocus.current = state.data.findIndex((item) => item.merchant_id === suggestion.merchant_id);
    loader.update((items) => items.filter((item) => item.merchant_id !== suggestion.merchant_id));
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
      removeSuggestion(suggestion);
    } catch {
      onError(DISMISS_ERROR);
    } finally {
      setDismissing((current) => new Set([...current].filter((item) => item !== id)));
    }
  }

  return { state, dismissing, dismiss, markAdded: removeSuggestion };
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

function SuggestionRow({ suggestion, busy, onAdd, onDismiss }: SuggestionRowProps) {
  const name = suggestion.merchant_name;
  return (
    <li className="plan-suggestion">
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
          disabled={busy}
          onClick={() => onAdd(suggestion)}
        >
          Add
        </Button>
        <Button variant="plain" className="plan-btn-sm" aria-label={`Dismiss ${name}`} disabled={busy} onClick={() => onDismiss(suggestion)}>
          Dismiss
        </Button>
      </div>
    </li>
  );
}
