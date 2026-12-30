import type { UserAccountSubtype } from "../../api/types";
import { Field } from "../../components/Field";
import {
  ACCOUNT_SUBTYPES,
  SUBTYPE_LABELS,
  editableSubtypeOptions,
  isBankSubtype,
  isCardSubtype,
  isLiabilitySubtype,
  isUserAccountSubtype,
} from "./accountOptions";
import type { AccountFormErrors, AccountFormValues, AccountTextField } from "./accountForm";
import { SelectField } from "../../components/SelectField";
import { OpeningBalanceFields, type OpeningBalanceView } from "./OpeningBalanceFields";

interface AccountFormFieldsProps {
  values: AccountFormValues;
  errors: AccountFormErrors;
  saving: boolean;
  // Edit mode shows the type where it can change, the last four digits and the opening balance.
  editing?: boolean;
  // The edit form's opening balance. Not given in the add form, which takes the balance as an opening entry.
  opening?: { view: OpeningBalanceView; onRetry: () => void };
  onText: (key: AccountTextField, value: string) => void;
  onSubtype: (subtype: UserAccountSubtype) => void;
}

export function AccountFormFields({ values, errors, saving, editing = false, opening, onText, onSubtype }: AccountFormFieldsProps) {
  const isCard = isCardSubtype(values.subtype);
  const owedLabel = isLiabilitySubtype(values.subtype) ? "Amount currently owed" : "Opening balance";
  const typeOptions = editing ? editableSubtypeOptions(values.subtype) : ACCOUNT_SUBTYPES;
  return (
    <>
      <Field
        id="account-name"
        label="Account name"
        autoComplete="off"
        maxLength={100}
        value={values.name}
        disabled={saving}
        error={errors.name}
        onChange={(event) => onText("name", event.target.value)}
      />
      {editing && isCard ? (
        <p className="field-hint">A credit card's type cannot be changed.</p>
      ) : (
        <SelectField
          id="account-type"
          label="Account type"
          value={values.subtype}
          disabled={saving}
          onChange={(event) => {
            const next = event.target.value;
            if (isUserAccountSubtype(next)) {
              onSubtype(next);
            }
          }}
        >
          {typeOptions.map((subtype) => (
            <option key={subtype} value={subtype}>
              {SUBTYPE_LABELS[subtype]}
            </option>
          ))}
        </SelectField>
      )}
      <Field
        id="account-institution"
        label="Institution"
        hint="Optional, such as the bank or fund house"
        maxLength={100}
        value={values.institution}
        disabled={saving}
        error={errors.institution}
        onChange={(event) => onText("institution", event.target.value)}
      />
      {editing && isBankSubtype(values.subtype) ? (
        <Field
          id="account-last4"
          label="Last four digits"
          hint="Optional. Used to match your statements."
          inputMode="numeric"
          maxLength={4}
          value={values.last4}
          disabled={saving}
          error={errors.last4}
          onChange={(event) => onText("last4", event.target.value)}
        />
      ) : null}
      {isCard ? (
        <>
          <Field
            id="account-credit-limit"
            label="Credit limit"
            hint="In rupees, optional"
            inputMode="decimal"
            value={values.creditLimit}
            disabled={saving}
            error={errors.creditLimit}
            onChange={(event) => onText("creditLimit", event.target.value)}
          />
          <Field
            id="account-billing-day"
            label="Billing day"
            hint="Day of the month, 1 to 31"
            inputMode="numeric"
            value={values.billingDay}
            disabled={saving}
            error={errors.billingDay}
            onChange={(event) => onText("billingDay", event.target.value)}
          />
          <Field
            id="account-due-day"
            label="Due day"
            hint="Day of the month, 1 to 31"
            inputMode="numeric"
            value={values.dueDay}
            disabled={saving}
            error={errors.dueDay}
            onChange={(event) => onText("dueDay", event.target.value)}
          />
        </>
      ) : null}
      {editing ? (
        opening ? (
          <OpeningBalanceFields
            view={opening.view}
            values={values}
            errors={errors}
            saving={saving}
            owedLabel={owedLabel}
            onText={onText}
            onRetry={opening.onRetry}
          />
        ) : null
      ) : (
        <>
          <Field
            id="account-opening-balance"
            label={owedLabel}
            hint="In rupees. Leave blank if there is no balance yet."
            inputMode="decimal"
            value={values.openingBalance}
            disabled={saving}
            error={errors.openingBalance}
            onChange={(event) => onText("openingBalance", event.target.value)}
          />
          <Field
            id="account-opening-date"
            label="Opening date"
            type="date"
            hint="Required when a balance is entered"
            value={values.openingDate}
            disabled={saving}
            error={errors.openingDate}
            onChange={(event) => onText("openingDate", event.target.value)}
          />
        </>
      )}
    </>
  );
}
