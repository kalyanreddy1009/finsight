import { useEffect, useRef } from "react";
import { flushSync } from "react-dom";
import { formatMinor } from "../../lib/money";
import { Button } from "../../components/Button";
import { Field } from "../../components/Field";
import { keepsUpiId } from "./splitEdit";
import {
  MAX_SPLIT_PEOPLE,
  newSplitRow,
  yourShareMinor,
  type SplitField,
  type SplitProblem,
  type SplitRowDraft,
} from "./transactionForm";

// Matches the API limit on a person's name.
const NAME_MAX_LENGTH = 100;

export function fieldIdFor(rowId: string, field: SplitField): string {
  return field === "name" ? `tx-split-name-${rowId}` : `tx-split-owed-${rowId}`;
}

interface SplitSectionProps {
  rows: SplitRowDraft[];
  totalMinor: number | null;
  // A message shown at the bottom of the section (create form).
  error?: string;
  // A problem on one person's input is shown on that input; a total or count problem is shown at the bottom.
  problem?: SplitProblem | null;
  onChange: (rows: SplitRowDraft[]) => void;
}

// Optional expense split. The share is what remains after the friends' amounts.
export function SplitSection({ rows, totalMinor, error, problem, onChange }: SplitSectionProps) {
  const addAreaRef = useRef<HTMLDivElement>(null);
  const messageRef = useRef<HTMLParagraphElement>(null);
  const updateRow = (id: string, patch: Partial<SplitRowDraft>) =>
    onChange(rows.map((row) => (row.id === id ? { ...row, ...patch } : row)));
  // Focus moves to Add person after the rows have rendered, so the button is enabled again at 20 people.
  const removeRow = (id: string) => {
    flushSync(() => onChange(rows.filter((row) => row.id !== id)));
    addAreaRef.current?.querySelector("button")?.focus();
  };
  const anyRepaid = rows.some((row) => (row.settledMinor ?? 0) > 0);
  const rowProblem = problem?.rowId === undefined ? null : problem;
  const sectionProblem = problem?.rowId === undefined ? problem : null;

  useEffect(() => {
    if (problem === null || problem === undefined) {
      return;
    }
    if (problem.rowId === undefined) {
      const message = messageRef.current;
      if (message !== null && typeof message.scrollIntoView === "function") {
        message.scrollIntoView({ block: "nearest" });
      }
      return;
    }
    const field = document.getElementById(fieldIdFor(problem.rowId, problem.field ?? "owed"));
    field?.focus();
  }, [problem]);

  const problemFor = (rowId: string, field: SplitField): string | undefined =>
    rowProblem?.rowId === rowId && rowProblem.field === field ? rowProblem.message : undefined;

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
          nameError={problemFor(row.id, "name")}
          owedError={problemFor(row.id, "owed")}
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
          Add person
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
      {sectionProblem !== null && sectionProblem !== undefined ? (
        <p className="field-error" role="alert" ref={messageRef}>
          {sectionProblem.message}
        </p>
      ) : null}
    </fieldset>
  );
}

interface SplitPersonRowProps {
  row: SplitRowDraft;
  number: number;
  nameError?: string;
  owedError?: string;
  onUpdate: (patch: Partial<SplitRowDraft>) => void;
  onRemove: () => void;
}

// A person who has paid anything back cannot be removed; the server refuses it.
function SplitPersonRow({ row, number, nameError, owedError, onUpdate, onRemove }: SplitPersonRowProps) {
  const repaidMinor = row.settledMinor ?? 0;
  const repaid = repaidMinor > 0;
  return (
    <div className="tx-split-row">
      <Field
        id={fieldIdFor(row.id, "name")}
        label={`Person ${number} name`}
        maxLength={NAME_MAX_LENGTH}
        value={row.name}
        hint={keepsUpiId(row) ? `UPI ID: ${row.vpa}` : undefined}
        error={nameError}
        onChange={(event) => onUpdate({ name: event.target.value })}
      />
      <Field
        id={fieldIdFor(row.id, "owed")}
        label={`Person ${number} owes (₹)`}
        inputMode="decimal"
        value={row.owed}
        hint={repaid ? `Paid back ${formatMinor(repaidMinor)}` : undefined}
        error={owedError}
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
