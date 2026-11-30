interface ProgressBarProps {
  label: string;
  percent: number;
  // True when the amount has passed its limit: the fill turns to the negative signal (the text beside it says so too).
  over?: boolean;
}

// The bar is decoration for sighted users; the text beside it carries the amounts.
export function ProgressBar({ label, percent, over = false }: ProgressBarProps) {
  // The fill is drawn with scaleX, so the visual ratio is clamped to the track; the aria values stay as given.
  const ratio = Math.min(Math.max(percent, 0), 100) / 100;
  return (
    <div
      className={over ? "plan-progress is-over" : "plan-progress"}
      role="progressbar"
      aria-label={label}
      aria-valuemin={0}
      aria-valuemax={100}
      aria-valuenow={percent}
    >
      <div className="plan-progress-fill" style={{ transform: `scaleX(${ratio})` }} />
    </div>
  );
}
