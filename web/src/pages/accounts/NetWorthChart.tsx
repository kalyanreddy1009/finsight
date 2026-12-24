import { useEffect, useRef, useState, type CSSProperties, type KeyboardEvent } from "react";
import type { NetWorthPoint } from "../../api/types";
import { formatMinor } from "../../lib/money";
import { ChartTooltip } from "../../components/ChartTooltip";
import { shortMonth } from "../home/insightFormat";
import { nextIndex } from "../home/roving";
import {
  areaPath,
  axisDomain,
  describeNetWorth,
  formatAxisLabel,
  linePath,
  monthLongLabel,
  plotCoordinates,
} from "./netWorthFormat";

const PLOT_WIDTH = 600;
const PLOT_HEIGHT = 140;
const TOOLTIP_ID = "net-worth-tooltip";
// On narrow screens only every third month label shows, plus the last one, so 12 labels never collide at 320px.
const LABEL_STEP = 3;

function percent(value: number, total: number): string {
  return `${(value / total) * 100}%`;
}

// Counted from the last month, so the last label is always shown and shown labels are LABEL_STEP apart.
function isMinorLabel(index: number, lastIndex: number): boolean {
  return (lastIndex - index) % LABEL_STEP !== 0;
}

// "October 2026: net worth ₹8,000.00"; each target's accessible name.
function monthSummary(point: NetWorthPoint): string {
  return `${monthLongLabel(point.month)}: net worth ${formatMinor(point.net_worth_minor)}`;
}

