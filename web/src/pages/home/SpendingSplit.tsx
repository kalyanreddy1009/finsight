import type { SpendingSplitTotals } from "../../api/types";
import { Money } from "../../components/Money";
import { percentText } from "./insightFormat";
import { shouldShowSplit, splitParts, type SplitPart } from "./splitParts";

const UNCATEGORIZED_CAPTION = "Sort uncategorized spending into categories to include it.";

// A stacked bar and a list of the same parts. Colour marks the parts; names, amounts and percents are text.
export function SpendingSplit({ split }: { split: SpendingSplitTotals }) {
  if (!shouldShowSplit(split)) {
    return null;
  }
  const parts = splitParts(split);
  const positive = parts.filter((part) => part.minor > 0);
  return (
    <div className="split">
      <h3 className="split-title">Essential and optional</h3>
      <div className="split-bar" aria-hidden="true">
        {positive.map((part) => (
          <span
            key={part.key}
            className={`split-segment is-${part.key}`}
            style={{ flexGrow: part.shareBp ?? 0 }}
          />
        ))}
      </div>
      <ul className="split-list">
        {parts.map((part) => (
          <SplitRow key={part.key} part={part} />
        ))}
      </ul>
      {split.uncategorized_minor > 0 ? <p className="caption">{UNCATEGORIZED_CAPTION}</p> : null}
    </div>
  );
}

function SplitRow({ part }: { part: SplitPart }) {
  return (
    <li className="split-row">
      <span className={`split-dot is-${part.key}`} aria-hidden="true" />
      <span className="split-name">{part.label}</span>
      <span className="split-amount">
        <Money minor={part.minor} />
      </span>
      {part.shareBp === null ? null : <span className="caption split-percent num">{percentText(part.shareBp)}</span>}
    </li>
  );
}
