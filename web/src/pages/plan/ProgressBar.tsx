interface ProgressBarProps {
  label: string;
  percent: number;
  // True when the amount has passed its limit: the fill turns to the negative signal (the text beside it says so too).
  over?: boolean;
}

// The bar is decoration for sighted users; the text beside it carries the amounts.
export function ProgressBar({ label, percent, over = false }: ProgressBarProps) {
  return (
    <div
      className={over ? "plan-progress is-over" : "plan-progress"}
      role="progressbar"
      aria-label={label}
      aria-valuemin={0}
      aria-valuemax={100}
      aria-valuenow={percent}
    >
      <div className="plan-progress-fill" style={{ width: `${percent}%` }} />
    </div>
  );
}
