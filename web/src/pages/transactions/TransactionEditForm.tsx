import { useState, type FormEvent } from "react";
import { listTransactionSplits, type Split } from "../../api/splits";
import { getTransaction, patchTransaction, type SplitEditBody, type TransactionPatch } from "../../api/transactions";
import type { Category, TaxSection, Transaction } from "../../api/types";
import { Button } from "../../components/Button";
import { LoadError } from "../../components/LoadError";
import { SelectField } from "../../components/SelectField";
import { categoryOptionsFor } from "../../lib/categoryOptions";
import { useLoader, type LoadState } from "../../hooks/useLoader";
import { useReportBusy } from "../../hooks/useReportBusy";
import { TextareaField } from "./FormControls";
import { SplitSection } from "./SplitSection";
import { describeError, hasErrorCode } from "./transactionErrors";
import { canEditSplits, editBodies, rowsFromSplits, splitsChanged } from "./splitEdit";
import { TAX_SECTIONS, isSplitExpense, parseTaxSection, taxSectionLabel } from "./transactionLabels";
import { findSplitProblem, type SplitProblem, type SplitRowDraft } from "./transactionForm";

export const CONFLICT_MESSAGE = "This transaction changed elsewhere. Reload to see the latest.";
const PEOPLE_ERROR_MESSAGE = "Could not load who you split with. Check your connection and try again.";
const NO_PEOPLE: Split[] = [];
const LOADING_PEOPLE: LoadState<Split[]> = { status: "loading" };
const READY_NO_PEOPLE: LoadState<Split[]> = { status: "ready", data: NO_PEOPLE };

interface EditDraft {
  categoryId: string;
  taxSection: TaxSection;
  notes: string;
}

// Only changed fields are sent. An empty category is never sent because the API cannot clear it.
export function buildPatch(transaction: Transaction, draft: EditDraft): TransactionPatch {
  const patch: TransactionPatch = {};
  if (draft.categoryId !== "" && draft.categoryId !== (transaction.category_id ?? "")) {
    patch.category_id = draft.categoryId;
  }
  if (draft.taxSection !== transaction.tax_section) {
    patch.tax_section = draft.taxSection;
  }
  if (draft.notes !== (transaction.notes ?? "")) {
    patch.notes = draft.notes;
  }
  return patch;
}

// Unsplit expenses have no people on the server, so they resolve to none without a request.
function loadPeople(transaction: Transaction): Promise<Split[]> {
  return isSplitExpense(transaction) ? listTransactionSplits(transaction.id) : Promise.resolve(NO_PEOPLE);
}

interface TransactionEditFormProps {
  transaction: Transaction;
  categories: readonly Category[];
  onSaved: (transaction: Transaction) => void;
  onBusyChange?: (busy: boolean) => void;
}

const TAX_OPTIONS = TAX_SECTIONS.map((section) => ({ value: section, label: taxSectionLabel(section) }));

