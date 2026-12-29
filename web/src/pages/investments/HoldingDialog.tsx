import { useRef, useState, type FormEvent } from "react";
import { createHolding, updateHolding, type Holding } from "../../api/wealth";
import type { Account } from "../../api/types";
import { Button } from "../../components/Button";
import { Dialog } from "../../components/Dialog";
import { useReportBusy } from "../../hooks/useReportBusy";
import { hasErrorCode } from "../transactions/transactionErrors";
import { messageFor, todayIso } from "../accounts/format";
import { HoldingFields } from "./HoldingFields";
import { mayHaveChanged, writeFailureMessage } from "./writeFailure";
import {
  holdingCreateBody,
  holdingFormFor,
  holdingPatch,
  validateHoldingForm,
  type HoldingFields as ValidFields,
  type HoldingFormErrors,
  type HoldingFormValues,
} from "./holdingForm";

const CHANGED_MESSAGE =
  "This holding was changed somewhere else. Close this window and open it again to see the latest details.";
const KEY_REUSED_MESSAGE = "This holding may already have been added. Check your holdings before trying again.";
const FIGURE_KEYS: readonly (keyof HoldingFormValues)[] = ["units", "price", "value"];

// Null holding adds one; otherwise that holding is edited.
export interface HoldingDialogState {
  holding: Holding | null;
}

interface HoldingDialogProps {
  state: HoldingDialogState | null;
  accounts: readonly Account[];
  onClose: () => void;
  onSaved: (message: string) => void;
  onRefresh: () => void;
}

export function HoldingDialog({ state, ...rest }: HoldingDialogProps) {
  const [busy, setBusy] = useState(false);
  const title = state?.holding ? "Edit holding" : "Add holding";
  return (
    <Dialog open={state !== null} title={title} onClose={rest.onClose} busy={busy}>
      {state !== null ? <HoldingForm holding={state.holding} {...rest} onBusyChange={setBusy} /> : null}
    </Dialog>
  );
}

type FormProps = Omit<HoldingDialogProps, "state"> & { holding: Holding | null; onBusyChange: (busy: boolean) => void };

// The form's values. While editing, the value date is today for as long as a figure differs from where it started,
// until the person sets a date.
function useHoldingValues(holding: Holding | null, accountId: string) {
  const [initial] = useState(() => holdingFormFor(holding, accountId, todayIso()));
  const [values, setValues] = useState(initial);
  const dateTouched = useRef(false);
  function change(key: keyof HoldingFormValues, value: string) {
    if (key === "date") {
      dateTouched.current = true;
    }
    setValues((previous) => {
      const next = { ...previous, [key]: value };
      if (holding === null || dateTouched.current) {
        return next;
      }
      const changed = FIGURE_KEYS.some((figure) => next[figure] !== initial[figure]);
      return { ...next, date: changed ? todayIso() : initial.date };
    });
  }
  return { values, change };
}

// Saving, with one idempotency key per attempt-until-success so a retry cannot add a second holding.
function useHoldingSave(props: FormProps, holding: Holding | null) {
  const key = useRef(crypto.randomUUID());
  const [saving, setSaving] = useState(false);
  const [serverError, setServerError] = useState<string | null>(null);
  const [isinError, setIsinError] = useState<string | undefined>(undefined);
  useReportBusy(saving, props.onBusyChange);

  function fail(error: unknown) {
    if (hasErrorCode(error, "INVALID_ISIN")) {
      setIsinError(messageFor(error));
    } else if (hasErrorCode(error, "VERSION_CONFLICT")) {
      setServerError(CHANGED_MESSAGE);
    } else if (hasErrorCode(error, "IDEMPOTENCY_KEY_REUSED")) {
      setServerError(KEY_REUSED_MESSAGE);
    } else {
      setServerError(writeFailureMessage(error));
    }
    if (mayHaveChanged(error) || hasErrorCode(error, "IDEMPOTENCY_KEY_REUSED")) {
      props.onRefresh();
    }
    setSaving(false);
  }

  async function save(fields: ValidFields) {
    const patch = holding === null ? null : holdingPatch(holding, fields);
    if (patch !== null && Object.keys(patch).length === 0) {
      props.onClose();
      return;
    }
    setSaving(true);
    try {
      if (holding === null || patch === null) {
        await createHolding(holdingCreateBody(fields), key.current);
      } else {
        await updateHolding(holding.id, holding.version, patch);
      }
    } catch (error) {
      fail(error);
      return;
    }
    props.onSaved(holding === null ? `${fields.name} added.` : `${fields.name} saved.`);
  }

  function reset() {
    setServerError(null);
    setIsinError(undefined);
  }
  return { saving, serverError, isinError, save, reset };
}

// Mounted only while the dialog is open. It keeps the holding it opened with, so a reload cannot swap in a newer
// version under the form.
function HoldingForm(props: FormProps) {
  const [snapshot] = useState(props.holding);
  const { values, change } = useHoldingValues(snapshot, props.accounts[0]?.id ?? "");
  const [errors, setErrors] = useState<HoldingFormErrors>({});
  const { saving, serverError, isinError, save, reset } = useHoldingSave(props, snapshot);

  function handleSubmit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const result = validateHoldingForm(values, todayIso());
    if (snapshot?.isin && values.isin.trim() === "") {
      result.errors.isin = "An ISIN can be changed but not removed.";
    }
    setErrors(result.errors);
    reset();
    if (result.fields !== null && Object.keys(result.errors).length === 0) {
      void save(result.fields);
    }
  }

  return (
    <form className="form-stack" onSubmit={handleSubmit} noValidate>
      <HoldingFields
        holding={snapshot}
        accounts={props.accounts}
        values={values}
        errors={{ ...errors, isin: errors.isin ?? isinError }}
        saving={saving}
        onChange={change}
      />
      {serverError ? (
        <p className="field-error" role="alert">
          {serverError}
        </p>
      ) : null}
      <div className="dialog-actions">
        <Button variant="plain" onClick={props.onClose} disabled={saving}>
          Cancel
        </Button>
        <Button type="submit" variant="primary" disabled={saving}>
          {saving ? "Saving…" : snapshot === null ? "Add holding" : "Save holding"}
        </Button>
      </div>
    </form>
  );
}
