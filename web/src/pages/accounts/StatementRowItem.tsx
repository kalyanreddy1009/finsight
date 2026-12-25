import type { StatementRow } from "../../api/statements";
import type { Category } from "../../api/types";
import { Button } from "../../components/Button";
import { Money } from "../../components/Money";
import { formatIsoDate } from "./format";
import { SelectField } from "../../components/SelectField";
import { ROW_STATUS_LABELS, rowActionsFor } from "./rowStatus";
import type { RowActions } from "./useRowActions";
import { formatMinor } from "../../lib/money";

interface StatementRowItemProps {
  row: StatementRow;
  categories: readonly Category[];
  readOnly: boolean;
  // A scanned statement shows the raw text and where to look on the page.
  fromScan: boolean;
  actions: RowActions;
}

// Where to find the row on the paper: date, page, and the statement's balance after it when it states one.
function scanLocation(row: StatementRow): string {
  const balance = row.stated_balance_minor === null ? "" : ` · Balance ${formatMinor(row.stated_balance_minor)}`;
  return `${formatIsoDate(row.tx_date)} · Page ${row.page_number}${balance}`;
}

export function StatementRowItem({ row, categories, readOnly, fromScan, actions }: StatementRowItemProps) {
  const directionLabel = row.direction === "CREDIT" ? "In" : "Out";
  const committed = row.row_status === "COMMITTED";
  const buttons = readOnly || committed ? [] : rowActionsFor(row.row_status);
  // DEBIT is money out, so only spending categories fit; CREDIT is money in, so only income.
  const categoryType = row.direction === "CREDIT" ? "INCOME" : "EXPENSE";
  const fittingCategories = categories.filter((category) => category.category_type === categoryType);
  // A suggested category of the other type is not a fitting option, but the select must still show it.
  const currentCategory = categories.find((category) => category.id === row.suggested_category_id);
  const selectableCategories =
    currentCategory !== undefined && !fittingCategories.includes(currentCategory)
      ? [...fittingCategories, currentCategory]
      : fittingCategories;
  return (
    <li className="stmt-row">
      <div className="stmt-main">
        <span className="row-title">{fromScan ? row.raw_description : row.clean_description}</span>
        <span className="caption">{fromScan ? scanLocation(row) : formatIsoDate(row.tx_date)}</span>
      </div>
      <span className={row.direction === "CREDIT" ? "stmt-amount is-in" : "stmt-amount"}>
        <span className="caption">{directionLabel} </span>
        <Money minor={row.amount_minor} />
      </span>
      <div className="stmt-meta">
        <span className="status-text">{ROW_STATUS_LABELS[row.row_status]}</span>
        {/* A suggested id missing from the loaded categories shows the placeholder, not a wrong option. */}
        <SelectField
          id={`row-category-${row.id}`}
          label="Category"
          value={currentCategory?.id ?? ""}
          disabled={readOnly || committed}
          onChange={(event) => {
            const categoryId = event.target.value;
            if (categoryId !== "") {
              void actions.setCategory(row, categoryId);
            }
          }}
        >
          <option value="">Choose a category</option>
          {selectableCategories.map((category) => (
            <option key={category.id} value={category.id}>
              {category.name}
            </option>
          ))}
        </SelectField>
      </div>
      {buttons.length > 0 ? (
        <div className="row-actions">
          {buttons.map((action) => (
            <Button key={action.label} variant="secondary" className="accounts-btn-sm" onClick={() => void actions.setStatus(row, action.target)}>
              {action.label}
            </Button>
          ))}
        </div>
      ) : null}
    </li>
  );
}
