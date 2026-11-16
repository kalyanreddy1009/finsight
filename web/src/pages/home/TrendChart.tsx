import { useRef, useState, type KeyboardEvent } from "react";
import type { InsightsSummary, TrendPoint } from "../../api/types";
import { formatMinor } from "../../lib/money";
import { describeTrend, shortMonth, trendTakeaway } from "./insightFormat";

const CHART_WIDTH = 600;
const CHART_HEIGHT = 140;
const BAR_GAP_RATIO = 0.2;
const MIN_BAR_HEIGHT = 2;
const BAR_TOP_RADIUS = 3;
// Bars rise from the baseline one after another on mount (motion.css, reveal-up, 320ms each). The stagger is
// 30ms, shrunk when there are many bars so the last delay stays at 280ms and the whole reveal ends within 600ms.
const BAR_STAGGER_MS = 30;
const MAX_LAST_DELAY_MS = 280;
const MONTH_LONG_FORMAT = new Intl.DateTimeFormat("en-IN", { month: "long", year: "numeric", timeZone: "UTC" });

// "<Month YYYY>: Income ₹x · Spending ₹y"; the readout and each target's accessible name.
function monthSummary(point: TrendPoint): string {
  const [year, month] = point.year_month.split("-").map(Number);
  const label = year === undefined || month === undefined ? point.year_month : MONTH_LONG_FORMAT.format(new Date(Date.UTC(year, month - 1, 1)));
  return `${label}: Income ${formatMinor(point.income_minor)} · Spending ${formatMinor(point.expense_minor)}`;
}

// Index a key moves to, or null when the key is not a navigation key.
function nextIndex(key: string, index: number, count: number): number | null {
  switch (key) {
    case "ArrowRight":
      return Math.min(count - 1, index + 1);
    case "ArrowLeft":
      return Math.max(0, index - 1);
    case "Home":
      return 0;
    case "End":
      return count - 1;
    default:
      return null;
  }
}

function barStagger(barCount: number): number {
  return Math.min(BAR_STAGGER_MS, MAX_LAST_DELAY_MS / Math.max(1, barCount - 1));
}

interface Bar {
  key: string;
  x: number;
  y: number;
  width: number;
  height: number;
  series: "income" | "spending";
}

// Rounded top corners only: the bar still sits flush on the baseline.
function barPath(bar: Bar): string {
  const radius = Math.min(BAR_TOP_RADIUS, bar.width / 2, bar.height);
  const right = bar.x + bar.width;
  const bottom = bar.y + bar.height;
  return [
    `M${bar.x},${bottom}`,
    `V${bar.y + radius}`,
    `A${radius},${radius} 0 0 1 ${bar.x + radius},${bar.y}`,
    `H${right - radius}`,
    `A${radius},${radius} 0 0 1 ${right},${bar.y + radius}`,
    `V${bottom}`,
    "Z",
  ].join(" ");
}

function buildBars(trend: readonly TrendPoint[]): Bar[] {
  const peak = Math.max(1, ...trend.flatMap((point) => [point.income_minor, point.expense_minor]));
  const slot = CHART_WIDTH / Math.max(1, trend.length);
  const barWidth = (slot * (1 - 2 * BAR_GAP_RATIO)) / 2;
  return trend.flatMap((point, index) => {
    const left = index * slot + slot * BAR_GAP_RATIO;
    const make = (series: Bar["series"], value: number, offset: number): Bar => {
      const height = value <= 0 ? 0 : Math.max(MIN_BAR_HEIGHT, (value / peak) * (CHART_HEIGHT - 4));
      return { key: `${point.year_month}-${series}`, x: left + offset, y: CHART_HEIGHT - height, width: barWidth, height, series };
    };
    return [make("income", point.income_minor, 0), make("spending", point.expense_minor, barWidth)];
  });
}

function monthBars(bars: readonly Bar[], index: number): Bar[] {
  return bars.slice(index * 2, index * 2 + 2);
}

