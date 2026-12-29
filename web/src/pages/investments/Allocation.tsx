import type { AllocationPart } from "../../api/wealth";
import { Money } from "../../components/Money";
import { bpsText, CLASS_LABELS } from "./labels";

// A stacked bar and a list of the same parts, in the same order. Names, amounts and percents are text.
export function Allocation({ parts }: { parts: readonly AllocationPart[] }) {
  if (parts.length === 0) {
    return null;
  }
  return (
    <section className="panel" aria-labelledby="inv-allocation-heading">
      <h2 id="inv-allocation-heading" className="section-title">
        Allocation
      </h2>
      <div className="alloc-bar" aria-hidden="true">
        {parts.map((part) => (
          <span key={part.asset_class} className={`alloc-segment is-${part.asset_class}`} style={{ flexGrow: part.share_bps }} />
        ))}
      </div>
      <ul className="alloc-list">
        {parts.map((part) => (
          <li key={part.asset_class} className="alloc-row">
            <span className={`alloc-dot is-${part.asset_class}`} aria-hidden="true" />
            <span className="alloc-name">{CLASS_LABELS[part.asset_class]}</span>
            <span className="alloc-amount">
              <Money minor={part.value_minor} />
            </span>
            <span className="caption num alloc-percent">{bpsText(part.share_bps)}</span>
          </li>
        ))}
      </ul>
    </section>
  );
}
