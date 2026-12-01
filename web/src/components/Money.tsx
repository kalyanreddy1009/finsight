import { formatWholeRupees, splitMinor } from "../lib/money";

interface MoneyProps {
  // Amount in paise.
  minor: number;
  // Hero and metric figures: whole rupees only, paise dropped toward zero.
  whole?: boolean;
  // A plus sign on positive amounts.
  sign?: boolean;
  className?: string;
}

// Renders an amount with tabular figures and the paise set smaller in the tertiary colour. The parts are plain inline
// text, so assistive technology reads one continuous amount ("₹6,40,313.20").
export function Money({ minor, whole = false, sign = false, className }: MoneyProps) {
  const parts = splitMinor(minor, { sign });
  const classes = className === undefined ? "money" : `money ${className}`;
  return (
    <span className={classes}>
      {whole ? formatWholeRupees(minor, { sign }) : parts.whole}
      {whole ? null : <span className="money-paise">{parts.paise}</span>}
    </span>
  );
}
