import { useRef, useState } from "react";
import { matchBalance, type AccountTotal } from "../../api/wealth";
import { Button } from "../../components/Button";
import { Dialog } from "../../components/Dialog";
import { useReportBusy } from "../../hooks/useReportBusy";
import { formatMinor } from "../../lib/money";
import { hasErrorCode } from "../transactions/transactionErrors";
import { messageFor } from "../accounts/format";

interface MatchDialogProps {
  account: AccountTotal | null;
  onClose: () => void;
  onMatched: (message: string) => void;
  // The holdings no longer add up to what was confirmed: the page reloads and says so.
  onStale: () => void;
}

export function MatchDialog({ account, ...rest }: MatchDialogProps) {
  const [busy, setBusy] = useState(false);
  return (
    <Dialog open={account !== null} title="Use the holdings value" onClose={rest.onClose} busy={busy}>
      {account !== null ? <MatchBody account={account} {...rest} onBusyChange={setBusy} /> : null}
    </Dialog>
  );
}

type BodyProps = Omit<MatchDialogProps, "account"> & { account: AccountTotal; onBusyChange: (busy: boolean) => void };

// Mounted only while open. It confirms the figures it opened with; the server refuses them if they moved.
function MatchBody({ account, onClose, onMatched, onStale, onBusyChange }: BodyProps) {
  const [snapshot] = useState(account);
  const key = useRef(crypto.randomUUID());
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState<string | null>(null);
  useReportBusy(saving, onBusyChange);
  const target = formatMinor(snapshot.holdings_value_minor);
  const difference = snapshot.holdings_value_minor - snapshot.ledger_balance_minor;

  async function confirm() {
    setSaving(true);
    setError(null);
    try {
      await matchBalance(snapshot.account_id, snapshot.holdings_value_minor, key.current);
    } catch (failure) {
      if (hasErrorCode(failure, "HOLDINGS_CHANGED")) {
        onStale();
        return;
      }
      setError(messageFor(failure));
      setSaving(false);
      return;
    }
    onMatched(`Net worth now uses ${target} for ${snapshot.name}.`);
  }

  return (
    <>
      <p>
        {`FinSight records a value update of ${formatMinor(difference, { sign: true })} dated today, so your net worth uses ${target} for ${snapshot.name}. It does not count as income or spending.`}
      </p>
      {error ? (
        <p className="field-error" role="alert">
          {error}
        </p>
      ) : null}
      <div className="dialog-actions">
        <Button variant="plain" onClick={onClose} disabled={saving}>
          Cancel
        </Button>
        <Button variant="primary" onClick={() => void confirm()} disabled={saving}>
          {saving ? "Saving…" : `Use ${target}`}
        </Button>
      </div>
    </>
  );
}
