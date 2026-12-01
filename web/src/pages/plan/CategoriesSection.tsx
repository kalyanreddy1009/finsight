import type { Category } from "../../api/types";
import { Button } from "../../components/Button";
import { categoryMetaFor } from "./categoryLabels";

interface CategoriesSectionProps {
  categories: readonly Category[];
  onAdd: () => void;
}

const GROUPS: ReadonlyArray<{ type: Category["category_type"]; title: string; empty: string }> = [
  { type: "EXPENSE", title: "Spending", empty: "No spending categories yet." },
  { type: "INCOME", title: "Income", empty: "No income categories yet." },
];

export function CategoriesSection({ categories, onAdd }: CategoriesSectionProps) {
  return (
    <section className="plan-block" aria-labelledby="categories-heading">
      <div className="plan-block-head">
        <h2 id="categories-heading" className="section-title">
          Categories
        </h2>
        <Button className="plan-btn-sm" onClick={onAdd}>
          Add category
        </Button>
      </div>
      <div className="panel plan-groups">
        {GROUPS.map((group) => {
          const items = categories.filter((category) => category.category_type === group.type);
          return (
            <section className="plan-group" key={group.type} aria-labelledby={`category-group-${group.type}`}>
              <h3 id={`category-group-${group.type}`} className="plan-group-title">
                {group.title}
              </h3>
              {items.length === 0 ? (
                <p className="caption">{group.empty}</p>
              ) : (
                <ul className="plan-rows">
                  {items.map((category) => (
                    <CategoryRow key={category.id} category={category} />
                  ))}
                </ul>
              )}
            </section>
          );
        })}
      </div>
    </section>
  );
}

function CategoryRow({ category }: { category: Category }) {
  const meta = categoryMetaFor(category);
  return (
    <li className="plan-category-row">
      <span className="row-title plan-category-name">{category.name}</span>
      {meta.length > 0 ? (
        <div className="plan-tags">
          {meta.map((fact) => (
            <span key={fact} className="plan-tag">
              {fact}
            </span>
          ))}
        </div>
      ) : null}
    </li>
  );
}
