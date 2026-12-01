interface ProgressBarProps {
  label: string;
  percent: number;
  // True when the amount has passed its limit: the fill turns to the negative signal (the text beside it says so too).
  over?: boolean;
  // True when the amount is close to its limit: the fill turns to the warning signal (words beside it say so too).
  warn?: boolean;
  // Track thickness: sm 4px (rows), md 6px (goals), lg 8px (the budget).
  size?: "sm" | "md" | "lg";
}

// The bar is decoration for sighted users; the text beside it carries the amounts.
export function ProgressBar({ label, percent, over = false, warn = false, size = "md" }: ProgressBarProps) {
  // The fill is drawn with scaleX, so the visual ratio is clamped to the track; the aria values stay as given.
  const ratio = Math.min(Math.max(percent, 0), 100) / 100;
  const classes = ["plan-progress", `is-${size}`, over ? "is-over" : null, !over && warn ? "is-warn" : null]
    .filter(Boolean)
    .join(" ");
  return (
    <div className={classes} role="progressbar" aria-label={label} aria-valuemin={0} aria-valuemax={100} aria-valuenow={percent}>
      <div className="plan-progress-fill" style={{ transform: `scaleX(${ratio})` }} />
    </div>
  );
}
