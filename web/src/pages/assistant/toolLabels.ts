import type { ToolUse } from "../../api/types";

const NOTHING_LOOKED_UP = "Answered without looking up your data";
const UNNAMED_SOURCE = "Other data";

// What each read-only tool looks at, in the words used elsewhere in the app.
const TOOL_LABELS: ReadonlyMap<string, string> = new Map([
  ["monthly_summary", "Monthly summary"],
  ["list_transactions", "Transactions"],
  ["spending_by_category", "Spending by category"],
  ["spending_by_merchant", "Spending by merchant"],
  ["accounts_and_balances", "Accounts"],
  ["bills", "Bills"],
  ["budgets", "Budgets"],
  ["goals", "Goals"],
  ["tax_summary", "Tax"],
  ["search_merchants", "Merchants"],
]);

// One line under an answer: the data it was based on, each source once. Lookups that failed are not listed.
export function sourcesLine(toolsUsed: readonly ToolUse[]): string {
  const labels = toolsUsed.filter((tool) => tool.ok).map((tool) => TOOL_LABELS.get(tool.name) ?? UNNAMED_SOURCE);
  return labels.length === 0 ? NOTHING_LOOKED_UP : `Looked up: ${[...new Set(labels)].join(", ")}`;
}
