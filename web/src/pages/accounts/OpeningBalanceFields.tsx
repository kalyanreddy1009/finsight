import type { OpeningLockReason } from "../../api/accounts";
import { Button } from "../../components/Button";
import { Field } from "../../components/Field";
import type { AccountFormErrors, AccountFormValues, AccountTextField } from "./accountForm";

export type OpeningBalanceView =
  | { status: "loading" }
  | { status: "failed"; message: string }
  | { status: "locked"; reason: OpeningLockReason | null }
  | { status: "editable" };

const LOADING_HINT = "Loading…";
const AMOUNT_HINT = "In rupees, before any transactions you have added here.";
const STATEMENTS_HINT = "Imported statements set this account's opening balance.";
const CLOSED_HINT = "Reopen this account to change its opening balance.";

function lockedHint(reason: OpeningLockReason | null): string {
  return reason === "ACCOUNT_CLOSED" ? CLOSED_HINT : STATEMENTS_HINT;
}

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
    return <p className="field-hint">{lockedHint(view.reason)}</p>;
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
