import { useEffect, useRef } from "react";
import type { CasPreview, CasScheme } from "../../api/cas";
import { Button } from "../../components/Button";
import { Money } from "../../components/Money";
import { formatIsoDate, periodText } from "../accounts/format";
import { changingCount, countText, STATUS_WORDS } from "./casText";
import { Figure } from "./Figures";
import { CLASS_LABELS } from "./labels";
import { formatUnits } from "./micro";
import type { CasImport } from "./useCasImport";

function SchemeRow({ scheme }: { scheme: CasScheme }) {
  return (
    <li className="inv-holding">
      <div className="inv-holding-title">
        <h4 className="row-title">{scheme.instrument_name}</h4>
        <p className="caption">{`${CLASS_LABELS[scheme.asset_class]} · folio ending ${scheme.folio_last4}`}</p>
        <p>
          <span className="status-text">{STATUS_WORDS[scheme.status]}</span>
        </p>
      </div>
      <dl className="inv-figures">
        <Figure label="Units">
          <span className="num">{formatUnits(scheme.units_micro)}</span>
        </Figure>
        <Figure label="Value">
          <Money minor={scheme.value_minor} />
        </Figure>
        <Figure label="Value date">{formatIsoDate(scheme.valuation_date)}</Figure>
        <Figure label="New entries">
          <span className="num">{scheme.new_cashflows}</span>
        </Figure>
      </dl>
      {scheme.history_starts_after_purchase ? (
        <p className="caption">Earlier purchases are missing, so there is no yearly return yet.</p>
      ) : null}
    </li>
  );
}

function Skipped({ skipped }: { skipped: CasPreview["skipped"] }) {
  if (skipped.length === 0) {
    return null;
  }
  return (
    <>
      <h3 className="headline">Not imported</h3>
      <ul className="inv-flows">
        {skipped.map((item, index) => (
          <li key={`${item.instrument_name}-${index}`} className="inv-flow">
            <p className="row-title">{item.instrument_name}</p>
            <p className="caption">{item.reason}</p>
          </li>
        ))}
      </ul>
    </>
  );
}

export function CasReviewStep({ preview, flow }: { preview: CasPreview; flow: CasImport }) {
  const headingRef = useRef<HTMLHeadingElement>(null);
  const count = changingCount(preview.schemes);
  useEffect(() => {
    headingRef.current?.focus();
  }, []);
  return (
    <div className="form-stack">
      <h3 className="headline" tabIndex={-1} ref={headingRef}>
        Check before importing
      </h3>
      <p className="caption">{`Statement period: ${periodText(preview.period_start, preview.period_end)}`}</p>
      <ul className="inv-flows">
        {preview.schemes.map((scheme, index) => (
          <SchemeRow key={`${scheme.isin}-${index}`} scheme={scheme} />
        ))}
      </ul>
      <Skipped skipped={preview.skipped} />
      {count === 0 ? <p>Nothing in this statement would change your holdings.</p> : null}
      {flow.failure ? (
        <p className="field-error" role="alert">
          {flow.failure}
        </p>
      ) : null}
      <div className="dialog-actions">
        <Button variant="plain" onClick={flow.back} disabled={flow.busy}>
          Back
        </Button>
        {count === 0 ? null : (
          <Button variant="primary" onClick={() => void flow.runImport()} disabled={flow.busy}>
            {flow.busy ? "Importing…" : `Import ${countText(count, "holding", "holdings")}`}
          </Button>
        )}
      </div>
    </div>
  );
}
