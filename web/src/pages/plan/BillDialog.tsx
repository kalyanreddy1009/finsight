import { useState, type Dispatch, type FormEvent, type SetStateAction } from "react";
import { createRecurring, updateRecurring, type RecurringFrequency, type RecurringRule, type RecurringSuggestion } from "../../api/recurring";
import type { Category } from "../../api/types";
import { Button } from "../../components/Button";
import { Dialog } from "../../components/Dialog";
import { Field } from "../../components/Field";
import { SelectField } from "../../components/SelectField";
import { todayIso } from "../accounts/format";
import { expenseCategoriesOf } from "./budgetForm";
import { billPatchBody, initialBillForm, validateBillForm, type BillFormErrors, type BillFormValues } from "./billForm";
import { FREQUENCY_OPTIONS, errorText } from "./planFormat";

interface BillDialogProps {
  open: boolean;
  // The bill being edited, or null to add a new one.
  rule: RecurringRule | null;
  // Set when adding a bill from a suggested charge: the form starts from it.
  suggestion?: RecurringSuggestion;
  categories: readonly Category[] | null;
  onClose: () => void;
  onSaved: (rule: RecurringRule) => void;
}

export function BillDialog({ open, rule, suggestion, categories, onClose, onSaved }: BillDialogProps) {
  // The title keeps the last mode while the dialog closes, so it does not flip to "Add Bill" mid-close.
  const [editing, setEditing] = useState(rule !== null);
  if (open && editing !== (rule !== null)) {
    setEditing(rule !== null);
  }
  return (
    <Dialog open={open} title={editing ? "Edit Bill" : "Add Bill"} onClose={onClose}>
      {open ? <BillForm rule={rule} suggestion={suggestion} categories={categories} onCancel={onClose} onSaved={onSaved} /> : null}
    </Dialog>
  );
}

interface BillFormProps {
  rule: RecurringRule | null;
  suggestion: RecurringSuggestion | undefined;
  categories: readonly Category[] | null;
  onCancel: () => void;
  onSaved: (rule: RecurringRule) => void;
}

// A suggested category that arrives before the categories load is applied once they have loaded. It is applied only
// while the category is still empty, so a category the owner picked is never overwritten.
function useSuggestedCategory(
  categories: readonly Category[] | null,
  suggestion: RecurringSuggestion | undefined,
  setValues: Dispatch<SetStateAction<BillFormValues>>,
) {
  const [waitingId, setWaitingId] = useState<string | undefined>(() => (categories === null ? suggestion?.category_id : undefined));
  if (categories !== null && waitingId !== undefined) {
    // Applied during render, once, so the form never waits on an effect to show the suggested category.
    setWaitingId(undefined);
    if (expenseCategoriesOf(categories).some((category) => category.id === waitingId)) {
      setValues((previous) => (previous.categoryId === "" ? { ...previous, categoryId: waitingId } : previous));
    }
  }
}

// The merchant is fixed for a saved bill and for a bill added from a suggestion; each says why.
function merchantHint(rule: RecurringRule | null, suggestion: RecurringSuggestion | undefined): string | undefined {
  if (rule !== null) {
    return "The merchant cannot be changed. Delete the bill and add it again to rename it.";
  }
  return suggestion === undefined ? undefined : "This bill is linked to the merchant in your transactions.";
}

// Mounted only while the dialog is open, so every opening starts from the saved bill, the suggestion, or an empty form.
function BillForm({ rule, suggestion, categories, onCancel, onSaved }: BillFormProps) {
  const expenses = expenseCategoriesOf(categories ?? []);
  const [values, setValues] = useState<BillFormValues>(() => initialBillForm(rule, suggestion, expenses, todayIso()));
  useSuggestedCategory(categories, suggestion, setValues);
  const [errors, setErrors] = useState<BillFormErrors>({});
  const [serverError, setServerError] = useState<string | null>(null);
  const [saving, setSaving] = useState(false);

  function update(patch: Partial<BillFormValues>) {
    setValues((previous) => ({ ...previous, ...patch }));
  }

  async function handleSubmit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const result = validateBillForm(values);
    setErrors(result.errors);
    setServerError(null);
    if (result.body === null) {
      return;
    }
    setSaving(true);
    try {
      if (rule === null) {
        onSaved(await createRecurring(result.body));
        return;
      }
      const patch = billPatchBody(rule, result.body);
      onSaved(Object.keys(patch).length === 0 ? rule : await updateRecurring(rule.id, patch));
    } catch (error) {
      setServerError(errorText(error, "Could not save. Try again."));
      setSaving(false);
    }
  }

  const categoryOptions = expenses.map((category) => ({ value: category.id, label: category.name }));
  return (
    <form className="form-stack" onSubmit={(event) => void handleSubmit(event)} noValidate>
      <Field
        id="bill-merchant"
        label="Merchant"
        autoComplete="off"
        value={values.merchant}
        disabled={saving || rule !== null || suggestion !== undefined}
        hint={merchantHint(rule, suggestion)}
        error={errors.merchant}
        onChange={(event) => update({ merchant: event.target.value })}
      />
      <Field
        id="bill-amount"
        label="Amount (₹)"
        inputMode="decimal"
        autoComplete="off"
        value={values.amount}
        disabled={saving}
        error={errors.amount}
        onChange={(event) => update({ amount: event.target.value })}
      />
      <SelectField
        id="bill-category"
        label="Category"
        placeholder="Choose a category"
        value={values.categoryId}
        options={categoryOptions}
        hint={categories === null ? "Categories are still loading." : undefined}
        error={errors.category}
        disabled={saving}
        onChange={(event) => update({ categoryId: event.target.value })}
      />
      <SelectField
        id="bill-frequency"
        label="Frequency"
        value={values.frequency}
        options={FREQUENCY_OPTIONS}
        disabled={saving}
        onChange={(event) => update({ frequency: event.target.value as RecurringFrequency })}
      />
      <Field
        id="bill-next-date"
        label="Next due date"
        type="date"
        value={values.nextDate}
        disabled={saving}
        error={errors.nextDate}
        onChange={(event) => update({ nextDate: event.target.value })}
      />
      <label className="switch-row">
        <input
          type="checkbox"
          role="switch"
          className="switch"
          checked={values.mandatory}
          disabled={saving}
          onChange={(event) => update({ mandatory: event.target.checked })}
        />
        Mandatory
      </label>
      {serverError ? (
        <p className="field-error" role="alert">
          {serverError}
        </p>
      ) : null}
      <div className="dialog-actions">
        <Button variant="plain" onClick={onCancel} disabled={saving}>
          Cancel
        </Button>
        <Button type="submit" variant="primary" disabled={saving}>
          {saving ? (rule === null ? "Adding…" : "Saving…") : rule === null ? "Add Bill" : "Save Bill"}
        </Button>
      </div>
    </form>
  );
}
