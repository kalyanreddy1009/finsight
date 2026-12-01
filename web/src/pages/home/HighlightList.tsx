import type { InsightHighlight } from "../../api/types";
import { WarningIcon } from "../../components/icons";

const MAX_HIGHLIGHTS = 4;

// Rule-based highlights. A warning is a triangle plus a "Heads up" label for assistive technology; info is a dot.
export function HighlightList({ highlights }: { highlights: readonly InsightHighlight[] }) {
  return (
    <ul className="highlight-list">
      {highlights.slice(0, MAX_HIGHLIGHTS).map((item, index) => {
        const warning = item.severity === "warning";
        return (
          <li key={`${index}-${item.kind}-${item.title}`} className="highlight-item">
            {warning ? <WarningIcon className="highlight-mark is-warning" /> : <span className="highlight-mark is-info" aria-hidden="true" />}
            <div className="highlight-body">
              <p className="row-title">
                {warning ? <><span className="visually-hidden">Heads up</span> </> : null}
                {item.title}
              </p>
              <p className="caption">{item.detail}</p>
            </div>
          </li>
        );
      })}
    </ul>
  );
}
