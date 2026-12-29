import type { Holding } from "../../api/wealth";
import { Menu } from "../../components/Menu";
import { Money } from "../../components/Money";
import { ConfirmDelete } from "../plan/ConfirmDelete";
import { Figure, Gain, HeldGain, YearlyReturn } from "./Figures";
import { CLASS_LABELS, isUnitless } from "./labels";
import { formatPrice, formatUnits } from "./micro";

const NO_RESULT_TEXT = "Add your purchases and sales to see the result.";

export interface HoldingActions {
  onEdit: (holding: Holding) => void;
  onFlows: (holding: Holding) => void;
  onAskDelete: (holding: Holding) => void;
  onCancelDelete: () => void;
  onDelete: (holding: Holding) => void;
}

interface HoldingRowProps {
  holding: Holding;
  accountClosed: boolean;
  busy: boolean;
  confirming: boolean;
  actions: HoldingActions;
}

// A holding held now: what it is, what it is worth and how it has done.
function HeldFigures({ holding }: { holding: Holding }) {
  return (
    <>
      {isUnitless(holding.asset_class) ? null : (
        <>
          <Figure label="Units">
            <span className="num">{formatUnits(holding.units_micro)}</span>
          </Figure>
          <Figure label="Price per unit">
            <span className="num">{holding.nav_micro === null ? "Not added" : formatPrice(holding.nav_micro)}</span>
          </Figure>
        </>
      )}
      <Figure label="Value">
        <Money minor={holding.value_minor} />
      </Figure>
      <Figure label="Gain">
        <HeldGain minor={holding.gain_minor} bps={holding.gain_bps} />
      </Figure>
    </>
  );
}

// A sold or matured holding: only what was made or lost.
function ClosedResult({ holding }: { holding: Holding }) {
  if (holding.gain_minor === null) {
    return (
      <Figure label="Result">
        <span className="inv-words">{NO_RESULT_TEXT}</span>
      </Figure>
    );
  }
  return (
    <Figure label={holding.gain_minor < 0 ? "Loss made" : "Profit made"}>
      <Gain minor={holding.gain_minor} bps={holding.gain_bps} />
    </Figure>
  );
}

export function HoldingRow({ holding, accountClosed, busy, confirming, actions }: HoldingRowProps) {
  const name = holding.instrument_name;
  return (
    <li className="inv-holding">
      <div className="inv-holding-head">
        <div className="inv-holding-title">
          <h3 className="row-title">{name}</h3>
          <p className="caption">{CLASS_LABELS[holding.asset_class]}</p>
        </div>
        <Menu
          label={`More actions for ${name}`}
          items={[
            { label: "Edit", onSelect: () => actions.onEdit(holding), disabled: busy || accountClosed },
            { label: "Purchases and payouts", onSelect: () => actions.onFlows(holding), disabled: busy },
            { label: "Delete", onSelect: () => actions.onAskDelete(holding), destructive: true, disabled: busy },
          ]}
        />
      </div>
      <dl className="inv-figures">
        {holding.is_closed ? <ClosedResult holding={holding} /> : <HeldFigures holding={holding} />}
        <Figure label="Yearly return">
          <YearlyReturn bps={holding.xirr_bps} reason={holding.xirr_reason} unitless={isUnitless(holding.asset_class)} />
        </Figure>
      </dl>
      {confirming ? (
        <ConfirmDelete
          question={`Delete ${name}? Its value, cost and all its purchases and payouts are removed. This cannot be undone.`}
          busy={busy}
          onConfirm={() => actions.onDelete(holding)}
          onCancel={actions.onCancelDelete}
        />
      ) : null}
    </li>
  );
}
