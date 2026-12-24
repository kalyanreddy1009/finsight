import { useState } from "react";
import { Button } from "../../components/Button";
import { ChevronIcon, ChevronLeftIcon } from "../../components/icons";
import { BillCalendarBody } from "./BillCalendarBody";
import { monthKeyOf, monthLabel, shiftMonth } from "./planFormat";

// The calendar reaches this many months past the current one, and no earlier than the current one.
const MONTHS_AHEAD = 12;

// Month navigation lives here; BillCalendarBody is keyed by month so each month loads on its own.
// Previous and Next are aria-disabled rather than disabled, so the focused button keeps focus at either end.
export function BillCalendar() {
  const [currentMonth] = useState(() => monthKeyOf(new Date()));
  const [month, setMonth] = useState(currentMonth);
  const lastMonth = shiftMonth(currentMonth, MONTHS_AHEAD);

  // Month keys are YYYY-MM, so they compare correctly as strings.
  function move(delta: number) {
    const next = shiftMonth(month, delta);
    if (next < currentMonth || next > lastMonth) {
      return;
    }
    setMonth(next);
  }

  return (
    <div className="plan-calendar">
      <div className="plan-month-nav">
        <Button
          variant="plain"
          className="plan-icon-btn"
          aria-label="Previous month"
          aria-disabled={month <= currentMonth}
          onClick={() => move(-1)}
        >
          <ChevronLeftIcon className="plan-icon" />
        </Button>
        <span className="plan-month-name" aria-live="polite">
          {monthLabel(month)}
        </span>
        <Button variant="plain" className="plan-icon-btn" aria-label="Next month" aria-disabled={month >= lastMonth} onClick={() => move(1)}>
          <ChevronIcon className="plan-icon" />
        </Button>
      </div>
      <BillCalendarBody key={month} month={month} currentMonth={currentMonth} />
    </div>
  );
}
