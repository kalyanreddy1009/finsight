import { useState } from "react";
import { listCategories } from "../../api/categories";
import type { Category } from "../../api/types";
import { LoadError } from "../../components/LoadError";
import { PageHeader } from "../../components/PageHeader";
import { useDocumentTitle } from "../../hooks/useDocumentTitle";
import { useLoader } from "../../hooks/useLoader";
import "../../styles/plan.css";
import { AddCategoryDialog } from "./AddCategoryDialog";
import { BillsSection } from "./BillsSection";
import { BudgetSection } from "./BudgetSection";
import { CategoriesSection } from "./CategoriesSection";
import { GoalsSection } from "./GoalsSection";
import { TaxSection } from "./TaxSection";

export function PlanPage() {
  useDocumentTitle("Plan");
  const categories = useLoader(listCategories, "categories");
  const [addOpen, setAddOpen] = useState(false);
  const state = categories.state;
  // Budget and bill dialogs need the categories. They show a note until these have loaded.
  // The server's answer is shown at once, so the row never waits for (or misses) a second request.
  const replaceCategory = (changed: Category) =>
    categories.update((current) => current.map((category) => (category.id === changed.id ? changed : category)));
  const loadedCategories = state.status === "ready" ? state.data : null;
  return (
    <div className="plan-page" data-enter>
      <PageHeader title="Plan" />
      <BudgetSection categories={loadedCategories} />
      <BillsSection categories={loadedCategories} />
      <GoalsSection />
      <div className="plan-categories">
        {state.status === "loading" ? (
          <p className="caption" role="status">
            Loading categories…
          </p>
        ) : null}
        {state.status === "error" ? (
          <LoadError message="Could not load your categories. Check your connection and try again." onRetry={categories.reload} />
        ) : null}
        {state.status === "ready" ? (
          <CategoriesSection categories={state.data} onAdd={() => setAddOpen(true)} onChanged={replaceCategory} />
        ) : null}
      </div>
      <TaxSection />
      <AddCategoryDialog
        open={addOpen}
        onClose={() => setAddOpen(false)}
        onCreated={() => {
          setAddOpen(false);
          categories.reload();
        }}
      />
    </div>
  );
}
