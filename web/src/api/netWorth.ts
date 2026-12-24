import { request } from "./client";
import type { NetWorthHistory } from "./types";

export const DEFAULT_NET_WORTH_MONTHS = 12;

// GET /net-worth/history: month-end net worth, oldest first. Money is integer paise.
export async function getNetWorthHistory(months: number = DEFAULT_NET_WORTH_MONTHS): Promise<NetWorthHistory> {
  const { data } = await request<NetWorthHistory>("GET", `/net-worth/history?months=${months}`);
  return data;
}
