import type { Account } from "../../api/types";
import { CasImportDialog } from "./CasImportDialog";
import { FlowsDialog } from "./FlowsDialog";
import { HoldingDialog } from "./HoldingDialog";
import { casAccounts } from "./labels";
import { MatchDialog } from "./MatchDialog";
import type { InvestmentActions } from "./useInvestmentActions";

interface InvestmentDialogsProps {
  actions: InvestmentActions;
  // Open investment accounts: the only ones a holding can be added to.
  accounts: readonly Account[];
  onRefresh: () => void;
}

// Kept outside the page content, so a reload never unmounts an open dialog.
export function InvestmentDialogs({ actions, accounts, onRefresh }: InvestmentDialogsProps) {
  const { edit, flows, match, cas } = actions.dialogs;
  return (
    <>
      <HoldingDialog state={edit} accounts={accounts} onClose={actions.close} onSaved={actions.saved} onRefresh={onRefresh} />
      <FlowsDialog
        holding={flows}
        accountClosed={flows !== null && !accounts.some((item) => item.id === flows.account_id)}
        onClose={actions.close}
        onChanged={actions.flowsChanged}
        onRefresh={onRefresh}
      />
      <MatchDialog account={match} onClose={actions.close} onMatched={actions.matched} onStale={actions.stale} />
      <CasImportDialog
        open={cas}
        accounts={casAccounts(accounts)}
        onClose={actions.close}
        onImported={actions.imported}
        onRefresh={onRefresh}
      />
    </>
  );
}
