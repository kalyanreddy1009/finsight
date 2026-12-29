import { useCallback, useRef, useState } from "react";
import { deleteCashflow, listCashflows, type Cashflow, type Holding } from "../../api/wealth";
import { Dialog } from "../../components/Dialog";
import { LoadError } from "../../components/LoadError";
import { useLoader, type LoadState } from "../../hooks/useLoader";
import { useReportBusy } from "../../hooks/useReportBusy";
import { hasErrorCode } from "../transactions/transactionErrors";
import { FlowForm } from "./FlowForm";
import { FlowRow } from "./FlowRow";
import { isUnitless } from "./labels";
import { mayHaveChanged, writeFailureMessage } from "./writeFailure";

const CHANGED_MESSAGE = "This holding was changed somewhere else. The list is refreshed. Check it and try again.";

interface FlowsDialogProps {
  holding: Holding | null;
  // True when the holding's account is closed: entries can be removed but not added.
  accountClosed: boolean;
  onClose: () => void;
  // Called after an entry is added or deleted, with the holding's new version.
  onChanged: (holdingId: string, version: number) => void;
  // Reloads the page's figures after a write that may have changed them.
  onRefresh: () => void;
}

export function FlowsDialog({ holding, ...rest }: FlowsDialogProps) {
  const [busy, setBusy] = useState(false);
  return (
    <Dialog open={holding !== null} title="Purchases and payouts" onClose={rest.onClose} busy={busy}>
      {holding !== null ? <FlowsBody key={holding.id} holding={holding} {...rest} onBusyChange={setBusy} /> : null}
    </Dialog>
  );
}

type BodyProps = Omit<FlowsDialogProps, "holding"> & { holding: Holding; onBusyChange: (busy: boolean) => void };

// The entries and the holding version that goes with them.
function useFlows({ holding, onChanged, onRefresh }: BodyProps) {
  const load = useCallback(() => listCashflows(holding.id), [holding.id]);
  const loader = useLoader(load);
  const [busyId, setBusyId] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [status, setStatus] = useState("");

  function refresh() {
    loader.reload();
    onRefresh();
  }

  function apply(change: (flows: Cashflow[]) => Cashflow[], version: number, message: string) {
    loader.update((current) => ({ flows: change(current.flows), holdingVersion: version }));
    setStatus(message);
    onChanged(holding.id, version);
  }

  function added(flow: Cashflow, version: number) {
    setError(null);
    apply((flows) => [...flows, flow].sort((a, b) => a.flow_date.localeCompare(b.flow_date)), version, "Entry added.");
  }

  async function remove(flow: Cashflow): Promise<boolean> {
    if (loader.state.status !== "ready") {
      return false;
    }
    setBusyId(flow.id);
    setError(null);
    setStatus("");
    try {
      const version = await deleteCashflow(holding.id, flow.id, loader.state.data.holdingVersion);
      apply((flows) => flows.filter((item) => item.id !== flow.id), version, "Entry deleted.");
      return true;
    } catch (failure) {
      const changed = hasErrorCode(failure, "VERSION_CONFLICT");
      setError(changed ? CHANGED_MESSAGE : writeFailureMessage(failure));
      if (mayHaveChanged(failure)) {
        refresh();
      }
      return false;
    } finally {
      setBusyId(null);
    }
  }

  return { loader, busyId, error, status, added, remove, refresh };
}

interface FlowListProps {
  state: LoadState<{ flows: Cashflow[] }>;
  busyId: string | null;
  onRetry: () => void;
  onDelete: (flow: Cashflow) => Promise<void>;
}

function FlowList({ state, busyId, onRetry, onDelete }: FlowListProps) {
  const [confirmId, setConfirmId] = useState<string | null>(null);
  if (state.status === "loading") {
    return (
      <p className="empty-state" role="status">
        Loading entries…
      </p>
    );
  }
  if (state.status === "error") {
    return <LoadError message={state.message} onRetry={onRetry} />;
  }
  if (state.data.flows.length === 0) {
    return <p className="caption">No entries yet. Add what you bought to see the yearly return.</p>;
  }
  // The server lists the oldest first; the newest entry is the one a person looks for.
  const newestFirst = [...state.data.flows].reverse();
  return (
    <ul className="inv-flows">
      {newestFirst.map((flow) => (
        <FlowRow
          key={flow.id}
          flow={flow}
          busy={busyId === flow.id}
          confirming={confirmId === flow.id}
          onAsk={() => setConfirmId(flow.id)}
          onCancel={() => setConfirmId(null)}
          onConfirm={() => void onDelete(flow)}
        />
      ))}
    </ul>
  );
}

function FlowsBody(props: BodyProps) {
  const { holding } = props;
  const { loader, busyId, error, status, added, remove, refresh } = useFlows(props);
  const [adding, setAdding] = useState(false);
  const listRef = useRef<HTMLDivElement>(null);
  useReportBusy(adding || busyId !== null, props.onBusyChange);

  async function onDelete(flow: Cashflow) {
    if (await remove(flow)) {
      // The row is gone, so focus moves to the list rather than falling to the page.
      listRef.current?.focus();
    }
  }

  return (
    <>
      <p className="row-title">{holding.instrument_name}</p>
      <p className="visually-hidden" role="status">
        {status}
      </p>
      {props.accountClosed ? (
        <p className="caption">This account is closed, so entries cannot be added.</p>
      ) : (
        <FlowForm
          holdingId={holding.id}
          unitless={isUnitless(holding.asset_class)}
          onAdded={added}
          loaded={loader.state.status === "ready" ? loader.state.data : null}
          onRefresh={refresh}
          onBusyChange={setAdding}
        />
      )}
      <div ref={listRef} tabIndex={-1} role="group" aria-label="Entries">
        <FlowList state={loader.state} busyId={busyId} onRetry={loader.reload} onDelete={onDelete} />
        {error ? (
          <p className="field-error" role="alert">
            {error}
          </p>
        ) : null}
      </div>
    </>
  );
}
