import { useState, type CSSProperties } from "react";
import type { SafeToSpend as SafeToSpendData } from "../../api/types";
import { WarningIcon } from "../../components/icons";
import { useCountUp } from "../../hooks/useCountUp";
import { formatMinor } from "../../lib/money";
import { BreakdownBar } from "./BreakdownBar";
import type { BreakdownKey } from "./breakdown";

const COUNT_UP_MS = 600;

export function SafeToSpend({ safe }: { safe: SafeToSpendData }) {
  const [activeKey, setActiveKey] = useState<BreakdownKey | null>(null);
  const countedMinor = useCountUp(safe.safe_to_spend_minor, { duration: COUNT_UP_MS });
  return (
    <section
      className="card hero safe-to-spend"
      aria-labelledby="safe-to-spend-heading"
      style={{ "--i": 0 } as CSSProperties}
    >
      <h2 id="safe-to-spend-heading" className="eyebrow">
        Safe to Spend
      </h2>
      {safe.is_liquidity_deficit ? (
        <div className="deficit">
          <WarningIcon className="deficit-icon" />
          <div className="deficit-text">
            <p className="title2 deficit-title">Short by {formatMinor(safe.deficit_minor)}</p>
            <p className="footnote">
              Card dues, upcoming bills and goal locks are more than your liquid cash, so nothing is safe to
              spend today.
            </p>
          </div>
        </div>
      ) : (
        <>
          {/* The digits count up. As an image, the figure is announced by its label (the final amount) only. */}
          <p className="large-title amount num" role="img" aria-label={formatMinor(safe.safe_to_spend_minor)}>
            {formatMinor(countedMinor)}
          </p>
          <p className="footnote">Safe to spend today: {formatMinor(safe.daily_safe_burn_minor)}</p>
        </>
      )}
      <BreakdownBar safe={safe} activeKey={activeKey} onActiveChange={setActiveKey} />
    </section>
  );
}
