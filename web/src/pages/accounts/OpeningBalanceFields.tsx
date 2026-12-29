import { Button } from "../../components/Button";
import { Field } from "../../components/Field";
import type { AccountFormErrors, AccountFormValues, AccountTextField } from "./accountForm";

export type OpeningBalanceView =
  | { status: "loading" }
  | { status: "failed"; message: string }
  | { status: "locked" }
  | { status: "editable" };

const LOADING_HINT = "Loading…";
const AMOUNT_HINT = "In rupees. Changing this corrects your balance from that date.";
const LOCKED_HINT = "Imported statements set this account's opening balance.";

interface OpeningBalanceFieldsProps {
  view: OpeningBalanceView;
  values: AccountFormValues;
  errors: AccountFormErrors;
  saving: boolean;
  owedLabel: string;
  onText: (key: AccountTextField, value: string) => void;
  onRetry: () => void;
}

// The edit form's opening balance: fields while loading or when editable, a retry when the load failed,
// and a note when an import set the balance.
export function OpeningBalanceFields({ view, values, errors, saving, owedLabel, onText, onRetry }: OpeningBalanceFieldsProps) {
  if (view.status === "locked") {
    return <p className="field-hint">{LOCKED_HINT}</p>;
  }
  if (view.status === "failed") {
    return (
      <div className="field">
        <p className="field-error" role="alert">
          {view.message}
        </p>
        <Button variant="secondary" onClick={onRetry} disabled={saving}>
          Try again
        </Button>
      </div>
    );
  }
  const loading = view.status === "loading";
  return (
    <>
      <Field
        id="account-opening-balance"
        label={owedLabel}
        hint={loading ? LOADING_HINT : AMOUNT_HINT}
        inputMode="decimal"
        value={values.openingBalance}
        disabled={saving || loading}
        error={errors.openingBalance}
        onChange={(event) => onText("openingBalance", event.target.value)}
      />
      <Field
        id="account-opening-date"
        label="Opening date"
        type="date"
        hint={loading ? LOADING_HINT : undefined}
        value={values.openingDate}
        disabled={saving || loading}
        error={errors.openingDate}
        onChange={(event) => onText("openingDate", event.target.value)}
      />
    </>
  );
}
