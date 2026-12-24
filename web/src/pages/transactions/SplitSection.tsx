import { useRef } from "react";
import { formatMinor } from "../../lib/money";
import { Button } from "../../components/Button";
import { Field } from "../../components/Field";
import { MAX_SPLIT_PEOPLE, newSplitRow, yourShareMinor, type SplitRowDraft } from "./transactionForm";

// Matches the API limit on a person's name.
const NAME_MAX_LENGTH = 100;

interface SplitSectionProps {
  rows: SplitRowDraft[];
  totalMinor: number | null;
  error?: string;
  onChange: (rows: SplitRowDraft[]) => void;
}

// Optional expense split. The share is what remains after the friends' amounts.
export function SplitSection({ rows, totalMinor, error, onChange }: SplitSectionProps) {
  const addAreaRef = useRef<HTMLDivElement>(null);
  const updateRow = (id: string, patch: Partial<SplitRowDraft>) =>
    onChange(rows.map((row) => (row.id === id ? { ...row, ...patch } : row)));
  // Focus moves to Add Person because the removed row's button is about to disappear.
  const removeRow = (id: string) => {
    onChange(rows.filter((row) => row.id !== id));
    addAreaRef.current?.querySelector("button")?.focus();
  };
  const anyRepaid = rows.some((row) => (row.settledMinor ?? 0) > 0);

  return (
    <fieldset className="panel tx-split">
      <legend className="section-title tx-split-title">Split with friends</legend>
      <p className="field-hint">Optional. Enter what each person owes you. The rest is your share.</p>
      {anyRepaid ? <p className="field-hint">People who have paid you back can&apos;t be removed.</p> : null}
      {rows.map((row, index) => (
        <SplitPersonRow
          key={row.id}
          row={row}
          number={index + 1}
          onUpdate={(patch) => updateRow(row.id, patch)}
          onRemove={() => removeRow(row.id)}
        />
      ))}
      <div className="tx-action-row" ref={addAreaRef}>
        <Button
          variant="secondary"
          disabled={rows.length >= MAX_SPLIT_PEOPLE}
          onClick={() => onChange([...rows, newSplitRow()])}
        >
          Add Person
        </Button>
      </div>
      {totalMinor !== null ? (
        <p className="row-title tx-share" aria-live="polite">
          Your share: {formatMinor(yourShareMinor(totalMinor, rows))}
        </p>
      ) : null}
      {error ? (
        <p className="field-error" role="alert">
          {error}
        </p>
      ) : null}
    </fieldset>
  );
}

interface SplitPersonRowProps {
  row: SplitRowDraft;
  number: number;
  onUpdate: (patch: Partial<SplitRowDraft>) => void;
  onRemove: () => void;
}

// A person who has paid anything back cannot be removed; the server refuses it.
function SplitPersonRow({ row, number, onUpdate, onRemove }: SplitPersonRowProps) {
  const repaidMinor = row.settledMinor ?? 0;
  const repaid = repaidMinor > 0;
  return (
    <div className="tx-split-row">
      <Field
        id={`tx-split-name-${row.id}`}
        label={`Person ${number} name`}
        maxLength={NAME_MAX_LENGTH}
        value={row.name}
        hint={row.vpa === undefined ? undefined : `UPI ID: ${row.vpa}`}
        onChange={(event) => onUpdate({ name: event.target.value })}
      />
      <Field
        id={`tx-split-owed-${row.id}`}
        label={`Person ${number} owes (₹)`}
        inputMode="decimal"
        value={row.owed}
        hint={repaid ? `Paid back ${formatMinor(repaidMinor)}` : undefined}
        onChange={(event) => onUpdate({ owed: event.target.value })}
      />
      {repaid ? null : (
        <Button variant="plain" aria-label={`Remove person ${number}`} onClick={onRemove}>
          Remove
        </Button>
      )}
    </div>
  );
}
