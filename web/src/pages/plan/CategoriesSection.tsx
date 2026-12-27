import { useRef, useState } from "react";
import { setCategoryEssential, setCategoryPrivate } from "../../api/categories";
import type { Category } from "../../api/types";
import { Button } from "../../components/Button";
import { Menu, type MenuItem } from "../../components/Menu";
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

// Built-in categories get no menu. Income and spending categories can be hidden from the assistant; only spending
// categories can also change their essential mark.
function hasMenu(category: Category): boolean {
  return !category.is_system_category;
}

// Runs one change at a time per row. A ref blocks a second send before the disabled state has rendered.
function useCategoryChange(onChanged: (changed: Category) => void) {
  const [saving, setSaving] = useState(false);
  const [failed, setFailed] = useState(false);
  const [announcement, setAnnouncement] = useState("");
  const savingRef = useRef(false);

  async function save(change: () => Promise<Category>, message: string) {
    if (savingRef.current) {
      return;
    }
    savingRef.current = true;
    setSaving(true);
    setFailed(false);
    setAnnouncement("");
    try {
      onChanged(await change());
      setAnnouncement(message);
    } catch {
      setFailed(true);
    } finally {
      savingRef.current = false;
      setSaving(false);
    }
  }

  return { saving, failed, announcement, save };
}

function CategoryRow({ category, onChanged }: { category: Category; onChanged: (changed: Category) => void }) {
  const { saving, failed, announcement, save } = useCategoryChange(onChanged);
  const meta = categoryMetaFor(category);
  const essential = !category.is_discretionary;
  const essentialMessage = `${category.name} marked as ${essential ? "optional" : "essential"}.`;
  const privateMessage = category.is_sensitive_private
    ? `${category.name} is now visible to the assistant.`
    : `${category.name} is now hidden from the assistant.`;

  const items: MenuItem[] = [
    {
      id: "essential-mark",
      label: essential ? "Mark as optional" : "Mark as essential",
      onSelect: () => void save(() => setCategoryEssential(category.id, !essential), essentialMessage),
      disabled: saving,
    },
    {
      id: "assistant-visibility",
      label: category.is_sensitive_private ? "Show to the assistant" : "Hide from the assistant",
      onSelect: () =>
        void save(() => setCategoryPrivate(category.id, !category.is_sensitive_private), privateMessage),
      disabled: saving,
    },
  ];
  const rowItems = category.category_type === "EXPENSE" ? items : items.slice(1);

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
      {hasMenu(category) ? (
        <span className="visually-hidden" role="status">
          {announcement}
        </span>
      ) : null}
      {hasMenu(category) ? (
        <Menu label={`More actions for ${category.name}`} items={rowItems} />
      ) : null}
    </li>
  );
}
