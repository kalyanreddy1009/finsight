import { useEffect, useRef, useState, type FormEvent } from "react";
import { createTransaction, getRefundSummary, type RefundSummary } from "../../api/transactions";
import type { Account, Transaction } from "../../api/types";
import { Button } from "../../components/Button";
import { Field } from "../../components/Field";
import { LoadError } from "../../components/LoadError";
import { Money } from "../../components/Money";
import { SelectField } from "../../components/SelectField";
import { formatMinor } from "../../lib/money";
import { useLoader } from "../../hooks/useLoader";
import { useReportBusy } from "../../hooks/useReportBusy";
import { describeError, hasErrorCode } from "./transactionErrors";
import { toIsoDate } from "./transactionForm";
import { isSplitExpense } from "./transactionLabels";
import { minorToInput, validateRefund, type RefundDraft, type RefundErrors } from "./refundForm";

interface RefundSectionProps {
  transaction: Transaction;
  accounts: readonly Account[];
  onRefunded: () => void;
  onBusyChange?: (busy: boolean) => void;
}

const TRIGGER_ID = "tx-refund-open";
const AMOUNT_ID = "tx-refund-amount";

// Starts on the purchase date when it is later than today, so a refund is never dated before the purchase.
function startingDate(transaction: Transaction): string {
  const today = toIsoDate(new Date());
  return transaction.transaction_date > today ? transaction.transaction_date : today;
}

// Records a refund of an expense. Shows what was refunded so far and what can still be refunded.
export function RefundSection({ transaction, accounts, onRefunded, onBusyChange }: RefundSectionProps) {
  const loader = useLoader(() => getRefundSummary(transaction.id));
  const [open, setOpen] = useState(false);
  const [submitting, setSubmitting] = useState(false);
  const [draft, setDraft] = useState<RefundDraft>(() => ({
    amount: "",
    date: "",
    accountId: "",
    provisional: true,
  }));
  const [errors, setErrors] = useState<RefundErrors>({});
  const [submitError, setSubmitError] = useState<string | null>(null);
  // Synchronous re-entry guard: a second click before the state update must not post a second refund.
  const inFlight = useRef(false);
  // One key for the section: a retry after a lost or failed response reuses it, so the server de-duplicates.
  const idempotencyKey = useRef(crypto.randomUUID());
  const wasOpen = useRef(false);
  useReportBusy(submitting, onBusyChange);

  useEffect(() => {
    if (open) {
      document.getElementById(AMOUNT_ID)?.focus();
    } else if (wasOpen.current) {
      document.getElementById(TRIGGER_ID)?.focus();
    }
    wasOpen.current = open;
  }, [open]);

  if (loader.state.status === "loading") {
    return null;
  }
  if (loader.state.status === "error") {
    return <LoadError message="Refund details could not be loaded." onRetry={loader.reload} />;
  }
  const summary: RefundSummary = loader.state.data;
  const refundedLine =
    summary.refunded_minor > 0 ? (
      <p className="caption">
        Refunded so far: <Money minor={summary.refunded_minor} />
      </p>
    ) : null;
  if (summary.refundable_minor === 0) {
    return (
      <>
        {refundedLine}
        {submitError ? (
          <p className="field-error" role="alert">
            {submitError}
          </p>
        ) : null}
      </>
    );
  }

  const accountOptions = accounts
    .filter((account) => account.is_active)
    .map((account) => ({ value: account.id, label: account.name }));
  // Cash never gets a bank statement, so a provisional cash refund would stay provisional for good.
  const isCash = (accountId: string) =>
    accounts.some((account) => account.id === accountId && account.account_subtype === "CASH");

  function openForm() {
    const refundable = summary.refundable_minor;
    const originAccount = accounts.find((account) => account.id === transaction.account_id && account.is_active);
    setDraft({
      amount: minorToInput(refundable),
      date: startingDate(transaction),
      accountId: originAccount?.id ?? "",
      provisional: true,
    });
    setErrors({});
    setSubmitError(null);
    setOpen(true);
  }

  function closeForm() {
    setOpen(false);
  }

  const update = (patch: Partial<RefundDraft>) => setDraft((current) => ({ ...current, ...patch }));

  async function handleSubmit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (inFlight.current || submitting) {
      return;
    }
    const cash = isCash(draft.accountId);
    const result = validateRefund({ ...draft, provisional: cash ? false : draft.provisional }, transaction, summary.refundable_minor);
    setErrors(result.errors);
    setSubmitError(null);
    if (result.body === null) {
      return;
    }
    inFlight.current = true;
    setSubmitting(true);
    try {
      await createTransaction(result.body, idempotencyKey.current);
      onRefunded();
    } catch (failure) {
      inFlight.current = false;
      setSubmitting(false);
      setSubmitError(describeError(failure));
      // The server refused it, perhaps because another refund was recorded meanwhile: show the current limit.
      if (hasErrorCode(failure, "VALIDATION_ERROR")) {
        loader.reload();
      }
    }
  }

  if (!open) {
    return (
      <>
        {refundedLine}
        <div className="tx-action-row">
          <Button id={TRIGGER_ID} variant="secondary" onClick={openForm}>
            Record refund
          </Button>
        </div>
      </>
    );
  }

  const shareHint = isSplitExpense(transaction) ? " That is your share." : "";
  const showSwitch = !isCash(draft.accountId);

  return (
    <>
      {refundedLine}
      <form className="panel tx-notice form-stack" noValidate aria-label="Record refund" onSubmit={handleSubmit}>
        <Field
          id={AMOUNT_ID}
          label="Refund amount (₹)"
          inputMode="decimal"
          autoComplete="off"
          hint={`Up to ${formatMinor(summary.refundable_minor)}.${shareHint}`}
          value={draft.amount}
          error={errors.amount}
          onChange={(event) => update({ amount: event.target.value })}
        />
        <Field
          id="tx-refund-date"
          type="date"
          label="Date received"
          value={draft.date}
          error={errors.date}
          onChange={(event) => update({ date: event.target.value })}
        />
        <SelectField
          id="tx-refund-account"
          label="Refunded to"
          value={draft.accountId}
          options={accountOptions}
          placeholder="Choose an account"
          error={errors.accountId}
          onChange={(event) => update({ accountId: event.target.value })}
        />
        {showSwitch ? (
          <div className="field">
            <label className="switch-row">
              <input
                type="checkbox"
                role="switch"
                className="switch"
                aria-describedby="tx-refund-provisional-hint"
                checked={draft.provisional}
                onChange={(event) => update({ provisional: event.target.checked })}
              />
              Provisional until my statement arrives
            </label>
            <p id="tx-refund-provisional-hint" className="field-hint">
              It counts now. A statement row for the same account and amount, dated within 3 days, normally confirms it
              instead of adding it twice.
            </p>
          </div>
        ) : null}
        {submitError ? (
          <p className="field-error" role="alert">
            {submitError}
          </p>
        ) : null}
        <div className="tx-action-row">
          <Button variant="primary" type="submit" aria-disabled={submitting || undefined}>
            {submitting ? "Saving…" : "Save refund"}
          </Button>
          <Button variant="plain" onClick={closeForm} disabled={submitting}>
            Cancel
          </Button>
        </div>
      </form>
    </>
  );
}