// Grouped bars: income (left) and spending (right) per month. Month labels are HTML so they stay readable.
// Each month is also one transparent button over its full column: hover, focus or tap marks it active. The
// active state dims the other months' groups (a wrapper, so the bars' own reveal animation is left alone).
export function TrendChart({ summary }: { summary: InsightsSummary }) {
  const { trend } = summary;
  const bars = buildBars(trend);
  const [hovered, setHovered] = useState<number | null>(null);
  const [focused, setFocused] = useState<number | null>(null);
  const active = hovered ?? focused;
  const [tabStop, setTabStop] = useState<number | null>(null);
  const targets = useRef<(HTMLButtonElement | null)[]>([]);
  const lastIndex = trend.length - 1;
  const current = Math.min(active ?? lastIndex, lastIndex);
  const rovingIndex = Math.min(tabStop ?? lastIndex, lastIndex);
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
    const next = nextIndex(event.key, index, trend.length);
    if (next === null) return;
    event.preventDefault();
    activate(next);
    targets.current[next]?.focus();
  };
  return (
    <section className="card" aria-labelledby="trend-heading">
      <h2 id="trend-heading" className="eyebrow">
        Six-Month Trend
      </h2>
      <p className="headline">{trendTakeaway(summary)}</p>
      {trend.length > 0 ? (
        <>
          <div className="trend-plot">
            <svg
              className="trend-chart"
              viewBox={`0 0 ${CHART_WIDTH} ${CHART_HEIGHT}`}
              preserveAspectRatio="none"
              aria-hidden="true"
            >
              <line className="trend-base" x1="0" y1={CHART_HEIGHT} x2={CHART_WIDTH} y2={CHART_HEIGHT} />
              {trend.map((point, month) => (
                <g
                  key={point.year_month}
                  className={`trend-month${active === null ? "" : month === current ? " is-active" : " is-dim"}`}
                >
                  {monthBars(bars, month).map((bar, offset) => (
                    <path
                      key={bar.key}
                      className={`trend-bar trend-${bar.series}`}
                      d={barPath(bar)}
                      style={{ animationDelay: `${Math.round((month * 2 + offset) * barStagger(bars.length))}ms` }}
                    />
                  ))}
                </g>
              ))}
            </svg>
            <div
              className="trend-targets"
              role="group"
              aria-label={describeTrend(trend)}
              style={{ gridTemplateColumns: `repeat(${trend.length}, minmax(0, 1fr))` }}
            >
              {trend.map((point, month) => (
                <button
                  key={point.year_month}
                  ref={(node) => {
                    targets.current[month] = node;
                  }}
                  type="button"
                  className={`trend-target${active === month ? " is-active" : ""}`}
                  tabIndex={month === rovingIndex ? 0 : -1}
                  aria-label={monthSummary(point)}
                  onFocus={() => activate(month)}
                  onClick={() => activate(month)}
                  onBlur={() => setFocused(null)}
                  onKeyDown={(event) => onKeyDown(event, month)}
                  onPointerEnter={(event) => event.pointerType !== "touch" && setHovered(month)}
                  onPointerLeave={(event) => event.pointerType !== "touch" && setHovered(null)}
                />
              ))}
            </div>
          </div>
          <ul className="trend-months" style={{ gridTemplateColumns: `repeat(${trend.length}, minmax(0, 1fr))` }} aria-hidden="true">
            {trend.map((point) => (
              <li key={point.year_month}>{shortMonth(point.year_month)}</li>
            ))}
          </ul>
          <p className="trend-readout footnote">
            {monthSummary(trend[current] as TrendPoint)}
          </p>
          <ul className="trend-legend">
            <li>
              <span className="trend-swatch trend-income" aria-hidden="true" /> Income
            </li>
            <li>
              <span className="trend-swatch trend-spending" aria-hidden="true" /> Spending
            </li>
          </ul>
          <table className="visually-hidden">
            <caption>Income and spending by month</caption>
            <thead>
              <tr>
                <th scope="col">Month</th>
                <th scope="col">Income</th>
                <th scope="col">Spending</th>
              </tr>
            </thead>
            <tbody>
              {trend.map((point) => (
                <tr key={point.year_month}>
                  <th scope="row">{shortMonth(point.year_month)}</th>
                  <td>{formatMinor(point.income_minor)}</td>
                  <td>{formatMinor(point.expense_minor)}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </>
      ) : null}
    </section>
  );
}
