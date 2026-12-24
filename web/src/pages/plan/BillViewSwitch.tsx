import { useSlidingIndicator } from "../../hooks/useSlidingIndicator";

export type BillView = "list" | "calendar";

const VIEWS: readonly { value: BillView; label: string }[] = [
  { value: "list", label: "List" },
  { value: "calendar", label: "Calendar" },
];

interface BillViewSwitchProps {
  value: BillView;
  onChange: (view: BillView) => void;
}

// Segmented choice between the bills list and the calendar. The pressed state shows by fill and weight, not colour alone.
export function BillViewSwitch({ value, onChange }: BillViewSwitchProps) {
  const groupRef = useSlidingIndicator<HTMLDivElement>({
    itemSelector: ".plan-segment",
    activeSelector: '.plan-segment[aria-pressed="true"]',
    activeKey: value,
  });
  return (
    <div className="plan-segmented" role="group" aria-label="Bills view" ref={groupRef}>
      <span className="sliding-indicator" aria-hidden="true" />
      {VIEWS.map((view) => (
        <button key={view.value} type="button" className="plan-segment" aria-pressed={value === view.value} onClick={() => onChange(view.value)}>
          {view.label}
        </button>
      ))}
    </div>
  );
}
