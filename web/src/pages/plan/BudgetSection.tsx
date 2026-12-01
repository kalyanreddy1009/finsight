import { useState } from "react";
import type { Category } from "../../api/types";
import { Button } from "../../components/Button";
import { ChevronIcon, ChevronLeftIcon } from "../../components/icons";
import { monthKeyOf, monthLabel, shiftMonth } from "./planFormat";
import { BudgetBody } from "./BudgetBody";

interface BudgetSectionProps {
  // null while the categories are still loading.
  categories: readonly Category[] | null;
}

// Month navigation lives here; BudgetBody is keyed by month so each month loads on its own.
export function BudgetSection({ categories }: BudgetSectionProps) {
  const [month, setMonth] = useState(() => monthKeyOf(new Date()));
  return (
    <section className="plan-block" aria-labelledby="budget-heading">
      <div className="plan-block-head">
        <h2 id="budget-heading" className="section-title">
          Budget
        </h2>
        <div className="plan-month-nav">
          <Button
            variant="plain"
            className="plan-icon-btn"
            aria-label="Previous month"
            onClick={() => setMonth(shiftMonth(month, -1))}
          >
            <ChevronLeftIcon className="plan-icon" />
          </Button>
          <span className="plan-month-name">{monthLabel(month)}</span>
          <Button variant="plain" className="plan-icon-btn" aria-label="Next month" onClick={() => setMonth(shiftMonth(month, 1))}>
            <ChevronIcon className="plan-icon" />
          </Button>
        </div>
      </div>
      <div className="panel">
        <BudgetBody key={month} month={month} categories={categories} />
      </div>
    </section>
  );
}
