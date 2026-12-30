// Route chunks for the lazy pages. App.tsx uses these same functions, so a preload and the real navigation share one import.
export const loadTransactionsPage = () => import("./pages/transactions/TransactionsPage");
export const loadAccountsPage = () => import("./pages/accounts/AccountsPage");
export const loadInvestmentsPage = () => import("./pages/investments/InvestmentsPage");
export const loadPlanPage = () => import("./pages/plan/PlanPage");
export const loadAssistantPage = () => import("./pages/AssistantPage");
export const loadPrivacyPage = () => import("./pages/privacy/PrivacyPage");

const preloaders = new Map<string, () => Promise<unknown>>([
  ["/transactions", loadTransactionsPage],
  ["/accounts", loadAccountsPage],
  ["/accounts/investments", loadInvestmentsPage],
  ["/plan", loadPlanPage],
  ["/assistant", loadAssistantPage],
  ["/privacy", loadPrivacyPage],
]);

const started = new Set<string>();

// Starts the chunk download for a route once. Failures are ignored; the real navigation reports them.
export function preloadRoute(path: string): void {
  const load = preloaders.get(path);
  if (load === undefined || started.has(path)) {
    return;
  }
  started.add(path);
  load().catch(() => undefined);
}
