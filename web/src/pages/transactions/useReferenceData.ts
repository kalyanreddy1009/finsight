import { useCallback } from "react";
import { listCategories } from "../../api/categories";
import { listAccountsForPicker } from "../../api/transactions";
import type { Account, Category } from "../../api/types";
import { useLoader, type LoadState } from "../../hooks/useLoader";

export interface ReferenceView {
  status: "loading" | "ready" | "error";
  accounts: Account[];
  categories: Category[];
  reload: () => void;
}

// Ready only when both lists are; an error from either one shows as an error.
function referenceStatus(accounts: LoadState<Account[]>, categories: LoadState<Category[]>): ReferenceView["status"] {
  if (accounts.status === "ready" && categories.status === "ready") {
    return "ready";
  }
  return accounts.status === "error" || categories.status === "error" ? "error" : "loading";
}

function dataOf<T>(state: LoadState<T[]>): T[] {
  return state.status === "ready" ? state.data : [];
}

// Accounts and categories for the pickers. Seeded from the cache; refreshed on mount and reload().
// listAccountsForPicker is the same GET /accounts as listAccounts, so both share the "accounts" key.
export function useReferenceData(): ReferenceView {
  const accounts = useLoader(listAccountsForPicker, "accounts");
  const categories = useLoader(listCategories, "categories");
  const { reload: reloadAccounts } = accounts;
  const { reload: reloadCategories } = categories;
  const reload = useCallback(() => {
    reloadAccounts();
    reloadCategories();
  }, [reloadAccounts, reloadCategories]);
  return {
    status: referenceStatus(accounts.state, categories.state),
    accounts: dataOf(accounts.state),
    categories: dataOf(categories.state),
    reload,
  };
}
