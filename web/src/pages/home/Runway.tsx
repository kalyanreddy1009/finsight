import { useRef, useState, type CSSProperties, type KeyboardEvent } from "react";
import type { SafeToSpend, UpcomingBill } from "../../api/types";
import { ChartTooltip } from "../../components/ChartTooltip";
import { Money } from "../../components/Money";
import { usePrefersReducedMotion } from "../../hooks/usePrefersReducedMotion";
import { formatMinor, formatWholeRupees } from "../../lib/money";
import { nextIndex } from "./roving";
import { buildRunway, lastDayLabel, lastDayLongLabel, longDayLabel, type RunwayDay } from "./runwayDays";

const TOOLTIP_ID = "runway-tooltip";
const MINUS = "−";

function billCount(count: number): string {
  return `${count} ${count === 1 ? "bill" : "bills"}`;
}

// "Today, Tuesday 1 December: 2 bills due, ₹5,099.00" or "Thursday 4 December: no bills".
function dayName(day: RunwayDay): string {
  const label = `${day.isToday ? "Today, " : ""}${longDayLabel(day.date)}`;
  return day.bills.length === 0
    ? `${label}: no bills`
    : `${label}: ${billCount(day.bills.length)} due, ${formatMinor(day.billsMinor)}`;
}

// "Cash ₹7,29,870 − card dues ₹63,510 − bills ₹26,047 = ₹6,40,313"; zero terms are left out, the result stays.
function equationText(safe: SafeToSpend): string {
  const terms: [string, number][] = [
    ["card dues", safe.card_liability_minor],
    ["bills", safe.upcoming_obligations_minor],
    ["goals", safe.goal_locks_minor],
  ];
  const parts = [`Cash ${formatWholeRupees(safe.liquid_cash_minor)}`];
  for (const [label, minor] of terms) {
    if (minor !== 0) parts.push(`${MINUS} ${label} ${formatWholeRupees(minor)}`);
  }
  const result = safe.is_liquidity_deficit ? -safe.deficit_minor : safe.safe_to_spend_minor;
  return `${parts.join(" ")} = ${formatWholeRupees(result)}`;
}

function summarySentence(safe: SafeToSpend, asOf: string): string {
  if (safe.is_liquidity_deficit) {
    return `You are ${formatWholeRupees(safe.deficit_minor)} short this month. Bills and card dues are more than your cash.`;
  }
  const days = safe.days_remaining_in_month;
  const span = days <= 1 ? "today" : `a day for the next ${days} days`;
  return `You can spend ${formatWholeRupees(safe.daily_safe_burn_minor)} ${span}; ${formatWholeRupees(safe.safe_to_spend_minor)} is safe to spend until ${lastDayLongLabel(asOf)}.`;
}

// Visual only: the visually-hidden sentence above it is the one accessible summary.
function Headline({ safe, asOf }: { safe: SafeToSpend; asOf: string }) {
  if (safe.is_liquidity_deficit) {
    return (
      <div className="runway-headline is-deficit" aria-hidden="true">
        <p className="hero-figure">
          <Money minor={safe.deficit_minor} whole /> <span className="metric runway-unit">short this month</span>
        </p>
        <p className="row-title runway-sub">Bills and card dues are more than your cash.</p>
      </div>
    );
  }
  return (
    <div className="runway-headline" aria-hidden="true">
      <p className="hero-figure">
        <Money minor={safe.daily_safe_burn_minor} whole /> <span className="metric runway-unit">a day</span>
      </p>
      <p className="row-title runway-sub">
        <Money minor={safe.safe_to_spend_minor} whole /> safe until {lastDayLabel(asOf)}
      </p>
    </div>
  );
}

// The Month Runway (docs/ui-v3-spec.md §1, §4): one column per remaining day, today lit, bills as markers on their
// due dates. The strip is a group of buttons with one tab stop; arrows, Home and End move between days.
export function Runway({ safe, asOf, bills }: { safe: SafeToSpend; asOf: string; bills: UpcomingBill[] }) {
  const days = buildRunway(asOf, safe.days_remaining_in_month, bills);
  const reducedMotion = usePrefersReducedMotion();
  const [hovered, setHovered] = useState<number | null>(null);
  const [focused, setFocused] = useState<number | null>(null);
  const [tabStop, setTabStop] = useState(0);
  const targets = useRef<(HTMLButtonElement | null)[]>([]);
  const active = hovered ?? focused;
  const activeDay = active === null ? undefined : days[active];
  const rovingIndex = Math.min(tabStop, Math.max(0, days.length - 1));

  const activate = (index: number) => {
    setFocused(index);
    setTabStop(index);
  };
  const onKeyDown = (event: KeyboardEvent, index: number) => {
    if (event.key === "Escape") {
      setHovered(null);
      setFocused(null);
      return;
    }
    const next = nextIndex(event.key, index, days.length);
    if (next === null) return;
    event.preventDefault();
    activate(next);
    targets.current[next]?.focus();
  };

  return (
    <section className="panel runway" aria-labelledby="runway-heading">
      <h2 id="runway-heading" className="visually-hidden">
        Month runway
      </h2>
      <p className="visually-hidden">{summarySentence(safe, asOf)}</p>
      <Headline safe={safe} asOf={asOf} />
      {days.length > 0 ? (
        <div
          className={reducedMotion ? "runway-strip is-static" : "runway-strip"}
          role="group"
          aria-label="Days left this month"
        >
          {days.map((day, index) => {
            const lit = day.isToday && !safe.is_liquidity_deficit;
            const classes = ["runway-day", lit ? "is-today" : "", day.bills.length > 0 ? "has-bills" : ""];
            return (
              <button
                key={day.date}
                ref={(node) => {
                  targets.current[index] = node;
                }}
                type="button"
                className={classes.filter(Boolean).join(" ")}
                style={{ "--i": index } as CSSProperties}
                tabIndex={index === rovingIndex ? 0 : -1}
                aria-label={dayName(day)}
                aria-describedby={active === index ? TOOLTIP_ID : undefined}
                onFocus={() => activate(index)}
                onClick={() => activate(index)}
                onBlur={() => setFocused(null)}
                onKeyDown={(event) => onKeyDown(event, index)}
                onPointerEnter={(event) => {
                  if (event.pointerType !== "touch") setHovered(index);
                }}
                onPointerLeave={(event) => {
                  if (event.pointerType !== "touch") setHovered(null);
                }}
              >
                {day.bills.length > 0 ? <span className="runway-dot" aria-hidden="true" /> : null}
                <span className="runway-bar" aria-hidden="true" />
                {day.isToday || day.isMonday ? (
                  <span className="caption is-quiet runway-num" aria-hidden="true">
                    {day.dayOfMonth}
                  </span>
                ) : null}
              </button>
            );
          })}
        </div>
      ) : null}
      {activeDay === undefined || active === null ? null : (
        <ChartTooltip id={TOOLTIP_ID} anchors={targets} index={active}>
          <span className="chart-tooltip-title">{longDayLabel(activeDay.date)}</span>
          {activeDay.bills.length === 0 ? (
            <span className="chart-tooltip-row">No bills</span>
          ) : (
            activeDay.bills.map((bill, index) => (
              <span key={`${index}-${bill.name}`} className="chart-tooltip-row">
                {bill.name} {formatMinor(bill.amountMinor)}
              </span>
            ))
          )}
        </ChartTooltip>
      )}
      <p className="caption runway-equation">{equationText(safe)}</p>
    </section>
  );
}
