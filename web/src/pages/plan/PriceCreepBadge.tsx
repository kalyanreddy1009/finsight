const BPS_PER_PERCENT = 100;
const ONE_DECIMAL_BELOW_PERCENT = 10;

// 1200 bps reads "12%"; 550 bps reads "5.5%"; 501 bps reads "5.1%". Below 10%, one decimal rounded up
// to the tenth, so the label never reads lower than the real rise. No trailing ".0" (500 bps reads "5%").
export function riseLabel(bps: number): string {
  const percent = bps / BPS_PER_PERCENT;
  if (percent < ONE_DECIMAL_BELOW_PERCENT) {
    return `${Math.ceil(bps / 10) / 10}%`;
  }
  return `${Math.round(percent)}%`;
}

function UpArrowIcon() {
  return (
    <svg className="plan-creep-icon" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2.2" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true" focusable="false">
      <path d="M12 19V5M6 11l6-6 6 6" />
    </svg>
  );
}

interface PriceCreepBadgeProps {
  // Integer basis points, e.g. 1200 is +12%. Null when the rise is unknown.
  priceChangeBps: number | null;
}

// "Up 18%" in the warning colour with an up arrow, so it reads without colour too.
export function PriceCreepBadge({ priceChangeBps }: PriceCreepBadgeProps) {
  const label = priceChangeBps === null ? "Price up" : `Up ${riseLabel(priceChangeBps)}`;
  return (
    <span className="plan-creep">
      <UpArrowIcon />
      {label}
    </span>
  );
}
