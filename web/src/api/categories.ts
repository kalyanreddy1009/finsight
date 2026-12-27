import { request } from "./client";
import type { Category, TaxSection } from "./types";

// POST /categories body (backend/app/api/v1/schemas.py CategoryIn).
export interface CategoryBody {
  name: string;
  category_type: Category["category_type"];
  default_tax_section: TaxSection;
  is_discretionary: boolean;
  is_sensitive_private: boolean;
}

export async function listCategories(): Promise<Category[]> {
  const { data } = await request<Category[]>("GET", "/categories");
  return data;
}

export async function createCategory(body: CategoryBody): Promise<Category> {
  const { data } = await request<Category>("POST", "/categories", { body });
  return data;
}

// PATCH /categories/{id}: the essential mark is stored inverted as is_discretionary.
export async function setCategoryEssential(id: string, essential: boolean): Promise<Category> {
  const { data } = await request<Category>("PATCH", `/categories/${encodeURIComponent(id)}`, {
    body: { is_discretionary: !essential },
  });
  return data;
}

// PATCH /categories/{id}: the private-from-assistant flag is is_sensitive_private.
export async function setCategoryPrivate(id: string, isPrivate: boolean): Promise<Category> {
  const { data } = await request<Category>("PATCH", `/categories/${encodeURIComponent(id)}`, {
    body: { is_sensitive_private: isPrivate },
  });
  return data;
}
