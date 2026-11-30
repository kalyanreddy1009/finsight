import type { RecurringRule } from "../../api/recurring";
import { Button } from "../../components/Button";
import { ConfirmDelete } from "./ConfirmDelete";
import { formatMinor } from "../../lib/money";
import { frequencyLabel, formatPlanDate } from "./planFormat";
import { groupBills } from "./billForm";

export interface BillListActions {
  onEdit: (rule: RecurringRule) => void;
  onMarkPaid: (rule: RecurringRule) => void;
  onToggleActive: (rule: RecurringRule) => void;
  onAskDelete: (rule: RecurringRule) => void;
  onCancelDelete: () => void;
  onDelete: (rule: RecurringRule) => void;
}

interface BillListProps {
  rules: readonly RecurringRule[];
  busyId: string | null;
  confirmId: string | null;
  actions: BillListActions;
}

export function BillList({ rules, busyId, confirmId, actions }: BillListProps) {
  const { active, paused } = groupBills(rules);
  const rowProps = { busyId, confirmId, actions };
  return (
    <>
      <ul className="row-list">
        {active.map((rule) => (
          <BillRow key={rule.id} rule={rule} {...rowProps} />
        ))}
      </ul>
      {paused.length > 0 ? (
        <section className="plan-group" aria-labelledby="bills-paused-heading">
          <h3 id="bills-paused-heading" className="plan-group-title">
            Paused
          </h3>
          <ul className="row-list">
            {paused.map((rule) => (
              <BillRow key={rule.id} rule={rule} {...rowProps} />
            ))}
          </ul>
        </section>
      ) : null}
    </>
  );
}

const BPS_PER_PERCENT = 100;
const ONE_DECIMAL_BELOW_PERCENT = 10;

// 1200 bps reads "12%"; 550 bps reads "5.5%"; 501 bps reads "5.1%". Below 10%, one decimal rounded up
// to the tenth, so the label never reads lower than the real rise. No trailing ".0" (500 bps reads "5%").
function riseLabel(bps: number): string {
  const percent = bps / BPS_PER_PERCENT;
  if (percent < ONE_DECIMAL_BELOW_PERCENT) {
    return `${Math.ceil(bps / 10) / 10}%`;
  }
  return `${Math.round(percent)}%`;
}

// Absent or null fields (older backend) mean the earlier charge is unknown.
function lastChargeText(rule: RecurringRule): string | null {
  const charge = rule.latest_charge_minor ?? null;
  if (charge === null || !rule.latest_charge_date) {
    return null;
  }
  return `Last charged ${formatMinor(charge)} on ${formatPlanDate(rule.latest_charge_date)}`;
}

interface PriceCreep {
  badge: string;
  lastCharged: string | null;
}

// Null unless the backend flags a price creep. Absent fields mean no badge.
function priceCreepFor(rule: RecurringRule): PriceCreep | null {
  if (rule.is_price_creep !== true) {
    return null;
  }
  const bps = rule.price_change_bps ?? null;
  return {
    badge: bps === null ? "Price up" : `Up ${riseLabel(bps)}`,
    lastCharged: lastChargeText(rule),
  };
}

interface BillRowProps {
  rule: RecurringRule;
  busyId: string | null;
  confirmId: string | null;
  actions: BillListActions;
}

function BillRow({ rule, busyId, confirmId, actions }: BillRowProps) {
  const busy = busyId === rule.id;
  const creep = priceCreepFor(rule);
  const dueText = `${frequencyLabel(rule.frequency)} · Due ${formatPlanDate(rule.next_expected_date)}`;
  const meta = [dueText, creep?.lastCharged].filter(Boolean).join(" · ");
  return (
    <li className="row plan-budget-row">
      <div className="row-main">
        <div className="plan-budget-line">
          <span className="row-title">{rule.merchant_name}</span>
          <span className="num plan-budget-figures">{formatMinor(rule.expected_amount_minor)}</span>
          {creep ? <span className="plan-price-badge">{creep.badge}</span> : null}
        </div>
        <div className="plan-budget-line">
          <span className="secondary-text">{meta}</span>
          {rule.is_mandatory ? null : <span className="plan-tag">Optional</span>}
        </div>
        {confirmId === rule.id ? (
          <ConfirmDelete
            question={`Delete ${rule.merchant_name}?`}
            busy={busy}
            onConfirm={() => actions.onDelete(rule)}
            onCancel={actions.onCancelDelete}
          />
        ) : (
          <div className="plan-row-actions">
            <Button variant="secondary" onClick={() => actions.onMarkPaid(rule)} disabled={busy}>
              Mark Paid
            </Button>
            <Button variant="plain" onClick={() => actions.onEdit(rule)} disabled={busy}>
              Edit
            </Button>
            <Button variant="plain" onClick={() => actions.onToggleActive(rule)} disabled={busy}>
              {rule.is_active ? "Pause" : "Resume"}
            </Button>
            <Button variant="plain" onClick={() => actions.onAskDelete(rule)} disabled={busy}>
              Delete
            </Button>
          </div>
        )}
      </div>
    </li>
  );
}
