import { useRef, useState } from "react";
import { deleteBudget } from "../../api/budgets";
import { Button } from "../../components/Button";
import { Dialog } from "../../components/Dialog";
import { errorText } from "./planFormat";

interface BudgetRemoveDialogProps {
  open: boolean;
  month: string;
  monthName: string;
  onClose: () => void;
  onRemoved: () => void;
}

export function BudgetRemoveDialog({ open, month, monthName, onClose, onRemoved }: BudgetRemoveDialogProps) {
  return (
    <Dialog open={open} title="Remove Budget" onClose={onClose}>
      {open ? <RemoveBudgetForm month={month} monthName={monthName} onCancel={onClose} onRemoved={onRemoved} /> : null}
    </Dialog>
  );
}

interface RemoveBudgetFormProps {
  month: string;
  monthName: string;
  onCancel: () => void;
  onRemoved: () => void;
}

function RemoveBudgetForm({ month, monthName, onCancel, onRemoved }: RemoveBudgetFormProps) {
  const [removing, setRemoving] = useState(false);
  // Synchronous re-entry guard: a second click before the state update must not send a second delete.
  const inFlight = useRef(false);
  const [serverError, setServerError] = useState<string | null>(null);

  // Busy until the dialog closes or the removal fails: a success keeps the guard set, so a repeat click
  // cannot send a second delete.
  async function handleRemove() {
    if (inFlight.current || removing) {
      return;
    }
    inFlight.current = true;
    setRemoving(true);
    setServerError(null);
    try {
      await deleteBudget(month);
      onRemoved();
    } catch (error) {
      inFlight.current = false;
      setServerError(errorText(error, "Could not remove the budget. Try again."));
      setRemoving(false);
    }
  }

  return (
    <div className="form-stack">
      <p>Remove the budget for {monthName}? Spending is still tracked. Your category limits are deleted.</p>
      {serverError ? (
        <p className="field-error" role="alert">
          {serverError}
        </p>
      ) : null}
      <div className="dialog-actions">
        <Button variant="plain" onClick={onCancel} disabled={removing}>
          Keep Budget
        </Button>
        <Button
          variant="secondary"
          className="plan-danger"
          onClick={() => void handleRemove()}
          aria-disabled={removing || undefined}
        >
          {removing ? "Removing…" : "Yes, Remove Budget"}
        </Button>
      </div>
    </div>
  );
}
