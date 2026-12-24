import type { RecurringRule } from "../../api/recurring";
import { Button } from "../../components/Button";
import { Menu } from "../../components/Menu";
import { Money } from "../../components/Money";
import { formatMinor } from "../../lib/money";
import { groupBills } from "./billForm";
import { ConfirmDelete } from "./ConfirmDelete";
import { daysUntil, formatPlanDate, formatShortDate, frequencyLabel } from "./planFormat";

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

// A bill due within this many days (or already late) shows its date chip in the warning colour.
const DUE_SOON_DAYS = 3;

export function BillList({ rules, busyId, confirmId, actions }: BillListProps) {
  const { active, paused } = groupBills(rules);
  const rowProps = { busyId, confirmId, actions };
  return (
    <>
      <ul className="plan-rows">
        {active.map((rule) => (
          <BillRow key={rule.id} rule={rule} {...rowProps} />
        ))}
      </ul>
      {paused.length > 0 ? (
        <section className="plan-group" aria-labelledby="bills-paused-heading">
          <h3 id="bills-paused-heading" className="plan-group-title">
            Paused
          </h3>
          <ul className="plan-rows">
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
  return `Last charged ${formatMinor(charge)} on ${formatShortDate(rule.latest_charge_date)}`;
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

function dueLabel(rule: RecurringRule, overdue: boolean, soon: boolean): string {
  const base = `Due ${formatPlanDate(rule.next_expected_date)}`;
  if (overdue) {
    return `${base}, overdue`;
  }
  return soon ? `${base}, due soon` : base;
}

function UpArrowIcon() {
  return (
    <svg className="plan-creep-icon" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2.2" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true" focusable="false">
      <path d="M12 19V5M6 11l6-6 6 6" />
    </svg>
  );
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
  const days = daysUntil(rule.next_expected_date, new Date());
  const overdue = rule.is_active && days < 0;
  const soon = rule.is_active && days <= DUE_SOON_DAYS;
  const confirming = confirmId === rule.id;
  const meta = [frequencyLabel(rule.frequency), creep?.lastCharged].filter(Boolean).join(" · ");
  return (
    <li className="plan-bill">
      <time className={soon ? "plan-date-chip is-soon" : "plan-date-chip"} dateTime={rule.next_expected_date}>
        <span aria-hidden="true">{formatShortDate(rule.next_expected_date)}</span>
        <span className="visually-hidden">{dueLabel(rule, overdue, soon)}</span>
      </time>
      <div className="plan-bill-main">
        <span className="row-title">{rule.merchant_name}</span>
        <p className="caption plan-bill-meta">
          {overdue ? <span className="plan-overdue" aria-hidden="true">Overdue</span> : null}
          <span>{meta}</span>
          {creep ? (
            <span className="plan-creep">
              <UpArrowIcon />
              {creep.badge}
            </span>
          ) : null}
          {rule.is_mandatory ? null : <span className="plan-tag">Optional</span>}
        </p>
      </div>
      <Money minor={rule.expected_amount_minor} className="plan-bill-amount" />
      <Button variant="secondary" className="plan-btn-sm plan-bill-pay" onClick={() => actions.onMarkPaid(rule)} disabled={busy || confirming}>
        Mark paid
      </Button>
      <span className="plan-bill-menu">
        <Menu
          label={`More actions for ${rule.merchant_name}`}
          disabled={busy || confirming}
          items={[
            { label: "Edit", onSelect: () => actions.onEdit(rule), disabled: busy },
            { label: rule.is_active ? "Pause" : "Resume", onSelect: () => actions.onToggleActive(rule), disabled: busy },
            { label: "Delete", onSelect: () => actions.onAskDelete(rule), destructive: true, disabled: busy },
          ]}
        />
      </span>
      {confirming ? (
        <div className="plan-bill-confirm">
          <ConfirmDelete
            question={`Delete ${rule.merchant_name}?`}
            busy={busy}
            onConfirm={() => actions.onDelete(rule)}
            onCancel={actions.onCancelDelete}
          />
        </div>
      ) : null}
    </li>
  );
}
