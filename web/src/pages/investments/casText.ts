import type { CasImportResult, CasScheme, CasStatus } from "../../api/cas";

export const STATUS_WORDS: Record<CasStatus, string> = {
  NEW: "New",
  UPDATE: "Will be updated",
  NO_CHANGE: "No change",
  OLDER_THAN_SAVED: "Older than what you have",
};

// Holdings an import would touch: new ones, updated ones, and any that gain entries.
export function changingCount(schemes: readonly CasScheme[]): number {
  return schemes.filter((item) => item.status === "NEW" || item.status === "UPDATE" || item.new_cashflows > 0).length;
}

export const countText = (count: number, one: string, many: string) => `${count} ${count === 1 ? one : many}`;

export function resultText(result: CasImportResult): string {
  const { holdings_added: added, holdings_updated: updated, cashflows_added: entries } = result;
  const parts = [
    added > 0 ? `${countText(added, "holding", "holdings")} added` : "",
    // "holding" is said once: in the first part that counts holdings.
    updated > 0 ? `${added > 0 ? updated : countText(updated, "holding", "holdings")} updated` : "",
    entries > 0 ? `${countText(entries, "entry", "entries")} added` : "",
  ].filter(Boolean);
  return `Import finished: ${parts.length === 0 ? "nothing changed" : parts.join(", ")}.`;
}
