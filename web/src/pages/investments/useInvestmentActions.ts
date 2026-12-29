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
}

const NO_DIALOG: Dialogs = { edit: null, flows: null, match: null };

// The open dialog, the delete flow and what is announced after each change.
export function useInvestmentActions(portfolio: Loader<Portfolio>, focusTitle: () => void) {
  const [dialogs, setDialogs] = useState<Dialogs>(NO_DIALOG);
  const [status, setStatus] = useState("");
  const [notice, setNotice] = useState("");
  const close = () => setDialogs(NO_DIALOG);

  function open(next: Partial<Dialogs>) {
    setStatus("");
    setNotice("");
    setDialogs({ ...NO_DIALOG, ...next });
  }
  function finish(message: string) {
    close();
    setStatus(message);
    portfolio.reload();
  }
  const deletion = useHoldingDelete((holding) => {
    setStatus(`${holding.instrument_name} deleted.`);
    focusTitle();
    portfolio.reload();
  }, portfolio.reload);

  // The new version is applied at once, so a delete right after an entry is not refused while the reload runs.
  function flowsChanged(holdingId: string, version: number) {
    portfolio.update((data) => ({
      ...data,
      holdings: data.holdings.map((item) => (item.id === holdingId ? { ...item, version } : item)),
    }));
    portfolio.reload();
  }
  function stale() {
    close();
    setNotice(STALE_MESSAGE);
    portfolio.reload();
  }

  return { dialogs, status, notice, open, close, finish, stale, flowsChanged, deletion };
}

export type InvestmentActions = ReturnType<typeof useInvestmentActions>;
