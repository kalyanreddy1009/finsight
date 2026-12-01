import type { Goal } from "../../api/goals";
import { Menu } from "../../components/Menu";
import { formatMinor } from "../../lib/money";
import { ConfirmDelete } from "./ConfirmDelete";
import { ProgressBar } from "./ProgressBar";
import { formatMonthYear, usedPercent } from "./planFormat";

interface GoalRowProps {
  goal: Goal;
  busy: boolean;
  confirming: boolean;
  onEdit: () => void;
  onAskDelete: () => void;
  onCancelDelete: () => void;
  onDelete: () => void;
}

function CheckIcon() {
  return (
    <svg className="plan-done-icon" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2.4" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true" focusable="false">
      <path d="M5 12.5l4.5 4.5L19 7.5" />
    </svg>
  );
}

export function GoalRow({ goal, busy, confirming, onEdit, onAskDelete, onCancelDelete, onDelete }: GoalRowProps) {
  const meta = goal.target_date
    ? `Priority ${goal.priority} · by ${formatMonthYear(goal.target_date)}`
    : `Priority ${goal.priority}`;
  return (
    <li className="plan-line">
      <div className="plan-line-head">
        <div className="plan-line-main">
          <span className="row-title">{goal.name}</span>
          <p className="caption plan-goal-meta">
            <span>{meta}</span>
            {goal.status === "PAUSED" ? <span className="plan-tag">Paused</span> : null}
            {goal.status === "COMPLETED" ? (
              <span className="plan-done">
                <CheckIcon />
                Done
              </span>
            ) : null}
          </p>
        </div>
        <span className="caption plan-line-figures num">
          {formatMinor(goal.current_locked_amount_minor)} of {formatMinor(goal.target_amount_minor)}
        </span>
        <Menu
          label={`More actions for ${goal.name}`}
          items={[
            { label: "Edit", onSelect: onEdit, disabled: busy },
            { label: "Delete", onSelect: onAskDelete, destructive: true, disabled: busy },
          ]}
        />
      </div>
      <ProgressBar label={`${goal.name} set aside`} percent={usedPercent(goal.current_locked_amount_minor, goal.target_amount_minor)} />
      {confirming ? (
        <ConfirmDelete question={`Delete ${goal.name}?`} busy={busy} onConfirm={onDelete} onCancel={onCancelDelete} />
      ) : null}
    </li>
  );
}
