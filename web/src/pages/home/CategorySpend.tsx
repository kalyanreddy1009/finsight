import type { CSSProperties } from "react";
import type { CategoryInsight } from "../../api/types";
import { formatMinor } from "../../lib/money";
import { categoryTakeaway, percentText, topCategories } from "./insightFormat";

const FULL_SHARE_BP = 10000;

// Horizontal bars drawn with divs. The bar is decorative: the name, amount and percent are text.
// The fill scales from the left (transform, not width) so the reveal is a compositor-only animation.
export function CategorySpend({ categories }: { categories: readonly CategoryInsight[] }) {
  const top = topCategories(categories);
  return (
    <section className="card chart-card category-card" aria-labelledby="category-spend-heading">
      <h2 id="category-spend-heading" className="eyebrow">
        Spending by Category
      </h2>
      <p className="headline">{categoryTakeaway(categories)}</p>
      {top.length > 0 ? (
        <ul className="cat-list">
          {top.map((category, index) => {
            const share = Math.min(1, Math.max(0, category.share_bp / FULL_SHARE_BP));
            const fillStyle = { transform: `scaleX(${share})`, "--i": index } as unknown as CSSProperties;
            return (
              <li key={category.category_id ?? category.name} className="cat-row">
                <span className="cat-name">{category.name}</span>
                <span className="cat-amount num">{formatMinor(category.spent_minor)}</span>
                <span className="cat-percent num">{percentText(category.share_bp)}</span>
                <span className="cat-track" aria-hidden="true">
                  <span className="cat-fill" style={fillStyle} />
                </span>
              </li>
            );
          })}
        </ul>
      ) : null}
    </section>
  );
}
