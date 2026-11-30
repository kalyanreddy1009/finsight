import type { CSSProperties, PointerEvent } from "react";
import type { SafeToSpend } from "../../api/types";
import { formatMinor } from "../../lib/money";
import { buildBreakdown, describeBreakdown, type BreakdownKey } from "./breakdown";

interface BreakdownBarProps {
  safe: SafeToSpend;
  activeKey: BreakdownKey | null;
  onActiveChange: (key: BreakdownKey | null) => void;
}

function stateClass(key: BreakdownKey, activeKey: BreakdownKey | null): string {
  if (activeKey === null) return "";
  return key === activeKey ? " is-active" : " is-dim";
}

// Signature element. The bar is a graphic; the legend beneath carries the same numbers as text. Hovering a
// segment or hovering a legend item highlights both (activeKey lives in SafeToSpend).
export function BreakdownBar({ safe, activeKey, onActiveChange }: BreakdownBarProps) {
  const segments = buildBreakdown(safe);
  // Highlight is pointer-only; a tap (touch) does not flash it.
  const enter = (event: PointerEvent, key: BreakdownKey) => {
    if (event.pointerType !== "touch") onActiveChange(key);
  };
  const leave = (event: PointerEvent) => {
    if (event.pointerType !== "touch") onActiveChange(null);
  };
  return (
    <div className="breakdown">
      <div className="breakdown-bar" role="img" aria-label={describeBreakdown(safe)}>
        {segments.map((segment, index) => (
          <span
            key={segment.key}
            className={`breakdown-segment seg-${segment.key}${stateClass(segment.key, activeKey)}`}
            style={{ width: `${segment.widthPercent}%`, "--i": index } as unknown as CSSProperties}
            aria-hidden="true"
            onPointerEnter={(event) => enter(event, segment.key)}
            onPointerLeave={leave}
          />
        ))}
      </div>
      <ul className="breakdown-legend">
        <li className="legend-row">
          <span className="legend-label">Liquid cash</span>
          <span className="legend-amount">{formatMinor(safe.liquid_cash_minor)}</span>
        </li>
        {segments.map((segment) => (
          <li
            key={segment.key}
            className={`legend-row${stateClass(segment.key, activeKey)}`}
            data-key={segment.key}
            onPointerEnter={(event) => enter(event, segment.key)}
            onPointerLeave={leave}
          >
            <span className={`legend-swatch seg-${segment.key}`} aria-hidden="true" />
            <span className="legend-label">{segment.label}</span>
            <span className="legend-amount">
              {segment.key === "remaining"
                ? formatMinor(segment.amountMinor)
                : formatMinor(-segment.amountMinor)}
            </span>
          </li>
        ))}
      </ul>
    </div>
  );
}
