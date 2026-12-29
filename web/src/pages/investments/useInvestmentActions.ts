import { useState } from "react";
import type { AccountTotal, Holding, Portfolio } from "../../api/wealth";
import type { Loader } from "../../hooks/useLoader";
import type { HoldingDialogState } from "./HoldingDialog";
import { useHoldingDelete } from "./useHoldingDelete";

const STALE_MESSAGE = "The holdings changed. The figures are refreshed. Check them again.";

interface Dialogs {
  edit: HoldingDialogState | null;
  flows: Holding | null;
  match: AccountTotal | null;
  cas: boolean;
}

const NO_DIALOG: Dialogs = { edit: null, flows: null, match: null, cas: false };

// The open dialog, the delete flow and what is announced after each change. focusTitle is for changes that remove
// the control which opened the dialog.
export function useInvestmentActions(portfolio: Loader<Portfolio>, focusTitle: () => void) {
  const [dialogs, setDialogs] = useState<Dialogs>(NO_DIALOG);
  const [status, setStatus] = useState("");
  const [notice, setNotice] = useState("");
  const close = () => setDialogs(NO_DIALOG);
  // With nothing held yet, the button that opened the dialog is in the empty state and goes away.
  const wasEmpty = portfolio.state.status === "ready" && portfolio.state.data.holdings.length === 0;

  function open(next: Partial<Dialogs>) {
    setStatus("");
    setNotice("");
    setDialogs({ ...NO_DIALOG, ...next });
  }
  function finish(toTitle: boolean) {
    close();
    if (toTitle) focusTitle();
    portfolio.reload();
  }
  function saved(message: string) {
    setStatus(message);
    finish(wasEmpty);
  }
  function matched(message: string) {
    setStatus(message);
    finish(true);
  }
  // What an import added is shown on the page, not only announced.
  function imported(message: string) {
    setNotice(message);
    finish(wasEmpty);
  }
  function stale() {
    setNotice(STALE_MESSAGE);
    finish(true);
  }
  const deletion = useHoldingDelete(
    (holding) => {
      setStatus(`${holding.instrument_name} deleted.`);
      focusTitle();
      portfolio.reload();
    },
    portfolio.reload,
    focusTitle,
  );

  // The new version is applied at once, so a delete right after an entry is not refused while the reload runs.
  function flowsChanged(holdingId: string, version: number) {
    portfolio.update((data) => ({
      ...data,
      holdings: data.holdings.map((item) => (item.id === holdingId ? { ...item, version } : item)),
    }));
    portfolio.reload();
  }

  return { dialogs, status, notice, open, close, saved, matched, imported, stale, flowsChanged, deletion };
}

export type InvestmentActions = ReturnType<typeof useInvestmentActions>;
