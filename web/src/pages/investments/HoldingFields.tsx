import type { AssetClass, Holding } from "../../api/wealth";
import type { Account } from "../../api/types";
import { Field } from "../../components/Field";
import { SelectField } from "../../components/SelectField";
import type { HoldingFormErrors, HoldingFormValues } from "./holdingForm";
import { CLASS_LABELS, CLASS_OPTIONS, isUnitless } from "./labels";

interface FieldsProps {
  values: HoldingFormValues;
  errors: HoldingFormErrors;
  saving: boolean;
  onChange: (key: keyof HoldingFormValues, value: string) => void;
}

interface HoldingFieldsProps extends FieldsProps {
  // The holding being edited, or null when adding one.
  holding: Holding | null;
  accounts: readonly Account[];
}

// Which account and class. Neither can change once the holding exists.
function Placement({ holding, accounts, values, saving, onChange }: HoldingFieldsProps) {
  if (holding !== null) {
    return <p className="caption">Class: {CLASS_LABELS[holding.asset_class]}</p>;
  }
  return (
    <>
      <SelectField
        id="holding-account"
        label="Account"
        value={values.accountId}
        options={accounts.map((account) => ({ value: account.id, label: account.name }))}
        disabled={saving}
        onChange={(event) => onChange("accountId", event.target.value)}
      />
      <SelectField
        id="holding-class"
        label="Class"
        value={values.assetClass}
        options={CLASS_OPTIONS}
        disabled={saving}
        onChange={(event) => onChange("assetClass", event.target.value as AssetClass)}
      />
    </>
  );
}

type TextName = Exclude<keyof HoldingFormValues, "accountId" | "assetClass">;

function TextField({ name, label, hint, decimal, values, errors, saving, onChange }: FieldsProps & {
  name: TextName;
  label: string;
  hint?: string;
  decimal?: boolean;
}) {
  return (
    <Field
      id={`holding-${name}`}
      label={label}
      hint={hint}
      type={name === "date" ? "date" : "text"}
      inputMode={decimal ? "decimal" : undefined}
      autoComplete="off"
      value={values[name]}
      error={errors[name]}
      disabled={saving}
      onChange={(event) => onChange(name, event.target.value)}
    />
  );
}

export function HoldingFields(props: HoldingFieldsProps) {
  const unitless = isUnitless(props.values.assetClass);
  return (
    <>
      <Placement {...props} />
      <TextField {...props} name="name" label="Name" />
      {unitless ? null : <TextField {...props} name="isin" label="ISIN (optional)" />}
      <TextField {...props} name="folio" label="Folio number (optional)" />
      {unitless ? (
        <TextField {...props} name="value" label="Current value (₹)" decimal />
      ) : (
        <>
          <TextField {...props} name="units" label="Units" decimal />
          <TextField {...props} name="price" label="Price per unit (₹)" decimal />
        </>
      )}
      <TextField {...props} name="cost" label="Cost (₹)" hint="What you paid in total. Leave blank if you do not know." decimal />
      <TextField {...props} name="date" label="Value date" />
    </>
  );
}