// Net worth at each month-end as one line. The SVG is decorative and stretches, so the end marker and the active dot
// are HTML. Each month is also one transparent button over its column (hover, focus, tap, arrow keys, Home, End,
// Escape). The frosted tooltip shows the active month's figures. Hover wins, focus otherwise.
export function NetWorthChart({ points }: { points: readonly NetWorthPoint[] }) {
  const values = points.map((point) => point.net_worth_minor);
  const domain = axisDomain(values);
  const geometry = plotCoordinates(values, domain, PLOT_WIDTH, PLOT_HEIGHT);
  const hasNegative = values.some((value) => value < 0);
  const [hovered, setHovered] = useState<number | null>(null);
  const [focused, setFocused] = useState<number | null>(null);
  const active = hovered ?? focused;
  const [tabStop, setTabStop] = useState<number | null>(null);
  const targets = useRef<(HTMLButtonElement | null)[]>([]);
  const lastIndex = points.length - 1;
  const rovingIndex = Math.min(tabStop ?? lastIndex, lastIndex);
  const activePoint = active === null ? undefined : points[active];
  const activeCoordinate = active === null ? undefined : geometry.points[active];
  const lastCoordinate = geometry.points[lastIndex];
  const columns = { gridTemplateColumns: `repeat(${points.length}, minmax(0, 1fr))` } as CSSProperties;
  const activate = (index: number) => {
    setFocused(index);
    setTabStop(index);
  };
  // Escape closes the tooltip wherever focus is, including a month opened by hover alone.
  useEffect(() => {
    if (active === null) return;
    const onEscape = (event: globalThis.KeyboardEvent) => {
      if (event.key !== "Escape") return;
      setHovered(null);
      setFocused(null);
    };
    document.addEventListener("keydown", onEscape);
    return () => document.removeEventListener("keydown", onEscape);
  }, [active]);
  const onKeyDown = (event: KeyboardEvent, index: number) => {
    const next = nextIndex(event.key, index, points.length);
    if (next === null) return;
    event.preventDefault();
    activate(next);
    targets.current[next]?.focus();
  };
  return (
    <div className="worth-chart">
      <div className="worth-plot">
        <svg className="worth-svg" viewBox={`0 0 ${PLOT_WIDTH} ${PLOT_HEIGHT}`} preserveAspectRatio="none" aria-hidden="true">
          <path className="worth-area" d={areaPath(geometry)} />
          <line className="worth-grid" x1="0" y1="0" x2={PLOT_WIDTH} y2="0" />
          <line className="worth-grid" x1="0" y1={PLOT_HEIGHT} x2={PLOT_WIDTH} y2={PLOT_HEIGHT} />
          <line
            className={`worth-zero${hasNegative ? " is-strong" : ""}`}
            x1="0"
            y1={geometry.zeroY}
            x2={PLOT_WIDTH}
            y2={geometry.zeroY}
          />
          <path className="worth-line" d={linePath(geometry.points)} />
          {activeCoordinate === undefined ? null : (
            <line className="worth-cursor" x1={activeCoordinate.x} y1="0" x2={activeCoordinate.x} y2={PLOT_HEIGHT} />
          )}
        </svg>
        <span className="caption is-quiet worth-axis worth-axis-top">{formatAxisLabel(domain.max)}</span>
        <span className="caption is-quiet worth-axis worth-axis-bottom">{formatAxisLabel(domain.min)}</span>
        {lastCoordinate === undefined ? null : (
          <span
            className="worth-marker"
            aria-hidden="true"
            style={{ left: percent(lastCoordinate.x, PLOT_WIDTH), top: percent(lastCoordinate.y, PLOT_HEIGHT) }}
          />
        )}
        {activeCoordinate === undefined ? null : (
          <span
            className="worth-dot"
            aria-hidden="true"
            style={{ left: percent(activeCoordinate.x, PLOT_WIDTH), top: percent(activeCoordinate.y, PLOT_HEIGHT) }}
          />
        )}
        <div className="worth-targets" role="group" aria-label={describeNetWorth(points)} style={columns}>
          {points.map((point, month) => (
            <button
              key={point.month}
              ref={(node) => {
                targets.current[month] = node;
              }}
              type="button"
              className={`worth-target${active === month ? " is-active" : ""}`}
              tabIndex={month === rovingIndex ? 0 : -1}
              aria-label={monthSummary(point)}
              aria-describedby={active === month ? TOOLTIP_ID : undefined}
              onFocus={() => activate(month)}
              onClick={(event) => {
                // iOS Safari does not focus a button on tap; focusing it keeps the tooltip tied to the focus state.
                event.currentTarget.focus();
                activate(month);
              }}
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
      <ul className="worth-months" style={columns} aria-hidden="true">
        {points.map((point, month) => (
          <li key={point.month} className={`caption is-quiet${isMinorLabel(month, lastIndex) ? " worth-month-minor" : ""}`}>
            {shortMonth(point.month)}
          </li>
        ))}
      </ul>
      {activePoint === undefined ? null : (
        <ChartTooltip id={TOOLTIP_ID} anchors={targets} index={active ?? 0}>
          <span className="chart-tooltip-title">{monthLongLabel(activePoint.month)}</span>
          <span className="chart-tooltip-row">Net worth {formatMinor(activePoint.net_worth_minor)}</span>
          <span className="chart-tooltip-row">You own {formatMinor(activePoint.assets_minor)}</span>
          <span className="chart-tooltip-row">You owe {formatMinor(Math.abs(activePoint.liabilities_minor))}</span>
        </ChartTooltip>
      )}
      {/* The wrapper hides the table: a table ignores a 1px width and would widen a narrow page. */}
      <div className="visually-hidden">
        <table>
          <caption>Net worth by month-end</caption>
          <thead>
            <tr>
              <th scope="col">Month</th>
              <th scope="col">You own</th>
              <th scope="col">You owe</th>
              <th scope="col">Net worth</th>
            </tr>
          </thead>
          <tbody>
            {points.map((point) => (
              <tr key={point.month}>
                <th scope="row">{monthLongLabel(point.month)}</th>
                <td>{formatMinor(point.assets_minor)}</td>
                <td>{formatMinor(Math.abs(point.liabilities_minor))}</td>
                <td>{formatMinor(point.net_worth_minor)}</td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
    </div>
  );
}
