import type { CloudMonth } from "../../api/types";
import { Money } from "../../components/Money";
import { monthLabel } from "../plan/planFormat";

// The server's name for the combined total of every category marked private.
const PRIVATE_KEY = "Redacted_Private";
const PRIVATE_LABEL = "Private categories (combined)";
const PAISE_PER_RUPEE = 100;

function Amount({ rupees }: { rupees: number }) {
  return (
    <td>
      <Money minor={rupees * PAISE_PER_RUPEE} whole />
    </td>
  );
}

// The figures a cloud review would send, one table per month.
export function CloudPayload({ months }: { months: readonly CloudMonth[] }) {
  return (
    <>
      {months.map((month) => {
        const categories = Object.entries(month.category_expenses_inr).sort(([, a], [, b]) => b - a);
        return (
          <table className="cloud-table" key={month.period}>
            <caption className="row-title">{monthLabel(month.period)}</caption>
            <tbody>
              <tr>
                <th scope="row">Approximate income</th>
                <Amount rupees={month.approximate_monthly_income_inr} />
              </tr>
              <tr>
                <th colSpan={2} scope="colgroup" className="caption">
                  {categories.length > 0 ? "Spending by category" : "No category spending"}
                </th>
              </tr>
              {categories.map(([name, rupees]) => (
                <tr key={name}>
                  <th scope="row">{name === PRIVATE_KEY ? PRIVATE_LABEL : name}</th>
                  <Amount rupees={rupees} />
                </tr>
              ))}
            </tbody>
          </table>
        );
      })}
    </>
  );
}
