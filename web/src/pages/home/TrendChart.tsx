import { useRef, useState, type CSSProperties, type KeyboardEvent } from "react";
import type { InsightsSummary, TrendPoint } from "../../api/types";
import { formatMinor } from "../../lib/money";
import { ChartTooltip } from "../../components/ChartTooltip";
import { describeTrend, shortMonth, trendTakeaway } from "./insightFormat";

const CHART_WIDTH = 600;
const CHART_HEIGHT = 140;
const BAR_GAP_RATIO = 0.2;
const MIN_BAR_HEIGHT = 2;
const BAR_TOP_RADIUS = 3;
const GRID_LINE_FRACTIONS = [0.25, 0.5, 0.75];
const VALUE_LABEL_GAP = "4px";
const TOOLTIP_ID = "trend-tooltip";
const MONTH_LONG_FORMAT = new Intl.DateTimeFormat("en-IN", { month: "long", year: "numeric", timeZone: "UTC" });

// "November 2026"; falls back to the raw key when it is not "YYYY-MM".
function monthLabel(point: TrendPoint): string {
  const [year, month] = point.year_month.split("-").map(Number);
  return year === undefined || month === undefined ? point.year_month : MONTH_LONG_FORMAT.format(new Date(Date.UTC(year, month - 1, 1)));
}

// "<Month YYYY>: Income ₹x · Spending ₹y"; the readout and each target's accessible name.
function monthSummary(point: TrendPoint): string {
  return `${monthLabel(point)}: Income ${formatMinor(point.income_minor)} · Spending ${formatMinor(point.expense_minor)}`;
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
// The glass tooltip shows for the active month. One source of truth: hover wins, focus otherwise.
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
  const activePoint = active === null ? undefined : trend[active];
  const latest = trend[lastIndex];
  const latestBars = monthBars(bars, lastIndex);
  const latestTaller = latestBars.reduce<Bar | undefined>((top, bar) => (top === undefined || bar.y < top.y ? bar : top), undefined);
  const latestSpend = latestBars.find((bar) => bar.series === "spending");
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
    <section className="card chart-card trend-card" aria-labelledby="trend-heading">
      <div className="chart-head">
        <h2 id="trend-heading" className="eyebrow">
          Six-Month Trend
        </h2>
        {trend.length > 0 ? (
          <ul className="trend-legend">
            <li>
              <span className="trend-swatch trend-income" aria-hidden="true" /> Income
            </li>
            <li>
              <span className="trend-swatch trend-spending" aria-hidden="true" /> Spending
            </li>
          </ul>
        ) : null}
      </div>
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
              <defs>
                <linearGradient id="grad-income" x1="0" y1="0" x2="0" y2="1">
                  <stop offset="0" stopColor="#4FDC6C" stopOpacity={1} />
                  <stop offset="1" stopColor="#4FDC6C" stopOpacity={0.15} />
                </linearGradient>
                <linearGradient id="grad-spend" x1="0" y1="0" x2="0" y2="1">
                  <stop offset="0" stopColor="#5CC8FF" stopOpacity={1} />
                  <stop offset="1" stopColor="#5CC8FF" stopOpacity={0.15} />
                </linearGradient>
              </defs>
              {GRID_LINE_FRACTIONS.map((fraction) => (
                <line
                  key={fraction}
                  className="trend-grid"
                  x1="0"
                  y1={CHART_HEIGHT * fraction}
                  x2={CHART_WIDTH}
                  y2={CHART_HEIGHT * fraction}
                />
              ))}
              <line className="trend-base" x1="0" y1={CHART_HEIGHT} x2={CHART_WIDTH} y2={CHART_HEIGHT} />
              {trend.map((point, month) => (
                <g
                  key={point.year_month}
                  className={`trend-month${active === null ? "" : month === current ? " is-active" : " is-dim"}`}
                >
                  {monthBars(bars, month).map((bar, offset) => (
                    <path
                      key={bar.key}
                      className={`bar trend-bar trend-${bar.series}`}
                      d={barPath(bar)}
                      style={{ "--i": month * 2 + offset } as unknown as CSSProperties}
                    />
                  ))}
                </g>
              ))}
            </svg>
            {latestSpend === undefined || latestTaller === undefined ? null : (
              <div
                className="trend-values"
                aria-hidden="true"
                style={{
                  right: `${100 - ((latestSpend.x + latestSpend.width) / CHART_WIDTH) * 100}%`,
                  top: `calc(${(latestTaller.y / CHART_HEIGHT) * 100}% - ${VALUE_LABEL_GAP})`,
                }}
              >
                <span className="trend-value">
                  <span className="trend-value-dot is-spending" />
                  {formatMinor(latest?.expense_minor ?? 0)}
                </span>
                <span className="trend-value">
                  <span className="trend-value-dot is-income" />
                  {formatMinor(latest?.income_minor ?? 0)}
                </span>
              </div>
            )}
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
                  aria-describedby={active === month ? TOOLTIP_ID : undefined}
                  onFocus={() => activate(month)}
                  onClick={() => activate(month)}
                  onBlur={() => setFocused(null)}
                  onKeyDown={(event) => onKeyDown(event, month)}
                  onPointerEnter={(event) => {
                    if (event.pointerType !== "touch") setHovered(month);
                  }}
                  onPointerLeave={(event) => {
                    if (event.pointerType !== "touch") setHovered(null);
                  }}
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
          {active !== null && activePoint !== undefined ? (
            <ChartTooltip id={TOOLTIP_ID} anchors={targets} index={active}>
              <span className="chart-tooltip-title">{monthLabel(activePoint)}</span>
              <span className="chart-tooltip-row">Income {formatMinor(activePoint.income_minor)}</span>
              <span className="chart-tooltip-row">Spending {formatMinor(activePoint.expense_minor)}</span>
            </ChartTooltip>
          ) : null}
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
