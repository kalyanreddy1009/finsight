import { useRef, useState, type FormEvent } from "react";
import { addCashflow, type Cashflow, type FlowKind } from "../../api/wealth";
import { Button } from "../../components/Button";
import { Field } from "../../components/Field";
import { SelectField } from "../../components/SelectField";
import { hasErrorCode } from "../transactions/transactionErrors";
import { messageFor, todayIso } from "../accounts/format";
import { emptyFlow, flowHasUnits, validateFlowForm, type FlowFormErrors, type FlowFormValues } from "./flowEntry";
import { KIND_OPTIONS } from "./labels";

const KEY_REUSED_MESSAGE = "This entry may already have been added. Check the list before trying again.";

interface FlowFormProps {
  holdingId: string;
  unitless: boolean;
  onAdded: (flow: Cashflow, holdingVersion: number) => void;
  onRefresh: () => void;
  onBusyChange: (busy: boolean) => void;
}

function useFlowSave({ holdingId, unitless, onAdded, onRefresh, onBusyChange }: FlowFormProps) {
  // One key per attempt-until-success, so a retry after a lost response cannot add the entry twice.
  const key = useRef(crypto.randomUUID());
  const [values, setValues] = useState<FlowFormValues>(() => emptyFlow(todayIso()));
  const [errors, setErrors] = useState<FlowFormErrors>({});
  const [serverError, setServerError] = useState<string | null>(null);
  const [saving, setSaving] = useState(false);

  const update = (patch: Partial<FlowFormValues>) => setValues((previous) => ({ ...previous, ...patch }));
  function busy(next: boolean) {
    setSaving(next);
    onBusyChange(next);
  }

  async function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const result = validateFlowForm(values, unitless, todayIso());
    setErrors(result.errors);
    setServerError(null);
    if (result.body === null) {
      return;
    }
    busy(true);
    try {
      const added = await addCashflow(holdingId, result.body, key.current);
      key.current = crypto.randomUUID();
      update({ amount: "", units: "" });
      onAdded(added.flow, added.holdingVersion);
    } catch (error) {
      const reused = hasErrorCode(error, "IDEMPOTENCY_KEY_REUSED");
      setServerError(reused ? KEY_REUSED_MESSAGE : messageFor(error));
      if (reused) {
        onRefresh();
      }
    }
    busy(false);
  }

  return { values, errors, serverError, saving, update, submit };
}

export function FlowForm(props: FlowFormProps) {
  const { values, errors, serverError, saving, update, submit } = useFlowSave(props);
  const field = (name: "date" | "amount" | "units", label: string) => (
    <Field
      id={`flow-${name}`}
      label={label}
      type={name === "date" ? "date" : "text"}
      inputMode={name === "date" ? undefined : "decimal"}
      autoComplete="off"
      value={values[name]}
      error={errors[name]}
      disabled={saving}
      onChange={(event) => update({ [name]: event.target.value })}
    />
  );

  return (
    <form className="form-stack" onSubmit={(event) => void submit(event)} noValidate>
      <h3 className="headline">Add an entry</h3>
      <SelectField
        id="flow-kind"
        label="Kind"
        value={values.kind}
        options={KIND_OPTIONS}
        disabled={saving}
        onChange={(event) => update({ kind: event.target.value as FlowKind })}
      />
      {field("date", "Date")}
      {field("amount", "Amount (₹)")}
      {flowHasUnits(values.kind, props.unitless) ? field("units", "Units") : null}
      {serverError ? (
        <p className="field-error" role="alert">
          {serverError}
        </p>
      ) : null}
      <div className="dialog-actions">
        <Button type="submit" variant="primary" disabled={saving}>
          {saving ? "Adding…" : "Add entry"}
        </Button>
      </div>
    </form>
  );
}
