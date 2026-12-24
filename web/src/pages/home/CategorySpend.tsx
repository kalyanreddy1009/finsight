import type { CSSProperties } from "react";
import type { CategoryInsight, SpendingSplitTotals } from "../../api/types";
import { CategoryChip } from "../../components/CategoryChip";
import { Money } from "../../components/Money";
import { categoryFamily, categoryHueVar } from "../../lib/categoryStyle";
import { categoryRows, NO_SPENDING_MESSAGE, percentText } from "./insightFormat";
import { SpendingSplit } from "./SpendingSplit";

const FULL_SHARE_BP = 10000;

// Ranked rows with a 6px track under each. The track is decorative: name, amount and percent are text. The fill
// scales from the left (transform, not width) so the reveal is a compositor-only animation.
export function CategorySpend({
  categories,
  split,
}: {
  categories: readonly CategoryInsight[];
  split?: SpendingSplitTotals;
}) {
  const rows = categoryRows(categories);
  return (
    <section className="panel category-panel" aria-labelledby="category-spend-heading">
      <h2 id="category-spend-heading" className="section-title">
        Where it went
      </h2>
      {rows.length === 0 ? (
        <p className="caption">{NO_SPENDING_MESSAGE}</p>
      ) : (
        <ul className="cat-list">
          {rows.map((row, index) => {
            const share = Math.min(1, Math.max(0, row.shareBp / FULL_SHARE_BP));
            const hue = categoryHueVar(categoryFamily(row.name));
            const rowStyle = { "--chip-hue": hue, "--i": index } as CSSProperties;
            const fillStyle = { transform: `scaleX(${share})` } as CSSProperties;
            return (
              <li key={row.key} className="cat-row" style={rowStyle}>
                <CategoryChip name={row.name} size="sm" />
                <span className="row-title cat-name">{row.name}</span>
                <span className="cat-amount">
                  <Money minor={row.spentMinor} />
                </span>
                <span className="caption cat-percent num">{percentText(row.shareBp)}</span>
                <span className="cat-track" aria-hidden="true">
                  <span className="cat-fill" style={fillStyle} />
                </span>
              </li>
            );
          })}
        </ul>
      )}
      {split === undefined ? null : <SpendingSplit split={split} />}
    </section>
  );
}
