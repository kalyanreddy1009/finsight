import type { CSSProperties } from "react";
import { formatMinor } from "../../lib/money";

const BP_PER_PERCENT = 100;

interface KpiTilesProps {
  netWorthMinor: number;
  monthExpenseMinor: number;
  monthIncomeMinor: number;
}

// Spending as a whole percent of income, rounded half up in integer paise. Null when no income is recorded.
export function spendPercentOfIncome(expenseMinor: number, incomeMinor: number): number | null {
  if (incomeMinor <= 0) {
    return null;
  }
  // Refunds can make a month's net spending negative; that reads as 0%, never a negative share.
  const spentMinor = Math.max(0, expenseMinor);
  return Math.floor((spentMinor * BP_PER_PERCENT + Math.floor(incomeMinor / 2)) / incomeMinor);
}

export function spendingContext(expenseMinor: number, incomeMinor: number): string {
  const percent = spendPercentOfIncome(expenseMinor, incomeMinor);
  if (percent === null) {
    return expenseMinor > 0 ? "No income recorded this month to compare" : "No spending recorded this month yet";
  }
  return `${percent}% of this month's income`;
}

// Income minus spending: "Saved" when it is zero or more, "Overspent" when it is less.
export function savingsContext(expenseMinor: number, incomeMinor: number): string {
  const difference = incomeMinor - expenseMinor;
  return difference < 0 ? `Overspent ${formatMinor(-difference)}` : `Saved ${formatMinor(difference)}`;
}

// Tone of the savings line: "is-positive" when saved (difference zero or more), "is-negative" when overspent.
export function savingsTone(expenseMinor: number, incomeMinor: number): "is-positive" | "is-negative" {
  return incomeMinor - expenseMinor < 0 ? "is-negative" : "is-positive";
}

// Bar fill as a share of the larger of the two month amounts; empty when there is nothing to compare.
function barScale(valueMinor: number, largerMinor: number): number {
  return largerMinor <= 0 ? 0 : Math.min(1, Math.max(0, valueMinor) / largerMinor);
}

// One glass panel: net worth, a hairline, then this month's spending and income with a dual bar. Each figure
// carries one line of context computed from the dashboard summary only.
export function KpiTiles({ netWorthMinor, monthExpenseMinor, monthIncomeMinor }: KpiTilesProps) {
  const spentMinor = Math.max(0, monthExpenseMinor);
  const largerMinor = Math.max(spentMinor, monthIncomeMinor);
  return (
    <section className="card position-card" aria-labelledby="position-heading" style={{ "--i": 1 } as CSSProperties}>
      <h2 id="position-heading" className="eyebrow">
        Position
      </h2>
      <dl className="kpi-grid position-net-worth">
        <KpiTile label="Net Worth" value={formatMinor(netWorthMinor)} />
      </dl>
      <div className="position-month">
        <dl className="kpi-grid">
          <KpiTile
            label="This Month's Spending"
            value={formatMinor(monthExpenseMinor)}
            context={spendingContext(monthExpenseMinor, monthIncomeMinor)}
          />
          <KpiTile
            label="This Month's Income"
            value={formatMinor(monthIncomeMinor)}
            context={savingsContext(monthExpenseMinor, monthIncomeMinor)}
            tone={savingsTone(monthExpenseMinor, monthIncomeMinor)}
          />
        </dl>
        <div className="dual-bar" aria-hidden="true">
          <span className="dual-track">
            <span className="dual-fill dual-spending" style={{ transform: `scaleX(${barScale(spentMinor, largerMinor)})` }} />
          </span>
          <span className="dual-track">
            <span className="dual-fill dual-income" style={{ transform: `scaleX(${barScale(monthIncomeMinor, largerMinor)})` }} />
          </span>
        </div>
      </div>
    </section>
  );
}

interface KpiTileProps {
  label: string;
  value: string;
  context?: string;
  tone?: "is-positive" | "is-negative";
}

function KpiTile({ label, value, context, tone }: KpiTileProps) {
  const contextClassName = tone === undefined ? "footnote kpi-context" : `footnote kpi-context ${tone}`;
  return (
    <div className="kpi-tile">
      <dt className="eyebrow">{label}</dt>
      <dd className="kpi-value num">{value}</dd>
      {context === undefined ? null : <dd className={contextClassName}>{context}</dd>}
    </div>
  );
}
