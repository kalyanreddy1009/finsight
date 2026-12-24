import { useEffect, useRef } from "react";
import { getBillCalendar, type BillCalendarResponse } from "../../api/recurring";
import { LoadError } from "../../components/LoadError";
import { Money } from "../../components/Money";
import { useLoader } from "../../hooks/useLoader";
import { BillAgenda } from "./BillAgenda";
import { dayLabel, dayNumber, groupByDate, monthGrid, type DateGroup } from "./calendarGrid";
import { monthLabel } from "./planFormat";

const WEEKDAY_LETTERS = ["M", "T", "W", "T", "F", "S", "S"];
const MAX_DOTS = 3;

interface BillCalendarBodyProps {
  // YYYY-MM, or null for the server's current month, which is requested without a month parameter.
  month: string | null;
  // Reports the server's date, YYYY-MM-DD, with every answer.
  onToday: (today: string) => void;
}

// Loads one month and draws it. Mounted per month via key.
export function BillCalendarBody({ month, onToday }: BillCalendarBodyProps) {
  const loader = useLoader(() => getBillCalendar(month ?? undefined), `recurring-calendar:${month ?? "current"}`);
  const state = loader.state;
  const today = state.status === "ready" ? state.data.today : null;
  useEffect(() => {
    if (today !== null) {
      onToday(today);
    }
  }, [today, onToday]);
  if (state.status === "loading") {
    return (
      <p className="empty-state" role="status">
        Loading bills…
      </p>
    );
  }
  if (state.status === "error") {
    return <LoadError message="Could not load the calendar. Check your connection and try again." onRetry={loader.reload} />;
  }
  return <CalendarMonth data={state.data} />;
}

interface CalendarMonthProps {
  data: BillCalendarResponse;
}

// The total, the month grid, the empty line and the agenda. A day press focuses that day's agenda heading.
function CalendarMonth({ data }: CalendarMonthProps) {
  const month = data.month;
  const scopeRef = useRef<HTMLDivElement>(null);
  const groups = groupByDate(data.items);
  const groupByIso = new Map(groups.map((group) => [group.date, group]));
  const monthName = monthLabel(month);

  function focusDay(iso: string) {
    const heading = scopeRef.current?.querySelector<HTMLElement>(`[data-agenda-day="${iso}"]`);
    if (!heading) {
      return;
    }
    heading.focus();
    // jsdom has no scrollIntoView.
    if (typeof heading.scrollIntoView === "function") {
      heading.scrollIntoView({ block: "nearest" });
    }
  }

  return (
    <div className="plan-cal" ref={scopeRef}>
      {data.items.length > 0 ? (
        <p className="plan-cal-total">
          <Money minor={data.total_minor} /> due in {monthName}
        </p>
      ) : null}
      <div className="plan-cal-weekdays" aria-hidden="true">
        {WEEKDAY_LETTERS.map((letter, index) => (
          <span key={index}>{letter}</span>
        ))}
      </div>
      <div className="plan-cal-days">
        {monthGrid(month)
          .flat()
          .map((iso, index) => (
            <DayCell
              key={iso ?? `blank-${index}`}
              iso={iso}
              group={iso === null ? undefined : groupByIso.get(iso)}
              today={data.today}
              onPress={focusDay}
            />
          ))}
      </div>
      {data.items.length === 0 ? <p className="caption plan-cal-empty">No bills due in {monthName}.</p> : null}
      <BillAgenda overdue={data.overdue_items} groups={groups} />
    </div>
  );
}

interface DayCellProps {
  // YYYY-MM-DD, or null for a blank cell before the 1st or after the last day.
  iso: string | null;
  group: DateGroup | undefined;
  // YYYY-MM-DD, the server's today.
  today: string;
  onPress: (iso: string) => void;
}

function DayCell({ iso, group, today, onPress }: DayCellProps) {
  if (iso === null) {
    return <span className="plan-cal-day is-blank" aria-hidden="true" />;
  }
  const count = group?.items.length ?? 0;
  const isToday = iso === today;
  const classes = ["plan-cal-day", count > 0 ? "has-bills" : null, isToday ? "is-today" : null].filter(Boolean).join(" ");
  const content = (
    <>
      <span className="plan-cal-num">{dayNumber(iso)}</span>
      {isToday ? <span className="visually-hidden">Today</span> : null}
    </>
  );
  const currentDate = isToday ? "date" : undefined;
  if (count === 0) {
    // A day with nothing due is only a number, so a screen reader skips it unless it is today.
    return (
      <span className={classes} aria-current={currentDate} aria-hidden={isToday ? undefined : true}>
        {content}
      </span>
    );
  }
  return (
    <button type="button" className={classes} aria-label={dayLabel(iso, count)} aria-current={currentDate} onClick={() => onPress(iso)}>
      {content}
      <span className="plan-cal-dots" aria-hidden="true">
        {Array.from({ length: Math.min(count, MAX_DOTS) }, (_, index) => (
          <span key={index} className="plan-cal-dot" />
        ))}
      </span>
    </button>
  );
}
