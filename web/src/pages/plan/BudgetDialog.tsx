import { useState, type FormEvent } from "react";
import { saveBudget, type Budget, type BudgetResponse } from "../../api/budgets";
import type { Category } from "../../api/types";
import { Button } from "../../components/Button";
import { Dialog } from "../../components/Dialog";
import { Field } from "../../components/Field";
import { SelectField } from "../../components/SelectField";
import { useReportBusy } from "../../hooks/useReportBusy";
import {
  alertLevelsFor,
  alertOptionsFor,
  budgetFormFor,
  DEFAULT_ALERT_PCT,
  expenseCategoriesOf,
  validateBudgetForm,
  type BudgetFormErrors,
  type BudgetFormValues,
} from "./budgetForm";
import { errorText } from "./planFormat";

interface BudgetDialogProps {
  open: boolean;
  month: string;
  budget: Budget | null;
  categories: readonly Category[] | null;
  onClose: () => void;
  onSaved: (response: BudgetResponse) => void;
}

export function BudgetDialog({ open, month, budget, categories, onClose, onSaved }: BudgetDialogProps) {
  const title = budget === null ? "Set budget" : "Edit budget";
  const [busy, setBusy] = useState(false);
  return (
    <Dialog open={open} title={title} onClose={onClose} busy={busy}>
      {open ? (
        <BudgetForm
          month={month}
          budget={budget}
          categories={categories}
          onCancel={onClose}
          onSaved={onSaved}
          onBusyChange={setBusy}
        />
      ) : null}
    </Dialog>
  );
}

interface BudgetFormProps {
  month: string;
  budget: Budget | null;
  categories: readonly Category[] | null;
  onCancel: () => void;
  onSaved: (response: BudgetResponse) => void;
  onBusyChange: (busy: boolean) => void;
}

const NO_ERRORS: BudgetFormErrors = { totalError: null, categoryErrors: {} };

// Mounted only while the dialog is open, so every opening starts from the saved budget.
function BudgetForm({ month, budget, categories, onCancel, onSaved, onBusyChange }: BudgetFormProps) {
  const expenses = expenseCategoriesOf(categories ?? []);
  const stored = budget?.categories ?? [];
  const [values, setValues] = useState<BudgetFormValues>(() => budgetFormFor(budget, expenses));
  const [levels, setLevels] = useState<Record<string, number>>({});
  // Edits lie over the saved budget, so a category that loads after the dialog opened shows and keeps its line.
  const limits = { ...budgetFormFor(budget, expenses).categories, ...values.categories };
  const shownLevels = { ...alertLevelsFor(stored, expenses), ...levels };
  const [errors, setErrors] = useState<BudgetFormErrors>(NO_ERRORS);
  const [serverError, setServerError] = useState<string | null>(null);
  const [saving, setSaving] = useState(false);
  useReportBusy(saving, onBusyChange);

  function setTotal(total: string) {
    setValues((previous) => ({ ...previous, total }));
  }

  function setCategoryLimit(categoryId: string, text: string) {
    setValues((previous) => ({ ...previous, categories: { ...previous.categories, [categoryId]: text } }));
  }

  function setCategoryLevel(categoryId: string, level: number) {
    setLevels((previous) => ({ ...previous, [categoryId]: level }));
  }

  async function handleSubmit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    // Without the loaded categories a save would drop their limits, so it is refused.
    if (categories === null) {
      return;
    }
    const result = validateBudgetForm({ total: values.total, categories: limits }, expenses, stored, shownLevels);
    setErrors({ totalError: result.totalError, categoryErrors: result.categoryErrors });
    setServerError(null);
    if (result.body === null) {
      return;
    }
    setSaving(true);
    try {
      onSaved(await saveBudget(month, result.body));
    } catch (error) {
      setServerError(errorText(error, "Could not save. Try again."));
      setSaving(false);
    }
  }

  return (
    <form className="form-stack" onSubmit={(event) => void handleSubmit(event)} noValidate>
      <Field
        id="budget-total"
        label="Total limit (₹)"
        inputMode="decimal"
        autoComplete="off"
        value={values.total}
        disabled={saving}
        error={errors.totalError ?? undefined}
        onChange={(event) => setTotal(event.target.value)}
      />
      <fieldset className="plan-fieldset">
        <legend>Category limits (optional)</legend>
        {categories === null ? <p className="field-hint">Categories are still loading.</p> : null}
        {categories !== null && expenses.length === 0 ? <p className="field-hint">No spending categories yet.</p> : null}
        {expenses.length > 0 ? <p className="field-hint">Leave a category blank for no limit.</p> : null}
        {expenses.length > 0 ? (
          <p className="field-hint">Home warns you when spending reaches the alert level.</p>
        ) : null}
        {expenses.map((category) => (
          <CategoryLimitRow
            key={category.id}
            category={category}
            limit={limits[category.id] ?? ""}
            error={errors.categoryErrors[category.id]}
            level={shownLevels[category.id] ?? DEFAULT_ALERT_PCT}
            saving={saving}
            onLimitChange={(text) => setCategoryLimit(category.id, text)}
            onLevelChange={(level) => setCategoryLevel(category.id, level)}
          />
        ))}
      </fieldset>
      {serverError ? (
        <p className="field-error" role="alert">
          {serverError}
        </p>
      ) : null}
      <div className="dialog-actions">
        <Button variant="plain" onClick={onCancel} disabled={saving}>
          Cancel
        </Button>
        <Button type="submit" variant="primary" disabled={saving || categories === null}>
          {saving ? "Saving…" : "Save budget"}
        </Button>
      </div>
    </form>
  );
}

interface CategoryLimitRowProps {
  category: Category;
  limit: string;
  error: string | undefined;
  level: number;
  saving: boolean;
  onLimitChange: (text: string) => void;
  onLevelChange: (level: number) => void;
}

// The alert level is shown once the category has a limit. Its value is kept while the limit is blank.
function CategoryLimitRow({ category, limit, error, level, saving, onLimitChange, onLevelChange }: CategoryLimitRowProps) {
  return (
    <div className="plan-limit-row">
      <Field
        id={`budget-category-${category.id}`}
        label={`${category.name} limit (₹)`}
        inputMode="decimal"
        autoComplete="off"
        value={limit}
        disabled={saving}
        error={error}
        onChange={(event) => onLimitChange(event.target.value)}
      />
      {limit.trim() === "" ? null : (
        <SelectField
          id={`budget-alert-${category.id}`}
          label="Alert at"
          aria-label={`${category.name}: alert at`}
          options={alertOptionsFor(level)}
          value={String(level)}
          disabled={saving}
          onChange={(event) => onLevelChange(Number(event.target.value))}
        />
      )}
    </div>
  );
}
