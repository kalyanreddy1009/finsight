import { useState } from "react";
import type { Account } from "../../api/types";
import { Dialog } from "../../components/Dialog";
import { CasFileStep } from "./CasFileStep";
import { CasReviewStep } from "./CasReviewStep";
import { useCasImport } from "./useCasImport";

interface CasImportDialogProps {
  open: boolean;
  // Open mutual fund and demat accounts.
  accounts: readonly Account[];
  onClose: () => void;
  onImported: (message: string) => void;
  onRefresh: () => void;
}

export function CasImportDialog({ open, ...rest }: CasImportDialogProps) {
  const [busy, setBusy] = useState(false);
  return (
    <Dialog open={open} title="Import a statement" onClose={rest.onClose} busy={busy}>
      {open ? <CasImportBody {...rest} onBusyChange={setBusy} /> : null}
    </Dialog>
  );
}

type BodyProps = Omit<CasImportDialogProps, "open"> & { onBusyChange: (busy: boolean) => void };

// Mounted only while the dialog is open, so closing it drops the file and the password.
function CasImportBody({ accounts, onClose, ...options }: BodyProps) {
  const only = accounts.length === 1 ? (accounts[0]?.id ?? "") : "";
  const flow = useCasImport({ initialAccountId: only, ...options });
  return (
    <>
      {/* Kept while reviewing, so Back still shows the chosen file. */}
      <div hidden={flow.preview !== null}>
        <CasFileStep accounts={accounts} flow={flow} onCancel={onClose} />
      </div>
      {flow.preview === null ? null : <CasReviewStep preview={flow.preview} flow={flow} />}
    </>
  );
}
