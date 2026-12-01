import { useEffect, useRef } from "react";
import { Button } from "../../components/Button";

interface ConfirmDeleteProps {
  question: string;
  busy: boolean;
  onConfirm: () => void;
  onCancel: () => void;
}

// Asks for a second, explicit click in place, so nothing is removed by a single tap. Focus moves to Cancel (the safe
// choice) when it appears, and goes back to where it was if the person cancels.
export function ConfirmDelete({ question, busy, onConfirm, onCancel }: ConfirmDeleteProps) {
  const groupRef = useRef<HTMLDivElement>(null);
  const returnTo = useRef<Element | null>(null);
  useEffect(() => {
    returnTo.current = document.activeElement;
    groupRef.current?.querySelector<HTMLElement>("[data-cancel]")?.focus();
  }, []);
  function handleCancel() {
    if (returnTo.current instanceof HTMLElement && returnTo.current.isConnected) {
      returnTo.current.focus();
    }
    onCancel();
  }
  return (
    <div className="plan-confirm" role="group" aria-label={question} ref={groupRef}>
      <span className="caption">{question}</span>
      <div className="plan-confirm-actions">
        <Button variant="secondary" className="plan-danger plan-btn-sm" onClick={onConfirm} disabled={busy}>
          {busy ? "Deleting…" : "Confirm Delete"}
        </Button>
        <Button variant="plain" className="plan-btn-sm" data-cancel="" onClick={handleCancel} disabled={busy}>
          Cancel
        </Button>
      </div>
    </div>
  );
}
