import { useState } from "react";
import { getTaxSummary, type TaxSummary, type TaxSummarySection } from "../../api/tax";
import { LoadError } from "../../components/LoadError";
import { SelectField } from "../../components/SelectField";
import { useLoader } from "../../hooks/useLoader";
import { Money } from "../../components/Money";
import { formatMinor } from "../../lib/money";
import { taxSectionLabel } from "../transactions/transactionLabels";
import { ProgressBar } from "./ProgressBar";
import { formatPlanDate, usedPercent } from "./planFormat";
import { fyForDate, fyOptions } from "./taxForm";

export function TaxSection() {
  const [currentFy] = useState(() => fyForDate(new Date()));
  const [fy, setFy] = useState(currentFy);
  return (
    <section className="plan-block" aria-labelledby="tax-heading">
      <div className="plan-block-head">
        <h2 id="tax-heading" className="section-title">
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
      <div className="panel">
        <TaxBody key={fy} fy={fy} />
      </div>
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
      <p className="caption">
        No tax-tagged transactions in this year. Set a tax section on a transaction to see it here.
      </p>
    );
  }
  return (
    <>
      <div className="plan-tax-summary">
        <span className="caption">
          {formatPlanDate(summary.start_date)} to {formatPlanDate(summary.end_date)}
        </span>
        <span className="plan-tax-total">
          <span className="caption">Total</span>
          <Money minor={summary.total_minor} className="plan-tax-total-amount" />
        </span>
      </div>
      <ul className="plan-rows">
        {sections.map((section) => (
          <TaxSectionRow key={section.tax_section} section={section} />
        ))}
      </ul>
    </>
  );
}

// One row per section: name and note on the left, used against the limit on the right, the bar beneath.
function TaxSectionRow({ section }: { section: TaxSummarySection }) {
  const label = taxSectionLabel(section.tax_section);
  const limit = section.limit_minor;
  const count = section.transaction_count;
  const countText = `${count} ${count === 1 ? "transaction" : "transactions"}`;
  return (
    <li className="plan-line">
      <div className="plan-line-head">
        <div className="plan-line-main">
          <span className="row-title">{label}</span>
          <span className="caption">{limit === null ? countText : `${countText} · Old regime limit`}</span>
        </div>
        {limit === null ? (
          <Money minor={section.total_minor} className="plan-tax-amount" />
        ) : (
          <span className="caption plan-line-figures num">
            {formatMinor(section.total_minor)} of {formatMinor(limit)}
          </span>
        )}
      </div>
      {limit === null ? null : <ProgressBar label={`${label} used`} percent={usedPercent(section.total_minor, limit)} size="sm" />}
    </li>
  );
}
