import type { Budget, BudgetCategory } from "../../api/budgets";
import { Menu } from "../../components/Menu";
import { Money } from "../../components/Money";
import { formatMinor, formatWholeRupees } from "../../lib/money";
import { ProgressBar } from "./ProgressBar";
import { limitStatusFor, statusWordsFor, usedPercent } from "./planFormat";

interface BudgetSummaryProps {
  budget: Budget;
  monthName: string;
  canEdit: boolean;
  onEdit: () => void;
  onRemove: () => void;
}

// From this share used, the total bar warns before it goes over.
const WARN_AT_PERCENT = 90;

export function BudgetSummary({ budget, monthName, canEdit, onEdit, onRemove }: BudgetSummaryProps) {
  const overBy = budget.spent_minor - budget.total_limit_minor;
  const over = overBy > 0;
  const percent = usedPercent(budget.spent_minor, budget.total_limit_minor);
  const status = limitStatusFor(budget.spent_minor, budget.total_limit_minor, WARN_AT_PERCENT);
  return (
    <div className="plan-budget">
      <div className="plan-budget-head">
        <div className="plan-budget-text">
          <p className={over ? "metric plan-budget-figure is-over" : "metric plan-budget-figure"}>
            <Money minor={over ? overBy : budget.total_limit_minor - budget.spent_minor} whole />
            <span className="plan-budget-word">{over ? " over" : " left"}</span>
          </p>
          <p className="caption">
            of {formatWholeRupees(budget.total_limit_minor)} · {formatWholeRupees(budget.spent_minor)} spent
          </p>
        </div>
        <Menu
          label={`More actions for the ${monthName} budget`}
          items={[
            { label: "Edit budget", onSelect: onEdit, disabled: !canEdit },
            { label: "Remove budget", onSelect: onRemove, destructive: true },
          ]}
        />
      </div>
      <ProgressBar label="Budget used" percent={percent} over={over} warn={status === "near"} size="lg" />
      {budget.categories.length > 0 ? (
        <ul className="plan-rows plan-budget-rows">
          {budget.categories.map((category) => (
            <BudgetCategoryRow key={category.category_id} category={category} />
          ))}
        </ul>
      ) : null}
    </div>
  );
}

function BudgetCategoryRow({ category }: { category: BudgetCategory }) {
  const status = limitStatusFor(category.spent_minor, category.limit_minor, category.alert_threshold_pct);
  const words = statusWordsFor(status);
  return (
    <li className="plan-line">
      <div className="plan-line-head">
        <span className="row-title">{category.category_name}</span>
        <span className="caption plan-line-figures">
          {words !== null ? <span className={status === "over" ? "plan-status is-over" : "plan-status"}>{words}</span> : null}
          <span className="num">
            {formatMinor(category.spent_minor)} of {formatMinor(category.limit_minor)}
          </span>
        </span>
      </div>
      <ProgressBar
        label={`${category.category_name} used`}
        percent={usedPercent(category.spent_minor, category.limit_minor)}
        over={status === "over"}
        warn={status === "near"}
        size="sm"
      />
    </li>
  );
}
