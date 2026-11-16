import { useState } from "react";
import { getTaxSummary, type TaxSummary, type TaxSummarySection } from "../../api/tax";
import { LoadError } from "../../components/LoadError";
import { SelectField } from "../../components/SelectField";
import { useLoader } from "../../hooks/useLoader";
import { formatMinor } from "../../lib/money";
import { taxSectionLabel } from "../transactions/transactionLabels";
import { ProgressBar } from "./ProgressBar";
import { formatPlanDate, usedPercent } from "./planFormat";
import { fyForDate, fyOptions } from "./taxForm";

export function TaxSection() {
  const [currentFy] = useState(() => fyForDate(new Date()));
  const [fy, setFy] = useState(currentFy);
  return (
    <section className="plan-section" aria-labelledby="tax-heading">
      <div className="plan-section-header">
        <h2 id="tax-heading" className="plan-section-title">
          Tax
        </h2>
        <div className="plan-fy-select">
          <SelectField
            id="tax-fy"
            label="Financial year"
            value={String(fy)}
            options={fyOptions(currentFy)}
            onChange={(event) => setFy(Number(event.target.value))}
          />
        </div>
      </div>
      <TaxBody key={fy} fy={fy} />
    </section>
  );
}

// Keyed by financial year, so changing the selector loads that year's summary.
function TaxBody({ fy }: { fy: number }) {
  const loader = useLoader(() => getTaxSummary(fy), `tax:${fy}`);
  const state = loader.state;
  if (state.status === "loading") {
    return (
      <p className="empty-state" role="status">
        Loading tax summary…
      </p>
    );
  }
  if (state.status === "error") {
    return <LoadError message="Could not load your tax summary. Check your connection and try again." onRetry={loader.reload} />;
  }
  return <TaxSummaryView summary={state.data} />;
}

function TaxSummaryView({ summary }: { summary: TaxSummary }) {
  const sections = summary.sections.filter((section) => section.tax_section !== "NONE");
  if (sections.length === 0) {
    return (
      <p className="empty-state">
        No tax-tagged transactions in this year. Set a tax section on a transaction to see it here.
      </p>
    );
  }
  return (
    <>
      <div className="plan-tax-summary">
        <span className="secondary-text">
          {formatPlanDate(summary.start_date)} to {formatPlanDate(summary.end_date)}
        </span>
        <span className="plan-tax-total">
          <span className="secondary-text">Total</span>
          <span className="num plan-tax-total-amount">{formatMinor(summary.total_minor)}</span>
        </span>
      </div>
      <ul className="row-list">
        {sections.map((section) => (
          <TaxSectionRow key={section.tax_section} section={section} />
        ))}
      </ul>
    </>
  );
}

// Same row shape as the budget category rows: name and amounts on line 1, the bar at full width, then a note.
function TaxSectionRow({ section }: { section: TaxSummarySection }) {
  const label = taxSectionLabel(section.tax_section);
  const limit = section.limit_minor;
  const count = section.transaction_count;
  const countText = `${count} ${count === 1 ? "transaction" : "transactions"}`;
  return (
    <li className="row plan-budget-row">
      <div className="row-main">
        <div className="plan-budget-line">
          <span className="row-title">{label}</span>
          {limit === null ? (
            <span className="num plan-tax-amount">{formatMinor(section.total_minor)}</span>
          ) : (
            <span className="num plan-budget-figures">
              {formatMinor(section.total_minor)} of {formatMinor(limit)}
            </span>
          )}
        </div>
        {limit === null ? null : <ProgressBar label={`${label} used`} percent={usedPercent(section.total_minor, limit)} />}
        <span className="secondary-text">{limit === null ? countText : `${countText} · Old regime limit`}</span>
      </div>
    </li>
  );
}
