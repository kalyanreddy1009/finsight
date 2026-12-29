import type { AccountTotal, Holding, Portfolio } from "../../api/wealth";
import type { Account } from "../../api/types";

export interface HoldingGroup {
  accountId: string;
  name: string;
  // Null for a closed account: its holdings are sold and it has no balance to match.
  total: AccountTotal | null;
  held: Holding[];
  // Sold or matured.
  closed: Holding[];
}

// One group for each account the server lists (an emptied one has no holdings) and for each account with holdings.
export function groupHoldings(portfolio: Portfolio, accounts: readonly Account[]): HoldingGroup[] {
  const ids = [...new Set([...portfolio.accounts, ...portfolio.holdings].map((item) => item.account_id))];
  return ids.map((accountId) => {
    const total = portfolio.accounts.find((item) => item.account_id === accountId) ?? null;
    const name = total?.name ?? accounts.find((item) => item.id === accountId)?.name ?? "Closed account";
    const own = portfolio.holdings.filter((holding) => holding.account_id === accountId);
    return {
      accountId,
      name,
      total,
      held: own.filter((holding) => !holding.is_closed),
      closed: own.filter((holding) => holding.is_closed),
    };
  });
}
