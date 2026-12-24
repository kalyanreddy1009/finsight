import { useRef, useState } from "react";
import { setCategoryEssential } from "../../api/categories";
import type { Category } from "../../api/types";
import { Button } from "../../components/Button";
import { Menu } from "../../components/Menu";
import { categoryMetaFor } from "./categoryLabels";

interface CategoriesSectionProps {
  categories: readonly Category[];
  onAdd: () => void;
  // Called with the saved category after its essential mark changes.
  onChanged: (changed: Category) => void;
}

const GROUPS: ReadonlyArray<{ type: Category["category_type"]; title: string; empty: string }> = [
  { type: "EXPENSE", title: "Spending", empty: "No spending categories yet." },
  { type: "INCOME", title: "Income", empty: "No income categories yet." },
];

export function CategoriesSection({ categories, onAdd, onChanged }: CategoriesSectionProps) {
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
                    <CategoryRow key={category.id} category={category} onChanged={onChanged} />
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

// Only the owner's own spending categories can change their essential mark. Built-in and income rows get no menu.
function canChangeMark(category: Category): boolean {
  return category.category_type === "EXPENSE" && !category.is_system_category;
}

function CategoryRow({ category, onChanged }: { category: Category; onChanged: (changed: Category) => void }) {
  const [saving, setSaving] = useState(false);
  const [failed, setFailed] = useState(false);
  const [announcement, setAnnouncement] = useState("");
  // A ref blocks a second send before the disabled state has rendered.
  const savingRef = useRef(false);
  const meta = categoryMetaFor(category);
  const essential = !category.is_discretionary;

  async function changeMark() {
    if (savingRef.current) {
      return;
    }
    savingRef.current = true;
    setSaving(true);
    setFailed(false);
    setAnnouncement("");
    try {
      onChanged(await setCategoryEssential(category.id, !essential));
      setAnnouncement(`${category.name} marked as ${essential ? "optional" : "essential"}.`);
    } catch {
      setFailed(true);
    } finally {
      savingRef.current = false;
      setSaving(false);
    }
  }

  return (
    <li className="plan-category-row">
      <div className="plan-category-name">
        <span className="row-title">{category.name}</span>
        {failed ? (
          <p className="field-error" role="alert">
            Could not change this category. Try again.
          </p>
        ) : null}
      </div>
      {meta.length > 0 ? (
        <div className="plan-tags">
          {meta.map((fact) => (
            <span key={fact} className="plan-tag">
              {fact}
            </span>
          ))}
        </div>
      ) : null}
      {canChangeMark(category) ? (
        <span className="visually-hidden" role="status">
          {announcement}
        </span>
      ) : null}
      {canChangeMark(category) ? (
        <Menu
          label={`More actions for ${category.name}`}
          items={[
            {
              id: "essential-mark",
              label: essential ? "Mark as optional" : "Mark as essential",
              onSelect: () => void changeMark(),
              disabled: saving,
            },
          ]}
        />
      ) : null}
    </li>
  );
}
