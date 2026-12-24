import { useCallback, useState } from "react";
import { Button } from "../../components/Button";
import { ChevronIcon, ChevronLeftIcon } from "../../components/icons";
import { BillCalendarBody } from "./BillCalendarBody";
import { monthKeyOf, monthLabel, shiftMonth } from "./planFormat";

// The calendar reaches this many months past the current one, and no earlier than the current one.
const MONTHS_AHEAD = 12;
// "2026-12" out of "2026-12-25".
const MONTH_KEY_LENGTH = 7;

interface BillCalendarProps {
  // Goes up after every saved bill change, so the month on screen loads again.
  revision?: number;
}

// Month navigation lives here; BillCalendarBody is keyed by month so each month loads on its own.
// The server's clock decides the current month: the browser's is only the label until the first answer.
// Previous and Next are aria-disabled rather than disabled, so the focused button keeps focus at either end.
export function BillCalendar({ revision = 0 }: BillCalendarProps) {
  const [currentMonth, setCurrentMonth] = useState(() => monthKeyOf(new Date()));
  // Null follows the current month, whichever it is.
  const [selected, setSelected] = useState<string | null>(null);
  const month = selected === null || selected < currentMonth ? currentMonth : selected;
  const lastMonth = shiftMonth(currentMonth, MONTHS_AHEAD);

  // Month keys are YYYY-MM, so they compare correctly as strings.
  function move(delta: number) {
    const next = shiftMonth(month, delta);
    if (next < currentMonth || next > lastMonth) {
      return;
    }
    setSelected(next === currentMonth ? null : next);
  }

  // today is the server's date, YYYY-MM-DD.
  const syncToday = useCallback((today: string) => setCurrentMonth(today.slice(0, MONTH_KEY_LENGTH)), []);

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
      <BillCalendarBody key={`${selected ?? "current"}:${revision}`} month={selected} onToday={syncToday} />
    </div>
  );
}
