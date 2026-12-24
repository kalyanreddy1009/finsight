import type { Budget, BudgetBody, BudgetCategory, BudgetCategoryBody } from "../../api/budgets";
import type { Category } from "../../api/types";
import { formatMinor, parseRupeesToMinor } from "../../lib/money";
import type { SelectOption } from "../../components/SelectField";
import { minorToRupeesText } from "../accounts/format";

// Rupee text per field. Category keys are category ids; a blank value means no limit.
export interface BudgetFormValues {
  total: string;
  categories: Record<string, string>;
}

export interface BudgetFormErrors {
  totalError: string | null;
  categoryErrors: Record<string, string>;
}

export interface BudgetFormResult extends BudgetFormErrors {
  body: BudgetBody | null;
}

const TOTAL_ERROR = "Enter the total limit in rupees, such as 25000 or 25,000.50.";
const TOTAL_ZERO_ERROR = "Enter a total limit above ₹0.00.";
const CATEGORY_ERROR = "Enter the limit in rupees, such as 5000. Leave it blank for no limit.";
const CATEGORY_ZERO_ERROR = "Enter a limit above ₹0, or leave it blank.";

export const DEFAULT_ALERT_PCT = 80;
const ALERT_LEVELS: readonly number[] = [50, 60, 70, 75, 80, 90, 95, 100];
const PERCENT_MAX = 100;

export function expenseCategoriesOf(categories: readonly Category[]): Category[] {
  return categories.filter((category) => category.category_type === "EXPENSE");
}

export function budgetFormFor(budget: Budget | null, expenses: readonly Category[]): BudgetFormValues {
  const categories: Record<string, string> = {};
  for (const category of expenses) {
    const existing = budget?.categories.find((line) => line.category_id === category.id);
    categories[category.id] = existing ? minorToRupeesText(existing.limit_minor) : "";
  }
  return { total: budget ? minorToRupeesText(budget.total_limit_minor) : "", categories };
}

// Each expense category's alert level: its stored level, or the default when it has no line.
export function alertLevelsFor(
  existing: readonly BudgetCategory[],
  expenses: readonly Category[],
): Record<string, number> {
  const levels: Record<string, number> = {};
  for (const category of expenses) {
    levels[category.id] = existing.find((line) => line.category_id === category.id)?.alert_threshold_pct ?? DEFAULT_ALERT_PCT;
  }
  return levels;
}

function alertLabel(level: number): string {
  return level === PERCENT_MAX ? "100% (at the limit)" : `${level}%`;
}

// The fixed levels, plus a stored level that is not one of them, kept in sorted order.
export function alertOptionsFor(level: number): SelectOption[] {
  const levels = [...new Set([...ALERT_LEVELS, level])].sort((a, b) => a - b);
  return levels.map((value) => ({ value: String(value), label: alertLabel(value) }));
}

function totalProblem(total: number | null): string | null {
  if (total === null) {
    return TOTAL_ERROR;
  }
  return total > 0 ? null : TOTAL_ZERO_ERROR;
}

// The level chosen in the dialog wins, then the stored level, then the default. Saving never resets it.
function lineFor(
  categoryId: string,
  limit: number,
  existing: readonly BudgetCategory[],
  levels: Readonly<Record<string, number>>,
): BudgetCategoryBody {
  const stored = existing.find((line) => line.category_id === categoryId)?.alert_threshold_pct;
  const alertThresholdPct = levels[categoryId] ?? stored ?? DEFAULT_ALERT_PCT;
  return { category_id: categoryId, limit_minor: limit, alert_threshold_pct: alertThresholdPct };
}

// Reads one limit per expense category that has a value. Invalid entries get an error.
function readCategoryLimits(
  values: BudgetFormValues,
  expenses: readonly Category[],
  existing: readonly BudgetCategory[],
  levels: Readonly<Record<string, number>>,
): { lines: BudgetCategoryBody[]; errors: Record<string, string> } {
  const lines: BudgetCategoryBody[] = [];
  const errors: Record<string, string> = {};
  for (const category of expenses) {
    const text = (values.categories[category.id] ?? "").trim();
    if (text === "") {
      continue;
    }
    const limit = parseRupeesToMinor(text);
    if (limit === null) {
      errors[category.id] = CATEGORY_ERROR;
    } else if (limit <= 0) {
      errors[category.id] = CATEGORY_ZERO_ERROR;
    } else {
      lines.push(lineFor(category.id, limit, existing, levels));
    }
  }
  return { lines, errors };
}

// Budget lines for categories outside the loaded spending list are kept exactly as they are.
function preservedLines(existing: readonly BudgetCategory[], expenses: readonly Category[]): BudgetCategoryBody[] {
  const expenseIds = new Set(expenses.map((category) => category.id));
  return existing
    .filter((line) => !expenseIds.has(line.category_id))
    .map((line) => ({ category_id: line.category_id, limit_minor: line.limit_minor, alert_threshold_pct: line.alert_threshold_pct }));
}

function sumOfLimits(lines: readonly BudgetCategoryBody[]): number {
  return lines.reduce((sum, line) => sum + line.limit_minor, 0);
}

// Category limits must not add up to more than the total. That message is attached to the total field.
export function validateBudgetForm(
  values: BudgetFormValues,
  expenses: readonly Category[],
  existing: readonly BudgetCategory[],
  levels: Readonly<Record<string, number>> = {},
): BudgetFormResult {
  const total = parseRupeesToMinor(values.total.trim());
  const { lines, errors } = readCategoryLimits(values, expenses, existing, levels);
  const totalMessage = totalProblem(total);
  if (total === null || totalMessage !== null) {
    return { totalError: totalMessage, categoryErrors: errors, body: null };
  }
  if (Object.keys(errors).length > 0) {
    return { totalError: null, categoryErrors: errors, body: null };
  }
  const allLines = [...lines, ...preservedLines(existing, expenses)];
  const categorySum = sumOfLimits(allLines);
  if (categorySum > total) {
    const message = `Category limits add up to ${formatMinor(categorySum)}, which is more than the total of ${formatMinor(total)}. Lower a category limit or raise the total.`;
    return { totalError: message, categoryErrors: {}, body: null };
  }
  return { totalError: null, categoryErrors: {}, body: { total_limit_minor: total, categories: allLines } };
}
