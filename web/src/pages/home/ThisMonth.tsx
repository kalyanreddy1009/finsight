import type { ReactNode } from "react";
import { Money } from "../../components/Money";
import { formatWholeRupees } from "../../lib/money";

const PERCENT_SCALE = 100;
const NOTHING_YET = "Nothing yet";
// Whole rupees are shown, so a smaller gap would read "Overspent ₹0".
const MINOR_PER_RUPEE = 100;

interface ThisMonthProps {
  netWorthMinor: number;
  monthExpenseMinor: number;
  monthIncomeMinor: number;
}

function MetricRow({ label, minor, children }: { label: string; minor: number; children: ReactNode }) {
  return (
    <div className="month-row">
      <dt className="caption">{label}</dt>
      <dd className="month-value metric">
        <Money minor={minor} whole />
      </dd>
      <dd className="month-context">{children}</dd>
    </div>
  );
}

function spentContext(spent: number, income: number) {
  if (spent <= 0) return <span className="caption is-quiet">{NOTHING_YET}</span>;
  if (income <= 0) return <span className="caption is-quiet">No income to compare with</span>;
  return <span className="caption">{Math.round((spent * PERCENT_SCALE) / income)}% of income</span>;
}

function incomeContext(spent: number, income: number) {
  if (income <= 0) return <span className="caption is-quiet">{NOTHING_YET}</span>;
  const saved = income - spent;
  if (saved > 0) {
    return <span className="caption month-saved">Saved {formatWholeRupees(saved)}</span>;
  }
  if (saved <= -MINOR_PER_RUPEE) {
    return <span className="caption month-overspent">Overspent {formatWholeRupees(-saved)}</span>;
  }
  return <span className="caption is-quiet">Nothing saved yet</span>;
}

// Three stacked figures in one panel: no bars, one context line each (docs/ui-v3-spec.md §4).
export function ThisMonth({ netWorthMinor, monthExpenseMinor, monthIncomeMinor }: ThisMonthProps) {
  return (
    <section className="panel this-month" aria-labelledby="this-month-heading">
      <h2 id="this-month-heading" className="section-title">
        This month
      </h2>
      <dl className="month-rows">
        <MetricRow label="Spent this month" minor={monthExpenseMinor}>
          {spentContext(monthExpenseMinor, monthIncomeMinor)}
        </MetricRow>
        <MetricRow label="Income this month" minor={monthIncomeMinor}>
          {incomeContext(monthExpenseMinor, monthIncomeMinor)}
        </MetricRow>
        <MetricRow label="Net worth" minor={netWorthMinor}>
          <span className="caption">Everything you own less everything you owe</span>
        </MetricRow>
      </dl>
    </section>
  );
}
