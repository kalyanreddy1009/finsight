import type { Cashflow } from "../../api/wealth";
import { Button } from "../../components/Button";
import { Money } from "../../components/Money";
import { ConfirmDelete } from "../plan/ConfirmDelete";
import { formatIsoDate } from "../accounts/format";
import { KIND_LABELS } from "./labels";
import { formatUnits } from "./micro";

interface FlowRowProps {
  flow: Cashflow;
  busy: boolean;
  confirming: boolean;
  onAsk: () => void;
  onCancel: () => void;
  onConfirm: () => void;
}

export function FlowRow({ flow, busy, confirming, onAsk, onCancel, onConfirm }: FlowRowProps) {
  const what = `${KIND_LABELS[flow.kind]} on ${formatIsoDate(flow.flow_date)}`;
  return (
    <li className="inv-flow">
      <div className="inv-flow-line">
        <div className="inv-flow-main">
          <span className="row-title">{KIND_LABELS[flow.kind]}</span>
          <span className="caption num">
            {formatIsoDate(flow.flow_date)}
            {flow.units_micro > 0 ? ` · ${formatUnits(flow.units_micro)} units` : null}
          </span>
        </div>
        <Money minor={flow.amount_minor} />
        <Button variant="destructive" aria-label={`Delete ${what}`} onClick={onAsk} disabled={busy || confirming}>
          Delete
        </Button>
      </div>
      {confirming ? (
        <ConfirmDelete question={`Delete ${what}? This cannot be undone.`} busy={busy} onConfirm={onConfirm} onCancel={onCancel} />
      ) : null}
    </li>
  );
}