export function TransactionEditForm({ transaction, categories, onSaved, onBusyChange }: TransactionEditFormProps) {
  const [draft, setDraft] = useState<EditDraft>({
    categoryId: transaction.category_id ?? "",
    taxSection: transaction.tax_section,
    notes: transaction.notes ?? "",
  });
  // null means the people were not edited, so the loaded people are shown and nothing is sent for them.
  const [splitRows, setSplitRows] = useState<SplitRowDraft[] | null>(null);
  const [splitIssue, setSplitIssue] = useState<SplitProblem | null>(null);
  // The people state the server has since contradicted (a stale rejection). Shown as loading until it reloads.
  const [stalePeople, setStalePeople] = useState<LoadState<Split[]> | null>(null);
  const [saving, setSaving] = useState(false);
  const [conflict, setConflict] = useState(false);
  const [reloading, setReloading] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const people = useLoader(() => loadPeople(transaction));
  useReportBusy(saving, onBusyChange);

  const loadedPeople = isSplitExpense(transaction) ? people.state : READY_NO_PEOPLE;
  const peopleState = loadedPeople === stalePeople ? LOADING_PEOPLE : loadedPeople;
  const savedPeople = peopleState.status === "ready" ? peopleState.data : null;
  const shownRows = splitRows ?? rowsFromSplits(savedPeople ?? NO_PEOPLE);
  const peopleBody: SplitEditBody[] | null =
    splitRows !== null && savedPeople !== null && splitsChanged(splitRows, savedPeople) ? editBodies(splitRows) : null;
  const patch: TransactionPatch = {
    ...buildPatch(transaction, draft),
    ...(peopleBody === null ? {} : { splits: peopleBody }),
  };
  const canSave = Object.keys(patch).length > 0 && !saving && !conflict;
  const categoryOptions = categoryOptionsFor(categories);

  function handleSplitRowsChange(rows: SplitRowDraft[]) {
    setSplitRows(rows);
    setSplitIssue(null);
  }

  async function handleSave(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (!canSave) {
      return;
    }
    if (patch.splits !== undefined) {
      const issue = findSplitProblem(shownRows, transaction.amount_minor);
      if (issue !== null) {
        setSplitIssue(issue);
        return;
      }
    }
    setSaving(true);
    setError(null);
    try {
      onSaved(await patchTransaction(transaction.id, transaction.version, patch));
    } catch (failure) {
      setSaving(false);
      if (hasErrorCode(failure, "VERSION_CONFLICT")) {
        setConflict(true);
      } else if (
        patch.splits !== undefined &&
        isSplitExpense(transaction) &&
        hasErrorCode(failure, "VALIDATION_ERROR")
      ) {
        // A repayment recorded elsewhere does not bump the version, so the people here are out of date.
        // Drop the edited people and show the server's people once they reload. Other edits stay.
        setSplitRows(null);
        setSplitIssue(null);
        setStalePeople(people.state);
        people.reload();
        setError(describeError(failure));
      } else {
        setError(describeError(failure));
      }
    }
  }

  async function handleReload() {
    setReloading(true);
    try {
      onSaved(await getTransaction(transaction.id));
    } catch (failure) {
      setReloading(false);
      setError(describeError(failure));
    }
  }

  return (
    <form className="form-stack" onSubmit={handleSave}>
      {conflict ? (
        <div className="panel tx-notice" role="alert">
          <p>{CONFLICT_MESSAGE}</p>
          <Button variant="secondary" onClick={handleReload} disabled={reloading}>
            {reloading ? "Reloading…" : "Reload"}
          </Button>
        </div>
      ) : null}
      <SelectField
        id="tx-detail-category"
        label="Category"
        value={draft.categoryId}
        options={categoryOptions}
        placeholder={transaction.category_id === null ? "No category" : undefined}
        onChange={(event) => {
          const categoryId = event.target.value;
          setDraft((current) => ({ ...current, categoryId }));
        }}
      />
      <SelectField
        id="tx-detail-tax"
        label="Tax section"
        value={draft.taxSection}
        options={TAX_OPTIONS}
        onChange={(event) => {
          const section = parseTaxSection(event.target.value);
          if (section !== null) {
            setDraft((current) => ({ ...current, taxSection: section }));
          }
        }}
      />
      {canEditSplits(transaction) ? (
        <EditSplitArea
          people={peopleState}
          onRetry={people.reload}
          rows={shownRows}
          totalMinor={transaction.amount_minor}
          issue={splitIssue}
          onChange={handleSplitRowsChange}
        />
      ) : null}
      <TextareaField
        id="tx-detail-notes"
        label="Notes"
        value={draft.notes}
        maxLength={2000}
        onChange={(notes) => setDraft((current) => ({ ...current, notes }))}
      />
      {error ? (
        <p className="field-error" role="alert">
          {error}
        </p>
      ) : null}
      <div className="tx-action-row">
        <Button variant="primary" type="submit" disabled={!canSave}>
          {saving ? "Saving…" : "Save Changes"}
        </Button>
      </div>
    </form>
  );
}

interface EditSplitAreaProps {
  people: LoadState<Split[]>;
  onRetry: () => void;
  rows: SplitRowDraft[];
  totalMinor: number;
  issue: SplitProblem | null;
  onChange: (rows: SplitRowDraft[]) => void;
}

// The people section waits for the saved people. Other fields stay editable meanwhile, and nothing is sent
// for people until they have loaded.
function EditSplitArea({ people, onRetry, rows, totalMinor, issue, onChange }: EditSplitAreaProps) {
  if (people.status === "loading") {
    return (
      <p role="status" className="caption">
        Loading who you split with…
      </p>
    );
  }
  if (people.status === "error") {
    return <LoadError message={PEOPLE_ERROR_MESSAGE} onRetry={onRetry} />;
  }
  return <SplitSection rows={rows} totalMinor={totalMinor} problem={issue} onChange={onChange} />;
}
